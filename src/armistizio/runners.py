# SPDX-License-Identifier: GPL-3.0-or-later
"""The runners: what starts the programs. box64 comes with the system; Proton,
for Windows games, is downloaded here on request, or is the one of Steam."""

import glob
import hashlib
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request

from .environment import Error
from .i18n import _
from .ui import progress

# Published by its author, https://github.com/GloriousEggroll/proton-ge-custom
# To change version: try it on the device first. Games keep the one they have.
GE = {
    "name": "GE-Proton11-20",
    "folder": "GE-Proton11-20-aarch64",
    "url": "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton11-20/GE-Proton11-20-aarch64.tar.gz",
    "size": 683076966,
    "unpacked": 2200 << 20,
    "sha512": "5a6df6321cefea1a84ed3915bb7862f471b61be0b1fb01246fb8e5797e7c8d8805acc5a0b289546d9166b8b947b8704bec4459a37bc29d871341d2c3b489a0eb",
}
STEAM = ("~/.local/share/Steam", "~/.steam/steam")


def folder():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data, "armistizio", "runners")


def own():
    """{name: folder} of the Protons downloaded here."""
    return {name: os.path.join(folder(), name) for name in sorted(os.listdir(folder()) if os.path.isdir(folder()) else [])
            if not name.startswith(".") and os.path.isfile(os.path.join(folder(), name, "proton"))}


def of_steam():
    """Folder of the newest ARM64 Proton of Steam, or None."""
    found = {}
    for steam in STEAM:
        for script in glob.glob(os.path.join(os.path.expanduser(steam), "steamapps/common/Proton*ARM64*/proton")):
            path = os.path.dirname(os.path.realpath(script))
            try:
                with open(os.path.join(path, "version"), encoding="utf-8") as f:
                    found[path] = int(f.read().split()[0])  # date of the build
            except (OSError, ValueError, IndexError):
                found[path] = 0
    return max(found, key=found.get) if found else None


def protons():
    """{identifier: folder}, the one for new games first. The identifier is
    remembered by each game: another Proton could damage its Windows environment."""
    found = own()
    if GE["folder"] in found:
        found = {GE["folder"]: found[GE["folder"]], **found}
    steam = of_steam()
    return {**found, "steam": steam} if steam else found


def users(env, name):
    """The games that need a Proton downloaded here."""
    return sorted(n for n, p in env.programs.items() if p.get("runner") == "proton" and p.get("proton") == name)


def _download(target):
    part = target + ".part"
    text = _("Downloading {name}, MB", name=GE["name"])
    total = GE["size"] >> 20
    error = None
    for attempt in range(5):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have >= GE["size"]:
            break
        try:
            request = urllib.request.Request(GE["url"], headers={"Range": f"bytes={have}-"} if have else {})
            with urllib.request.urlopen(request, timeout=30) as reply, open(part, "ab" if reply.status == 206 else "wb") as f:
                shown = -1
                while block := reply.read(1 << 20):
                    f.write(block)
                    if f.tell() >> 20 != shown and f.tell() <= GE["size"]:
                        shown = f.tell() >> 20
                        progress(text, shown, total)
        except OSError as e:
            error = e
            time.sleep(attempt)
    if not os.path.exists(part) or os.path.getsize(part) < GE["size"]:
        raise Error(_("cannot download {url}: {reason}", url=GE["url"], reason=error or "incomplete"))
    os.replace(part, target)


def install():
    """Download, verify and unpack GE-Proton; nothing is left when it fails."""
    target = os.path.join(folder(), GE["folder"])
    work = os.path.join(folder(), ".new")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    try:
        archive = os.path.join(work, "archive")
        _download(archive)
        print(_("Checking and unpacking {name} ...", name=GE["name"]), flush=True)
        with open(archive, "rb") as f:
            if hashlib.file_digest(f, "sha512").hexdigest() != GE["sha512"]:
                raise Error(_("the checksum of {file} is not the expected one; it was discarded", file=GE["name"]))
        result = subprocess.run(["bsdtar", "-xf", archive, "-C", work, "--no-same-owner"], capture_output=True, text=True, check=False)
        unpacked = os.path.join(work, GE["folder"])
        if result.returncode or not os.path.isfile(os.path.join(unpacked, "proton")):
            raise Error(_("cannot open {name}: the file is damaged or incomplete", name=GE["name"]) + "\n" + result.stderr[-500:])
        os.replace(unpacked, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
