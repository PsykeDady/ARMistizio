# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed programs: pact, menu entry, start and removal."""

import configparser
import contextlib
import fnmatch
import glob
import json
import mmap
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from datetime import datetime

from . import elf, runners, screen, settings, windows
from .doctor import advice
from .environment import NATIVE, Error
from .i18n import _

RUNNER = "box64"
PROTON = "proton"  # "runner" of the Windows games; no value: box64
LOG_LIMIT = 5 << 20


class NoProgram(Error):
    """A package without a program to start: a library, or a set of tools."""


def xdg(variable, fallback):
    value = os.environ.get(variable, "")
    return value if value.startswith("/") else os.path.expanduser(fallback)


def load_pact(app_dir, name=None, libraries=(), files=(), binary=None, runner=None):
    """The generic pact (of the runner), completed by those of the tags that match the
    libraries, the files or the content of the program, or that its own pact
    names, and by its own."""
    folder_ = os.path.join(app_dir, "pacts")

    def read(*path):
        try:
            with open(os.path.join(folder_, *path), "rb") as f:
                return tomllib.load(f)
        except FileNotFoundError:
            return {}
        except tomllib.TOMLDecodeError as e:
            raise Error(_("the pact {file} is not valid: {reason}", file=os.path.join(*path), reason=e)) from e

    own, file_of_own = read("programs", name + ".toml") if name else {}, name
    if name and not own and os.path.isdir(os.path.join(folder_, "programs")):
        # The same program may have another name in another package format.
        for file in sorted(os.listdir(os.path.join(folder_, "programs"))):
            data = read("programs", file) if file.endswith(".toml") else {}
            if name in data.get("names", []):
                own, file_of_own = data, file[:-len(".toml")]
    files = ["/" + f for f in files]
    tags = {}
    if runner != PROTON and os.path.isdir(os.path.join(folder_, "tags")):
        for file in sorted(os.listdir(os.path.join(folder_, "tags"))):
            tag, extension = os.path.splitext(file)
            if extension == ".toml":
                data = read("tags", file)
                match = data.get("match", {})
                if (tag in own.get("tags", [])
                        or any(fnmatch.filter(libraries, pattern) for pattern in match.get("libraries", []))
                        or any(fnmatch.filter(files, pattern) for pattern in match.get("files", []))
                        or contains(binary, match.get("contents", []))):
                    tags[tag] = data
    pact = {"skip_packages": [], "saves": [], "packages": [], "preload": [], "args": [], "env": {}, "fix": []}
    base = "proton" if runner == PROTON else "default"
    for data in (read(base + ".toml"), *tags.values(), own):
        for key, value in pact.items():
            if isinstance(value, list):
                value += data.get(key, [])
            else:
                value.update(data.get(key, {}))
    pact["base"] = base
    pact["file"] = f"programs/{file_of_own}" if own else None
    pact["tags"] = list(tags)
    pact["desktop"], pact["fullscreen"] = own.get("desktop"), own.get("fullscreen")
    pact["tested"] = own.get("tested")
    pact["additions"] = own.get("packages", [])  # those of the program alone, not of its tags
    pact["executable"] = own.get("executable")
    return pact


def additions(env, app_dir):
    """{package: programs whose own pact brings it}, for those installed."""
    found = {}
    for name in env.programs:
        with contextlib.suppress(Error):  # a damaged pact is told when it is used
            for package in load_pact(app_dir, name)["additions"]:
                if package in env.state["packages"]:
                    found.setdefault(package, []).append(name)
    return found


