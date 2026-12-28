# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows programs and games, through an ARM64 Proton (runners.py).

Their installer is run, in a Windows environment of that program alone: unlike
the rest, it is not only extracted. The offline installers of GOG are known and
need no answers; any other shows its own windows.
"""

import glob
import json
import mmap
import os
import re
import shlex
import shutil
import signal
import subprocess
import time

from . import pe, runners, settings
from .doctor import advice
from .environment import Error
from .i18n import _
from .ui import choose, confirm, progress

# Of ArchDroid: they let Proton start where Android forbids what it needs.
SHIMS = ("/usr/local/lib/archdroid/proton-shim.so", "/usr/local/lib/archdroid/steam-shim.so")
GAME = "Game"  # folder of a GOG game in the disk C: of its environment
ICON = "armistizio.ico"  # of the other programs, in the disk C:
# Programs that come with another one and are not the one to start.
HELPERS = re.compile(r"unins|setup|install|updat|crash|helper|report", re.I)
INSTALLER = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/DIR=C:\\" + GAME, "/LOG=C:\\setup.log")


def details(path):
    """The version fields of a Windows program: {"ProductName": ...}."""
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        begin = data.find("VS_VERSION_INFO".encode("utf-16le"), 0, 64 << 20)
        text = data[begin:begin + 8192].decode("utf-16le", "replace") if begin >= 0 else ""
        inno = data.find(b"Inno Setup Setup Data", 0, 64 << 20) >= 0
        installer = inno or data.find(b"NullsoftInst", 0, 64 << 20) >= 0
    fields = {"Inno": inno, "Installer": installer}
    for key in ("CompanyName", "InternalName", "ProductName", "ProductVersion"):
        found = re.search(key + "\0+([^\0]+)\0", text)
        fields[key] = found[1].strip() if found else ""
    return fields


def inspect(path):
    """{"title", "version", "game": it is an offline installer of GOG, "installer": it is
    surely an installer} of a Windows program."""
    name = os.path.basename(path)
    if pe.machine(path) not in (pe.I386, pe.X86_64):
        raise Error(_("{name} is not a Windows program for PC (x86), or it is damaged", name=name))
    try:
        found = details(path)
    except (OSError, ValueError) as e:
        raise Error(_("cannot open {name}: the file is damaged or incomplete", name=name)) from e
    title = found["ProductName"]
    if "GOG Galaxy" in found["InternalName"]:
        raise Error(_("{name} does not contain the game: it only installs GOG Galaxy, which is not supported here. "
                      "On gog.com open the game in your library and download the offline installer instead "
                      "(\"offline backup game installers\"): its name starts with setup_", name=name))
    return {"title": title or re.sub(r"\.exe$", "", name, flags=re.I), "version": found["ProductVersion"] or "?",
            "game": bool(found["Inno"] and found["CompanyName"].startswith("GOG") and title), "installer": found["Installer"]}


def environment(chosen, compat, extra):
    """Variables that start a Proton (its identifier) without Steam, on the environment in compat."""
    proton = runners.protons().get(chosen)
    if not proton:
        raise Error(_("the Proton of this program, {name}, is no longer there: install it again", name=chosen) + "\n" + advice("proton"))
    variables = {k: v for k, v in os.environ.items()
                 if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "ARMISTIZIO_FRONTEND")}
    variables.update({
        "STEAM_COMPAT_DATA_PATH": compat, "STEAM_COMPAT_CLIENT_INSTALL_PATH": proton.split("/steamapps/")[0],
        "SteamAppId": "0", "SteamGameId": "0", "STEAM_COMPAT_APP_ID": "0", **extra})
    if all(map(os.path.exists, SHIMS)):
        variables["LD_PRELOAD"] = ":".join(SHIMS)
    return proton, variables


def end(chosen, compat):
    """End everything that runs in one Windows environment."""
    proton, variables = environment(chosen, compat, {"WINEPREFIX": os.path.join(compat, "pfx")})
    for server in glob.glob(os.path.join(proton, "files/bin*/wineserver")):
        for option in ("-k", "-w"):
            try:
                subprocess.run([server, option], env=variables, check=False, capture_output=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass


def settle(chosen, compat, seconds):
    """Wait until nothing runs any more in a Windows environment; return whether it is so."""
    proton, variables = environment(chosen, compat, {"WINEPREFIX": os.path.join(compat, "pfx")})
    for server in glob.glob(os.path.join(proton, "files/bin*/wineserver"))[:1]:
        try:
            subprocess.run([server, "-w"], env=variables, check=False, capture_output=True, timeout=seconds)
        except subprocess.TimeoutExpired:
            return False
    return True


def set_dpi(chosen, compat, dpi):
    """Write the scale of the desktop in the registry, with Windows stopped: it would write its own over it."""
    path = os.path.join(compat, "pfx/user.reg")
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            text = f.read()
    except OSError:
        return
    value = f'"LogPixels"=dword:{dpi:08x}\n'
    section = re.search(r"^\[Control Panel\\\\Desktop\][^\n]*\n(?:#[^\n]*\n)*", text, re.M)
    if not section:
        changed = text.rstrip("\n") + "\n\n[Control Panel\\\\Desktop]\n" + value
    else:
        end_ = text.find("\n[", section.end())
        body = text[section.end():] if end_ < 0 else text[section.end():end_]
        changed = (text[:section.end()] + value + re.sub(r'^"LogPixels"=[^\n]*(\n|$)', "", body, flags=re.M)
                   + ("" if end_ < 0 else text[end_:]))
    if changed == text:
        return
    settle(chosen, compat, 10)
    with open(path + ".new", "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(changed)
    os.replace(path + ".new", path)


def size_of(folder):
    total = 0
    for base, _folders, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                pass
    return total


def install(path, chosen, compat, pact, title):
    """Run the installer; return what is needed to start the game."""
    os.makedirs(compat)
    proton, variables = environment(chosen, compat, pact["env"])
    game = os.path.join(compat, "pfx/drive_c", GAME)
    total = max(1, os.path.getsize(path) >> 20)
    text = _("Installing {name}, MB", name=title)
    log = os.path.join(compat, "install.log")
    with open(log, "wb") as output:
        process = subprocess.Popen([os.path.join(proton, "proton"), "waitforexitandrun", path, *INSTALLER],
                                   env=variables, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        try:
            while process.poll() is None:
                progress(text, min(total - 1, size_of(game) >> 20), total)
                time.sleep(1)
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            end(chosen, compat)
            process.wait()
    if process.returncode or not os.path.isdir(game):
        with open(log, encoding="utf-8", errors="replace") as f:
            detail = "\n".join(f.read().strip().splitlines()[-5:])
        raise Error(_("the installer of {name} failed (status {code})", name=title, code=process.returncode) + "\n" + detail)
    progress(text, total, total)
    return main_task(game, title)


def install_program(path, chosen, compat, pact, found, wanted, yes):
    """Run any installer with its own windows; return what is needed to start what it installed."""
    os.makedirs(compat)
    proton, variables = environment(chosen, compat, pact["env"])
    disk, name = os.path.join(compat, "pfx/drive_c"), os.path.basename(path)
    with open(os.path.join(compat, "install.log"), "wb") as output:
        dpi = settings.windows_dpi()
        if dpi != 96:  # the environment has to exist before: this makes it
            subprocess.run([os.path.join(proton, "proton"), "waitforexitandrun", "cmd.exe", "/c", "exit"], env=variables,
                           stdin=subprocess.DEVNULL, stdout=output, stderr=output, check=False)
            set_dpi(chosen, compat, dpi)
        process = subprocess.Popen([os.path.join(proton, "proton"), "waitforexitandrun", path], env=variables,
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        try:
            process.wait()
            # Some installers go on in another process, or have just started the program.
            if not settle(chosen, compat, 8) and not yes:
                choose(_("{name}: something is still open. Go on when the installation is finished: what is open will be closed.", name=found["title"]),
                       [_("The installation is finished")])
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            end(chosen, compat)
            process.wait()
    named, others = installed_in(disk)
    if wanted:
        named = [p for p in {*named, *others} if ("/" + p.lower()).endswith("/" + wanted.replace("\\", "/").lower().lstrip("/"))]
        if not named:
            raise Error(_("{file} is not among the installed programs: {list}", file=wanted, list=", ".join(others)))
    candidates = named or [p for p in others if not HELPERS.search(os.path.basename(p))] or others
    if not candidates:
        if found["installer"]:
            raise Error(_("the installer of {name} installed nothing: it was cancelled, or it failed", name=found["title"]))
        confirm(_("{file} installed nothing. Is it the program itself, to keep as it is?", file=name), yes)
        os.makedirs(os.path.join(disk, "Program"))
        shutil.copy2(path, os.path.join(disk, "Program", name))
        candidates = ["Program/" + name]
    executable = candidates[0] if len(candidates) == 1 else choose(_("Which of these is the program to start?"), sorted(candidates))
    icon = pe.icon(os.path.join(disk, executable))
    if icon:
        with open(os.path.join(disk, ICON), "wb") as f:
            f.write(icon)
    return {"base": "", "executable": executable, "arguments": [], "directory": os.path.dirname(executable) or ".",
            "icon": ICON if icon else ""}


def installed_in(disk):
    """(programs with a shortcut, all the programs) in a disk C:, without those of Windows."""
    others, shortcuts = [], []
    for base, folders, names in os.walk(disk):
        if base == disk:
            folders[:] = [f for f in folders if f.lower() != "windows"]
        for name in names:
            path = os.path.join(base, name)
            if os.path.islink(path):  # of Proton
                continue
            if name.lower().endswith(".exe"):
                others.append(os.path.relpath(path, disk))
            elif name.lower().endswith(".lnk"):
                shortcuts.append(path)
    named = set()
    for path in shortcuts:
        with open(path, "rb") as f:
            data = f.read(1 << 16)
        # The target is written in the shortcut as it is, in one or two bytes for character.
        for text in (data.decode("latin-1"), data.decode("utf-16le", "ignore"), data[1:].decode("utf-16le", "ignore")):
            for target in re.findall(r"[Cc]:\\[^\0:*?\"<>|]+?\.exe", text, re.I):
                there = inside(disk, target[3:])
                if there in others and not HELPERS.search(os.path.basename(there)):
                    named.add(there)
    return sorted(named), sorted(others)


def inside(game, path):
    """A Windows path of the game as a real one, relative to its folder: upper
    and lower case do not count. None when it is missing or leads outside."""
    here = game
    for part in filter(None, path.replace("\\", "/").split("/")):
        try:
            names = os.listdir(here)
        except OSError:
            return None
        same = [n for n in names if n == part] or [n for n in names if n.lower() == part.lower()]
        if part in (".", "..") or not same:
            return None
        here = os.path.join(here, same[0])
    root = os.path.realpath(game)
    return os.path.relpath(here, game) if (os.path.realpath(here) + "/").startswith(root + "/") else None


def main_task(game, title):
    """The program that GOG starts for this game, from its goggame-ID.info."""
    for file in sorted(glob.glob(os.path.join(glob.escape(game), "goggame-*.info"))):
        try:
            with open(file, encoding="utf-8-sig") as f:
                tasks = json.load(f).get("playTasks", [])
            tasks = [t for t in tasks if t.get("type") == "FileTask" and t.get("path", "").lower().endswith(".exe")]
            tasks.sort(key=lambda t: not t.get("isPrimary"))
            for task in tasks:
                executable = inside(game, task["path"])
                if executable:
                    words = shlex.split(task.get("arguments") or "", posix=False)
                    icon = os.path.basename(file)[:-len(".info")] + ".ico"
                    return {"executable": executable, "arguments": [w.strip('"') for w in words],
                            "directory": inside(game, task.get("workingDir") or "") or os.path.dirname(executable) or ".",
                            "icon": icon if os.path.isfile(os.path.join(game, icon)) else ""}
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    raise Error(_("{name} was installed, but the program that starts it was not found", name=title))


def command(program, name, pact, args, display=None):
    """What starts the game, after "proton"; display: its own, see screen.py."""
    path = "C:\\" + os.path.join(program.get("base", GAME), program["executable"]).replace("/", "\\")
    # Files of this system are on the disk Z:.
    args = ["Z:" + os.path.abspath(a).replace("/", "\\") if os.path.exists(a) else a for a in args]
    size = pact["fullscreen"] if display else pact["desktop"]
    desktop = ["explorer.exe", f"/desktop={name},{size}"] if size else []
    return ["waitforexitandrun", *desktop, path, *program["arguments"], *pact["args"], *args]
