# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows games, through the ARM64 Proton that Steam downloads.

For now only the offline installers of GOG. The installer is run, in a Windows
environment of that game alone: unlike the rest, it is not only extracted.
"""

import glob
import json
import mmap
import os
import re
import shlex
import signal
import subprocess
import time

from .doctor import advice
from .environment import Error
from .i18n import _
from .ui import progress

STEAM = ("~/.local/share/Steam", "~/.steam/steam")
# Of ArchDroid: they let Proton start where Android forbids what it needs.
SHIMS = ("/usr/local/lib/archdroid/proton-shim.so", "/usr/local/lib/archdroid/steam-shim.so")
GAME = "Game"  # folder of the game in the disk C: of its environment
INSTALLER = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/DIR=C:\\" + GAME, "/LOG=C:\\setup.log")


def find_proton():
    """Folder of the newest ARM64 Proton of Steam, or None."""
    found = {}
    for steam in STEAM:
        for script in glob.glob(os.path.join(os.path.expanduser(steam), "steamapps/common/Proton*ARM64*/proton")):
            folder = os.path.dirname(os.path.realpath(script))
            try:
                with open(os.path.join(folder, "version"), encoding="utf-8") as f:
                    found[folder] = int(f.read().split()[0])  # date of the build
            except (OSError, ValueError, IndexError):
                found[folder] = 0
    return max(found, key=found.get) if found else None


def details(path):
    """The version fields of a Windows program: {"ProductName": ...}."""
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        begin = data.find("VS_VERSION_INFO".encode("utf-16le"), 0, 64 << 20)
        text = data[begin:begin + 8192].decode("utf-16le", "replace") if begin >= 0 else ""
        inno = data.find(b"Inno Setup Setup Data", 0, 64 << 20) >= 0
    fields = {"Inno": inno}
    for key in ("CompanyName", "InternalName", "ProductName", "ProductVersion"):
        found = re.search(key + "\0+([^\0]+)\0", text)
        fields[key] = found[1].strip() if found else ""
    return fields


def inspect(path):
    """{"title", "version"} of an offline installer of GOG; an Error for anything else."""
    name = os.path.basename(path)
    try:
        found = details(path)
    except (OSError, ValueError) as e:
        raise Error(_("cannot open {name}: the file is damaged or incomplete", name=name)) from e
    title = found["ProductName"]
    if "GOG Galaxy" in found["InternalName"]:
        raise Error(_("{name} does not contain the game: it only installs GOG Galaxy, which is not supported here. "
                      "On gog.com open the game in your library and download the offline installer instead "
                      "(\"offline backup game installers\"): its name starts with setup_", name=name))
    if not found["Inno"] or not found["CompanyName"].startswith("GOG") or not title:
        raise Error(_("{name} is a Windows program: for now only the offline installers of GOG games are supported", name=name))
    return {"title": title, "version": found["ProductVersion"] or "?"}


def environment(compat, extra):
    """Variables that start Proton without Steam, on the environment in compat."""
    proton = find_proton()
    if not proton:
        raise Error(advice("proton"))
    variables = {k: v for k, v in os.environ.items()
                 if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "ARMISTIZIO_FRONTEND")}
    variables.update({
        "STEAM_COMPAT_DATA_PATH": compat, "STEAM_COMPAT_CLIENT_INSTALL_PATH": proton.split("/steamapps/")[0],
        "SteamAppId": "0", "SteamGameId": "0", "STEAM_COMPAT_APP_ID": "0", **extra})
    if all(map(os.path.exists, SHIMS)):
        variables["LD_PRELOAD"] = ":".join(SHIMS)
    return proton, variables


def end(compat):
    """End everything that runs in one Windows environment."""
    proton, variables = environment(compat, {"WINEPREFIX": os.path.join(compat, "pfx")})
    for server in glob.glob(os.path.join(proton, "files/bin*/wineserver")):
        for option in ("-k", "-w"):
            try:
                subprocess.run([server, option], env=variables, check=False, capture_output=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass


def size_of(folder):
    total = 0
    for base, _folders, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                pass
    return total


def install(path, compat, recipe, title):
    """Run the installer; return what is needed to start the game."""
    os.makedirs(compat)
    proton, variables = environment(compat, recipe["env"])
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
            end(compat)
            process.wait()
    if process.returncode or not os.path.isdir(game):
        with open(log, encoding="utf-8", errors="replace") as f:
            detail = "\n".join(f.read().strip().splitlines()[-5:])
        raise Error(_("the installer of {name} failed (status {code})", name=title, code=process.returncode) + "\n" + detail)
    progress(text, total, total)
    return main_task(game, title)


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


def command(program, name, recipe, args):
    """What starts the game, after "proton"."""
    path = "C:\\" + GAME + "\\" + program["executable"].replace("/", "\\")
    desktop = ["explorer.exe", f"/desktop={name},{recipe['desktop']}"] if recipe["desktop"] else []
    return ["waitforexitandrun", *desktop, path, *program["arguments"], *recipe["args"], *args]
