# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed programs: recipe, menu entry, start and removal."""

import configparser
import fnmatch
import os
import re
import shutil
import signal
import subprocess
import sys
import tomllib
from datetime import datetime

from . import elf
from .environment import Error

RUNNER = "box64"
LOG_LIMIT = 5 << 20


def xdg(variable, fallback):
    value = os.environ.get(variable, "")
    return value if value.startswith("/") else os.path.expanduser(fallback)


def load_recipe(app_dir, name=None, libraries=(), files=()):
    """The generic recipe, completed by those of the tags that match the
    libraries or the files of the program, or that its own recipe names, and by its own."""
    folder_ = os.path.join(app_dir, "recipes")

    def read(*path):
        try:
            with open(os.path.join(folder_, *path), "rb") as f:
                return tomllib.load(f)
        except FileNotFoundError:
            return {}
        except tomllib.TOMLDecodeError as e:
            raise Error(f"the recipe {os.path.join(*path)} is not valid: {e}") from e

    own = read("programs", name + ".toml") if name else {}
    tags = {}
    if os.path.isdir(os.path.join(folder_, "tags")):
        for file in sorted(os.listdir(os.path.join(folder_, "tags"))):
            tag, extension = os.path.splitext(file)
            if extension == ".toml":
                data = read("tags", file)
                match = data.get("match", {})
                if (tag in own.get("tags", [])
                        or any(fnmatch.filter(libraries, pattern) for pattern in match.get("libraries", []))
                        or any(fnmatch.filter(files, pattern) for pattern in match.get("files", []))):
                    tags[tag] = data
    recipe = {"skip_packages": [], "packages": [], "preload": [], "args": [], "env": {}, "fix": []}
    for data in (read("default.toml"), *tags.values(), own):
        for key, value in recipe.items():
            if isinstance(value, list):
                value += data.get(key, [])
            else:
                value.update(data.get(key, {}))
    recipe["tags"] = list(tags)
    recipe["tested"] = own.get("tested")
    recipe["executable"] = own.get("executable")
    return recipe