def contains(binary, texts):
    """Whether one of the texts is in a file. For libraries that a program
    opens while running: they are not among those it declares."""
    if not binary or not texts:
        return False
    try:
        with open(binary, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return any(data.find(text.encode()) >= 0 for text in texts)
    except (OSError, ValueError):
        return False


def folder(env, name):
    return os.path.join(env.data, "programs", name)


def is_windows(env, name):
    return env.programs[name].get("runner") == PROTON


def is_game(env, name):
    """A GOG game: the other Windows programs say where their paths start."""
    return is_windows(env, name) and "base" not in env.programs[name]


def base_of(env, name):
    """The folder the paths of a program start from."""
    if is_windows(env, name):
        return os.path.join(folder(env, name), "proton/pfx/drive_c", env.programs[name].get("base", windows.GAME))
    return os.path.join(folder(env, name), "files") if env.programs[name].get("imported") else env.root


def files_of(env, name):
    program = env.programs[name]
    return program["files"] if program.get("imported") else env.state["packages"][name]["files"]


def version_of(env, name):
    program = env.programs[name]
    return program["version"] if program.get("imported") else env.state["packages"][name]["version"]


def title_of(env, name):
    if is_windows(env, name):
        return env.programs[name]["title"]
    desktop = env.programs[name]["desktop"]
    entry = read_desktop(os.path.join(base_of(env, name), desktop)) if desktop else {}
    return entry.get("Name", name)


def menu_file(name):
    return os.path.join(xdg("XDG_DATA_HOME", "~/.local/share"), "applications", f"armistizio-{name}.desktop")


def read_desktop(path):
    parser = configparser.RawConfigParser(strict=False, interpolation=None, delimiters=("=",), comment_prefixes=("#",))
    parser.optionxform = str
    try:
        parser.read(path, encoding="utf-8")
        return dict(parser["Desktop Entry"])
    except (configparser.Error, KeyError, UnicodeDecodeError):
        return {}


def find_program(env, name, executable=None):
    """The executable (given by the pact, or looked for) and the menu entry
    of a package: {"executable", "desktop"}."""
    files = env.state["packages"][name]["files"]
    commands = [f for f in files if re.fullmatch(r"usr/bin/[^/]+", f)]
    desktops = []
    for file in files:
        if re.fullmatch(r"usr/share/applications/[^/]+\.desktop", file):
            entry = read_desktop(os.path.join(env.root, file))
            if entry.get("NoDisplay") != "true" and entry.get("Terminal") != "true" and entry.get("Exec"):
                desktops.append((file, entry))
    # The entry named like the package first, then the shortest name.
    desktops.sort(key=lambda d: (name not in os.path.basename(d[0]).lower(), len(d[0])))
    if executable:
        if executable not in files:
            raise Error(_("{name} does not contain {file}: its pact is for another version", name=name, file=executable))
        return {"executable": executable, "desktop": desktops[0][0] if desktops else None}
    for file, entry in desktops:
        command = "usr/bin/" + os.path.basename(entry["Exec"].split()[0].strip('"'))
        if command in commands:
            return {"executable": command, "desktop": file}
    if "usr/bin/" + name in commands:
        return {"executable": "usr/bin/" + name, "desktop": None}
    if len(commands) == 1:
        return {"executable": commands[0], "desktop": None}
    if not commands:
        raise NoProgram(_("{name} contains no program to start (is it a library?)", name=name))
    raise NoProgram(_("{name} contains several commands and none is the main one:", name=name) + " "
                + ", ".join(sorted(os.path.basename(c) for c in commands)))


def binary_of(env, base, executable):
    """Full path of the x86-64 file that box64 has to run: the program, or the
    interpreter of a script when the environment contains it."""
    path = os.path.join(base, executable)
    machine = elf.machine(path)
    if machine == elf.X86_64:
        return path
    if machine is not None:
        raise Error(_("{file} is not an x86-64 program", file=path))
    try:
        with open(path, "rb") as f:
            line = f.readline(256).decode(errors="replace")
    except OSError as e:
        raise Error(_("cannot read {path}: {reason}", path=path, reason=e.strerror)) from e
    words = line[2:].split() if line.startswith("#!") else []
    if words and os.path.basename(words[0]) == "env":
        words = words[1:]
    interpreter = os.path.basename(words[0]) if words else "?"
    inside = os.path.join(env.root, "usr/bin", interpreter)
    if elf.machine(inside) == elf.X86_64:
        return inside
    raise Error(_("{file} is a script for {interpreter}, which is not in the x86 environment: not supported yet",
                  file=path, interpreter=interpreter))


def wrapped_by_runner():
    """A function telling whether the runner passes a library to the ARM system."""
    runner = shutil.which(RUNNER)
    content = b""
    if runner:
        with open(runner, "rb") as f:
            content = f.read()
    return lambda name: os.path.exists("/usr/lib/" + name) and b"\0" + name.encode() + b"\0" in content


def libraries_of(env, base, executable, bundled=()):
    """(all, missing, folders): every library a program uses, also indirectly;
    those that neither the program (bundled: its files), the environment nor
    box64 with the ARM system provide; the folders of the bundled ones."""
    where, own = {}, {}
    for package in env.state["packages"].values():
        for file in package["files"]:
            if ".so" in file:
                where.setdefault(os.path.basename(file), os.path.join(env.root, file))
    for file in bundled:
        if ".so" in file and elf.machine(os.path.join(base, file)) == elf.X86_64:
            own.setdefault(os.path.basename(file), file)
    wrapped = wrapped_by_runner()
    seen, queue, missing, folders = set(), [binary_of(env, base, executable)], [], []
    while queue:
        for name in elf.needed(queue.pop()):
            if name in seen or name.startswith("ld-linux"):
                continue
            seen.add(name)
            if name in own:
                queue.append(os.path.join(base, own[name]))
                if os.path.dirname(own[name]) not in folders:
                    folders.append(os.path.dirname(own[name]))
            elif name in where:
                queue.append(where[name])
            elif not wrapped(name):
                missing.append(name)
    return sorted(seen), sorted(missing), folders


def packages_for(env, base, executable, bundled, skip):
    """The packages with the libraries an imported program needs from outside."""
    own = {os.path.basename(f): f for f in bundled if ".so" in f}
    seen, queue, outside = set(), [os.path.join(base, executable)], set()
    while queue:
        for name in elf.needed(queue.pop()):
            if name in seen or name.startswith("ld-linux") or name in NATIVE:
                continue
            seen.add(name)
            if name in own:
                queue.append(os.path.join(base, own[name]))
            else:
                outside.add(name)
    return sorted(set(env.owners(outside).values()) - set(skip))


def pact_of(env, app_dir, name):
    """The complete pact of an installed program."""
    program = env.programs[name]
    if is_windows(env, name):
        return load_pact(app_dir, name, runner=PROTON)
    base = base_of(env, name)
    # Not recorded by versions before 0.3.
    libraries = program.get("libraries") or libraries_of(env, base, program["executable"])[0]
    return load_pact(app_dir, name, libraries, files_of(env, name), os.path.join(base, program["executable"]))


def find_icon(env, name, icon):
    """Full path of an icon of the program, else the name for the icon theme."""
    base = base_of(env, name)
    if icon.startswith("/"):
        inside = os.path.join(base, icon.lstrip("/"))
        return inside if os.path.isfile(inside) else icon
    icon = re.sub(r"\.(svg|png|xpm)$", "", icon)
    best = (-1, icon or "application-x-executable")
    for file in files_of(env, name):
        match = re.fullmatch(r"(?:.*/)?share/(?:pixmaps|icons/hicolor/([^/]+)/apps)/(.+)\.(?:svg|png|xpm)", file)
        if match and match[2] == icon:
            size = match[1] or "1"
            rank = 1000 if size == "scalable" else int(size.split("x")[0]) if size[0].isdigit() else 0
            best = max(best, (rank, os.path.join(base, file)))
        elif env.programs[name].get("imported"):
            # AppImage: next to the menu entry. Browsers and Electron: product_logo_128.png, icon.png.
            stem, extension = os.path.splitext(os.path.basename(file))
            if extension in (".png", ".svg") and "/" not in file and stem == icon:
                best = max(best, (0, os.path.join(base, file)))
            elif re.fullmatch(r"product_logo_(128|256)\.png|icon\.png", os.path.basename(file)):
                best = max(best, (-0.5, os.path.join(base, file)))
    return best[1]


def quote(text):
    """An argument of the Exec key (XDG desktop entry specification)."""
    text = re.sub(r'(["`$\\])', r"\\\1", text).replace("\\", "\\\\").replace("%", "%%")
    return f'"{text}"'


def write_menu(env, name, command):
    """Menu entry that starts the program through ARMistizio."""
    desktop = env.programs[name]["desktop"]
    if is_windows(env, name):
        program = env.programs[name]
        icon = os.path.join(base_of(env, name), program["icon"]) if program["icon"] else ""
        source = {"Name": program["title"], "Exec": "", "Categories": "Game;" if is_game(env, name) else "Utility;",
                  "Icon": icon or ("applications-games" if is_game(env, name) else "application-x-ms-dos-executable")}
    elif desktop:
        source = read_desktop(os.path.join(base_of(env, name), desktop))
    elif env.programs[name].get("imported"):
        source = {"Name": name, "Exec": "%F", "Categories": "Utility;"}
    else:
        return
    lines = ["[Desktop Entry]", "Type=Application"]
    for key, value in source.items():
        if re.fullmatch(r"Name(\[.+\])?", key):
            lines.append(f"{key}={value}" + ("" if is_windows(env, name) else " (x86)"))
        elif re.fullmatch(r"(GenericName|Comment)(\[.+\])?|Categories|StartupWMClass|StartupNotify", key):
            lines.append(f"{key}={value}")
    field = next((f for f in ("%F", "%f", "%U", "%u") if f in source["Exec"].split()), "")
    icon = source.get("Icon", "")
    lines.append(f"Icon={icon if is_windows(env, name) else find_icon(env, name, icon)}")
    lines.append(f"Exec={quote(command)} run {name} {field}".rstrip())
    path = menu_file(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def restore_session():
    """Started by an x86 program: go back to the environment of the desktop."""
    try:
        saved = json.loads(os.environ.pop("ARMISTIZIO_SESSION", "{}"))
    except ValueError:
        return
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def environment_of(env, app_dir, name, pact):
    """Environment variables of a program. HOME stays the user's: settings and
    caches go to the program's folder, documents are where they always are."""
    fixes = os.path.join(app_dir, "fixes")
    own = folder(env, name)
    config = xdg("XDG_CONFIG_HOME", "~/.config")
    data = xdg("XDG_DATA_HOME", "~/.local/share")
    variables = {
        **os.environ,
        "PATH": fixes + ":" + os.environ.get("PATH", "/usr/bin"),
        "ARMISTIZIO_ROOT": env.root,
        "ARMISTIZIO_PROGRAM": name,
        "ARMISTIZIO_COMMAND": os.path.realpath(sys.argv[0]),
        "BOX64_NOBANNER": "1",
        "XDG_CONFIG_HOME": own + "/config",
        "XDG_DATA_HOME": own + "/data",
        "XDG_CACHE_HOME": own + "/cache",
        "XDG_STATE_HOME": own + "/state",
        "XDG_CONFIG_DIRS": config + ":" + (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"),
        "XDG_DATA_DIRS": ":".join([data, os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share",
                                   env.root + "/usr/share"]),
    }
    preload = []
    for library in pact["preload"]:
        # One of the x86 environment, by pattern, is optional.
        preload += (sorted(glob.glob(glob.escape(env.root) + library[6:])) if library.startswith("{root}/")
                    else [os.path.join(fixes, library)])
    if preload:
        variables["BOX64_LD_PRELOAD"] = ":".join(preload)
    for key, value in pact["env"].items():
        variables[key] = value.replace("{root}", env.root).replace("{fixes}", fixes)
        if not value:
            del variables[key]
    variables.pop("ARMISTIZIO_FRONTEND", None)
    if env.programs[name].get("imported"):
        base = base_of(env, name)
        variables["ARMISTIZIO_FILES"] = variables["APPDIR"] = base
        folders = [os.path.join(base, f) for f in env.programs[name]["folders"]]
        variables["BOX64_LD_LIBRARY_PATH"] = ":".join(filter(None, [*folders, variables.get("BOX64_LD_LIBRARY_PATH")]))
    changed = {k for k in {*variables, *os.environ} if variables.get(k) != os.environ.get(k)}
    variables["ARMISTIZIO_SESSION"] = json.dumps({k: os.environ.get(k) for k in sorted(changed)})
    return variables


def processes(env):
    """{program: [pid]} of the x86 processes started from this environment.
    Native programs opened by them (a file manager, ...) are not included."""
    found = {}
    runner = shutil.which(RUNNER)
    runner = os.path.realpath(runner) if runner else None
    protons = tuple(os.path.realpath(p) + "/" for p in runners.protons().values())
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
            if exe != runner and not exe.startswith(protons):
                continue
            with open(f"/proc/{pid}/environ", "rb") as f:
                variables = f.read().split(b"\0")
        except OSError:  # it ended, or belongs to somebody else
            continue
        if b"ARMISTIZIO_ROOT=" + os.fsencode(env.root) in variables:
            for variable in variables:
                if variable.startswith(b"ARMISTIZIO_PROGRAM="):
                    found.setdefault(os.fsdecode(variable[19:]), []).append(int(pid))
    return found


def stop(env, name, force=False, wait=10):
    """Ask a program to close (or end it at once); return whether it did."""
    if name not in env.programs:
        raise Error(_("{name} is not installed", name=name))
    pids = processes(env).get(name, [])
    if not pids:
        raise Error(_("{name} is not running", name=name))
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            pass
    end = time.monotonic() + wait
    while name in processes(env):
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


def tell(text):
    """Say something about a program: started from the menu, nobody sees stderr."""
    print(text, file=sys.stderr)
    if not sys.stderr.isatty() and os.environ.get("ARMISTIZIO_FRONTEND") != "1" and shutil.which("notify-send"):
        with contextlib.suppress(subprocess.TimeoutExpired):  # nobody shows notifications
            subprocess.run(["notify-send", "-a", "ARMistizio", "-i", "armistizio", "ARMistizio", text],
                           check=False, capture_output=True, timeout=10)


def run(env, app_dir, name, args):
    """Start a program and wait for it; return its exit status."""
    if name not in env.programs:
        raise Error(_('{name} is not installed; try "armistizio install {name}"', name=name))
    pact = pact_of(env, app_dir, name)
    own = folder(env, name)
    if is_windows(env, name):
        if name in processes(env):  # Proton would wait for its end, in silence
            raise Error(_("{name} is already running", name=title_of(env, name)))
        # Games choose their own size.
        windows.set_dpi(env.programs[name].get("proton", "steam"), os.path.join(own, "proton"),
                        96 if is_game(env, name) else settings.windows_dpi())
        with screen.dedicated(pact["fullscreen"]) as display:
            return start(env, name, *windows_command(env, name, pact, args, display))
    if not shutil.which(RUNNER):
        raise Error(advice(RUNNER))
    executable = env.programs[name]["executable"]
    path = os.path.join(base_of(env, name), executable)
    binary = binary_of(env, base_of(env, name), executable)
    command = [RUNNER, binary]
    if binary != path:
        command.append(path)
    for part in ("config", "data", "cache", "state"):
        os.makedirs(os.path.join(own, part), exist_ok=True)
    return start(env, name, [*command, *pact["args"], *args], environment_of(env, app_dir, name, pact))


def run_inside(env, app_dir, name, path):
    """Start another Windows program in the environment of an installed one, and wait for it."""
    program, compat = env.programs[name], os.path.join(folder(env, name), "proton")
    if name in processes(env):
        raise Error(_("{name} is already running", name=title_of(env, name)))
    proton, variables = windows.environment(program.get("proton", "steam"), compat,
                                            {**pact_of(env, app_dir, name)["env"], "ARMISTIZIO_ROOT": env.root, "ARMISTIZIO_PROGRAM": name})
    windows.set_dpi(program.get("proton", "steam"), compat, settings.windows_dpi())
    # From the folder of the program: patches look for it there.
    code = start(env, name, [os.path.join(proton, "proton"), "waitforexitandrun", path], variables,
                 os.path.join(base_of(env, name), "" if is_game(env, name) else program["directory"]))
    if not windows.inside(base_of(env, name), program["executable"]):
        raise Error(_("{file} removed the program that starts {name}", file=os.path.basename(path), name=title_of(env, name)))
    return code


def windows_command(env, name, pact, args, display=None):
    """(command, variables, folder to start in) of a Windows game."""
    program = env.programs[name]
    proton, variables = windows.environment(program.get("proton", "steam"), os.path.join(folder(env, name), "proton"),
                                            {**pact["env"], "ARMISTIZIO_ROOT": env.root, "ARMISTIZIO_PROGRAM": name})
    if display:
        variables["DISPLAY"] = display
    return ([os.path.join(proton, "proton"), *windows.command(program, name, pact, args, display)], variables,
            os.path.join(base_of(env, name), program["directory"]))


def start(env, name, command, variables, directory=None):
    """Run the command, write what it says to the log of the program and tell how it ended."""
    log = os.path.join(folder(env, name), "log.txt")
    if os.path.exists(log) and os.path.getsize(log) > LOG_LIMIT:
        os.replace(log, log + ".old")
    with open(log, "a", encoding="utf-8") as output:
        output.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} {name}\n")
        output.flush()
        process = subprocess.Popen(command, env=variables, cwd=directory, stdout=output, stderr=subprocess.STDOUT)
        while True:
            try:
                code = process.wait()
                break
            except KeyboardInterrupt:  # the program got it too: wait for its end
                pass
        output.write(f"=== exit status {code}\n")
    if code > 192 and is_windows(env, name):  # Proton says "ended by signal N" as 256 - N
        code -= 256
    number = -code if code < 0 else code - 128 if 128 < code < 160 else 0
    if number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGKILL):
        print(_("{name} was closed.", name=name), file=sys.stderr)
    elif number:
        try:
            reason = signal.Signals(number).name
        except ValueError:
            reason = f"signal {number}"
        tell(_("{name} crashed ({reason}). Details: {log}", name=name, reason=reason, log=log))
    elif code:
        tell(_("{name} ended with an error (status {code}). Details: {log}", name=name, code=code, log=log))
    return 128 + number if number else code