def folder(env, name):
    return os.path.join(env.data, "programs", name)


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
    """The executable (given by the recipe, or looked for) and the menu entry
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
            raise Error(f"{name} does not contain {executable}: its recipe is for another version")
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
        raise Error(f"{name} contains no program to start (is it a library?)")
    raise Error(f"{name} contains several commands and none is the main one: "
                + ", ".join(sorted(os.path.basename(c) for c in commands)))


def binary_of(env, executable):
    """The x86-64 file that box64 has to run: the program, or the interpreter
    of a script when the environment contains it."""
    path = os.path.join(env.root, executable)
    machine = elf.machine(path)
    if machine == elf.X86_64:
        return executable
    if machine is not None:
        raise Error(f"{path} is not an x86-64 program")
    try:
        with open(path, "rb") as f:
            line = f.readline(256).decode(errors="replace")
    except OSError as e:
        raise Error(f"cannot read {path}: {e.strerror}") from e
    words = line[2:].split() if line.startswith("#!") else []
    if words and os.path.basename(words[0]) == "env":
        words = words[1:]
    interpreter = os.path.basename(words[0]) if words else "?"
    inside = "usr/bin/" + interpreter
    if elf.machine(os.path.join(env.root, inside)) == elf.X86_64:
        return inside
    raise Error(f"{path} is a script for {interpreter}, which is not in the x86 environment: not supported yet")


def libraries_of(env, executable):
    """(all, missing): every library a program uses, also indirectly, and those
    that neither the environment nor box64 with the ARM system provide."""
    where = {}
    for package in env.state["packages"].values():
        for file in package["files"]:
            if ".so" in file:
                where.setdefault(os.path.basename(file), os.path.join(env.root, file))
    runner = shutil.which(RUNNER)
    wrapped = b""
    if runner:
        with open(runner, "rb") as f:
            wrapped = f.read()
    seen, queue, missing = set(), [os.path.join(env.root, binary_of(env, executable))], []
    while queue:
        for name in elf.needed(queue.pop()):
            if name in seen or name.startswith("ld-linux"):
                continue
            seen.add(name)
            if name in where:
                queue.append(where[name])
            elif not (os.path.exists("/usr/lib/" + name) and b"\0" + name.encode() + b"\0" in wrapped):
                missing.append(name)
    return sorted(seen), sorted(missing)


def recipe_of(env, app_dir, name):
    """The complete recipe of an installed program."""
    program = env.programs[name]
    # Not recorded by versions before 0.3.
    libraries = program.get("libraries") or libraries_of(env, program["executable"])[0]
    return load_recipe(app_dir, name, libraries, env.state["packages"][name]["files"])


def find_icon(env, name, icon):
    """Full path of an icon of the environment, else the name for the icon theme."""
    if not icon:
        return "application-x-executable"
    if icon.startswith("/"):
        inside = os.path.join(env.root, icon.lstrip("/"))
        return inside if os.path.isfile(inside) else icon
    best = (-1, icon)
    for file in env.state["packages"][name]["files"]:
        match = re.fullmatch(r"usr/share/(?:pixmaps|icons/hicolor/([^/]+)/apps)/(.+)\.(?:svg|png|xpm)", file)
        if match and match[2] == icon:
            size = match[1] or "1"
            rank = 1000 if size == "scalable" else int(size.split("x")[0]) if size[0].isdigit() else 0
            best = max(best, (rank, os.path.join(env.root, file)))
    return best[1]


def quote(text):
    """An argument of the Exec key (XDG desktop entry specification)."""
    text = re.sub(r'(["`$\\])', r"\\\1", text).replace("\\", "\\\\").replace("%", "%%")
    return f'"{text}"'


def write_menu(env, name, command):
    """Menu entry that starts the program through ARMistizio."""
    desktop = env.programs[name]["desktop"]
    if not desktop:
        return
    source = read_desktop(os.path.join(env.root, desktop))
    lines = ["[Desktop Entry]", "Type=Application"]
    for key, value in source.items():
        if re.fullmatch(r"Name(\[.+\])?", key):
            lines.append(f"{key}={value} (x86)")
        elif re.fullmatch(r"(GenericName|Comment)(\[.+\])?|Categories|StartupWMClass|StartupNotify", key):
            lines.append(f"{key}={value}")
    field = next((f for f in ("%F", "%f", "%U", "%u") if f in source["Exec"].split()), "")
    lines.append(f"Icon={find_icon(env, name, source.get('Icon', ''))}")
    lines.append(f"Exec={quote(command)} run {name} {field}".rstrip())
    path = menu_file(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def environment_of(env, app_dir, name, recipe):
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
        "BOX64_NOBANNER": "1",
        "XDG_CONFIG_HOME": own + "/config",
        "XDG_DATA_HOME": own + "/data",
        "XDG_CACHE_HOME": own + "/cache",
        "XDG_STATE_HOME": own + "/state",
        "XDG_CONFIG_DIRS": config + ":" + (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"),
        "XDG_DATA_DIRS": ":".join([data, os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share",
                                   env.root + "/usr/share"]),
    }
    if recipe["preload"]:
        variables["BOX64_LD_PRELOAD"] = ":".join(os.path.join(fixes, lib) for lib in recipe["preload"])
    for key, value in recipe["env"].items():
        variables[key] = value.replace("{root}", env.root).replace("{fixes}", fixes)
    return variables


def run(env, app_dir, name, args):
    """Start a program and wait for it; return its exit status."""
    if name not in env.programs:
        raise Error(f'{name} is not installed; try "armistizio install {name}"')
    if not shutil.which(RUNNER):
        raise Error(f'{RUNNER} is missing; see "armistizio doctor"')
    executable = env.programs[name]["executable"]
    binary = binary_of(env, executable)
    command = [RUNNER, os.path.join(env.root, binary)]
    if binary != executable:
        command.append(os.path.join(env.root, executable))
    recipe = recipe_of(env, app_dir, name)
    own = folder(env, name)
    for part in ("config", "data", "cache", "state"):
        os.makedirs(os.path.join(own, part), exist_ok=True)
    log = os.path.join(own, "log.txt")
    if os.path.exists(log) and os.path.getsize(log) > LOG_LIMIT:
        os.replace(log, log + ".old")
    with open(log, "a", encoding="utf-8") as output:
        output.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} {name}\n")
        output.flush()
        process = subprocess.Popen([*command, *recipe["args"], *args],
                                   env=environment_of(env, app_dir, name, recipe),
                                   stdout=output, stderr=subprocess.STDOUT)
        while True:
            try:
                code = process.wait()
                break
            except KeyboardInterrupt:  # the program got it too: wait for its end
                pass
        output.write(f"=== exit status {code}\n")
    number = -code if code < 0 else code - 128 if 128 < code < 160 else 0
    if number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGKILL):
        print(f"{name} was closed.", file=sys.stderr)
    elif number:
        try:
            reason = signal.Signals(number).name
        except ValueError:
            reason = f"signal {number}"
        print(f"{name} crashed ({reason}). Details: {log}", file=sys.stderr)
    elif code:
        print(f"{name} ended with an error (status {code}). Details: {log}", file=sys.stderr)
    return 128 + number if number else code
