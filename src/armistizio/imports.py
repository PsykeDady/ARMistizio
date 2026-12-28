# SPDX-License-Identifier: GPL-3.0-or-later
"""Import of programs from files: folder, archive, .deb, AppImage.

What is imported is untrusted. Nothing of it is run here (no install scripts,
no AppRun), and no link may lead outside its folder.
"""

import contextlib
import os
import re
import shutil
import stat
import struct
import subprocess

from . import elf
from .doctor import advice
from .environment import Error
from .i18n import _

# Beginning of the files that bsdtar may open. It knows other formats, one of
# which (mtree) could make it read any file of the user.
ARCHIVES = (b"\x1f\x8b", b"BZh", b"\xfd7zXZ\0", b"\x28\xb5\x2f\xfd", b"PK\x03\x04", b"\xed\xab\xee\xdb", b"7z\xbc\xaf")
HELPERS = re.compile(r"crashpad|chrome[-_]sandbox|crash.?(handler|report)|updat|uninstall|helper", re.I)
VERSION = re.compile(r"[-_ ]v?(\d+(?:\.\d+)+[\w.+~]*|\d{6,}|\d+(?=[-_.]))")


class Choice(Exception):
    """Several programs are possible: the user has to choose one."""

    def __init__(self, candidates):
        super().__init__()
        self.candidates = candidates


def refuse_architecture(kind, name):
    if kind == "arm64":
        raise Error(_("{name} is already for ARM: it does not need ARMistizio, start it directly", name=name))
    if kind == "windows":
        raise Error(_("{name} contains a Windows program: for now only the offline installers of GOG games are supported", name=name))
    if kind == "other":
        raise Error(_("{name} is for another kind of processor: only 64-bit x86 programs (x86-64) are supported", name=name))


def inspect(path):
    """"folder", "deb", "appimage", "archive" or "windows"; an Error for anything else."""
    name = os.path.basename(path.rstrip("/"))
    if os.path.isdir(path):
        return "folder"
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise Error(_("{name} is not a file", name=name))
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError as e:
        raise Error(_("cannot read {path}: {reason}", path=path, reason=e.strerror)) from e
    if head.startswith(b"!<arch>\ndebian-binary"):
        return "deb"
    kind = elf.architecture(path)
    if kind == "windows":
        return kind
    if kind:
        refuse_architecture(kind, name)
        if head[8:11] == b"AI\x02":
            return "appimage"
        if head[8:11] == b"AI\x01":
            raise Error(_("{name} is an AppImage of the old type 1, not supported", name=name))
        raise Error(_("{name} is a single program file: import the folder or the archive it comes from", name=name))
    if head.startswith(ARCHIVES) or head[257:262] == b"ustar":
        return "archive"
    raise Error(_("{name} is damaged, or is not a folder, an archive (tar, zip), a .deb or an AppImage", name=name))


def _run(command, name, accepted=(0,)):
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", check=False,
                                stdin=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise Error(advice(e.filename)) from e
    if result.returncode not in accepted:
        detail = "\n".join(result.stderr.strip().splitlines()[-5:])
        raise Error(_("cannot open {name}: the file is damaged or incomplete", name=name) + (f"\n{detail}" if detail else ""))
    return result.stdout


def _bsdtar(archive, target, name):
    # bsdtar refuses absolute paths, ".." and going through links.
    _run(["bsdtar", "-xf", archive, "-C", target, "--no-same-owner", "--no-same-permissions",
          "--no-acls", "--no-xattrs", "--no-fflags"], name)


def _deb(path, target, work, name):
    """Extract the files; return the fields of the control file."""
    members = _run(["bsdtar", "-tf", path], name).split()
    fields = {}
    for part in ("control.tar", "data.tar"):
        member = next((m for m in members if re.fullmatch(re.escape(part) + r"(\.\w+)?", m)), None)
        if member is None:
            raise Error(_("cannot open {name}: the file is damaged or incomplete", name=name))
        _run(["bsdtar", "-xf", path, "-C", work, member], name)
        if part == "data.tar":
            _bsdtar(os.path.join(work, member), target, name)
        else:  # the install scripts next to it are never extracted
            text = _run(["bsdtar", "-xOf", os.path.join(work, member), "--include", "./control", "--include", "control"], name)
            fields = dict(re.findall(r"^([A-Za-z-]+):[ \t]*(.*)$", text, re.M))
        os.remove(os.path.join(work, member))
    if fields.get("Architecture") not in ("amd64", "all"):
        refuse_architecture("arm64" if fields.get("Architecture") == "arm64" else "other", name)
    return fields


def _appimage(path, target, name):
    """The files follow the ELF part, as a squashfs image."""
    with open(path, "rb") as f:
        head = f.read(64)
        offset = struct.unpack_from("<Q", head, 40)[0] + struct.unpack_from("<H", head, 58)[0] * struct.unpack_from("<H", head, 60)[0]
        f.seek(offset)
        if f.read(4) != b"hsqs":
            raise Error(_("cannot open {name}: the file is damaged or incomplete", name=name))
    # 2: something not essential could not be written (owners, devices).
    _run(["unsquashfs", "-no-progress", "-no-xattrs", "-force", "-dest", target, "-offset", str(offset), path], name, (0, 2))


def unpack(kind, path, target, work):
    """Put the files in target; return {"name", "version"}, guessed if needed."""
    name = os.path.basename(path.rstrip("/"))
    fields = {}
    if kind == "folder":
        if os.path.commonpath([os.path.realpath(path), os.path.realpath(target)]) == os.path.realpath(path):
            raise Error(_("this folder contains the data of ARMistizio itself"))
        os.rmdir(target)
        try:
            shutil.copytree(path, target, symlinks=True)
        except (shutil.Error, OSError) as e:
            raise Error(_("cannot copy {name}: {reason}", name=name, reason=e)) from e
    elif kind == "deb":
        fields = _deb(path, target, work, name)
    elif kind == "appimage":
        _appimage(path, target, name)
    else:
        _bsdtar(path, target, name)
    clean(target)
    stem = re.sub(r"(\.(tar|tgz|tbz2|txz|tzst|gz|xz|zst|bz2|zip|deb|rpm|7z|appimage))+$", "", name, flags=re.I)
    version = VERSION.search(stem)
    title = stem[:version.start()] if version else re.split(r"[-_.](?:x86[-_]64|amd64|x64|linux)", stem, flags=re.I)[0]
    title = re.sub(r"[-_.](x86[-_]64|amd64|x64|linux)$", "", title, flags=re.I)
    return {"name": identifier(fields.get("Package") or title),
            "version": fields.get("Version") or (version[1] if version else "?")}


def identifier(text):
    """A name usable as folder, command argument and menu entry."""
    text = re.sub(r"[^a-z0-9+_.-]+", "-", text.lower()).strip("-_.+")[:60]
    return text or "program"


def clean(target):
    """Keep only files, folders and links that stay inside target."""
    root = os.path.realpath(target)
    links = []
    for folder, folders, names in os.walk(target):
        for name in list(folders) + names:
            path = os.path.join(folder, name)
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode):
                links.append(path)
            elif stat.S_ISDIR(mode):
                os.chmod(path, 0o755)
            elif stat.S_ISREG(mode):
                os.chmod(path, 0o755 if mode & 0o111 else 0o644)
            else:  # device, pipe, socket
                os.remove(path)
    for path in links:
        goal = os.readlink(path)
        if goal.startswith("/"):  # of a package made to be installed in /
            os.remove(path)
            os.symlink(os.path.relpath(root + os.path.normpath(goal), os.path.realpath(os.path.dirname(path))), path)
    outside = [p for p in links if not (os.path.realpath(p) + "/").startswith(root + "/")]
    for path in outside:
        os.remove(path)


def list_files(target):
    """Every file and link, relative to target."""
    return sorted(os.path.relpath(os.path.join(folder, name), target)
                  for folder, folders, names in os.walk(target)
                  for name in names + [f for f in folders if os.path.islink(os.path.join(folder, f))])


def plain(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def find_main(target, files, name, wanted, read_desktop):
    """(executable, desktop or None). wanted: given by the user or by a recipe."""
    real = {}
    for file in files:
        path = os.path.join(target, file)
        if ".so" not in os.path.basename(file) and elf.is_program(path):
            # Links to the same program count once, under its real name.
            real[os.path.relpath(os.path.realpath(path), os.path.realpath(target))] = None
    desktops = []
    for file in files:
        if file.endswith(".desktop") and ("/" not in file or re.search(r"(^|/)share/applications/", file)):
            entry = read_desktop(os.path.join(target, file))
            if entry.get("Exec") and entry.get("NoDisplay") != "true" and entry.get("Terminal") != "true":
                desktops.append((file, entry))
    desktops.sort(key=lambda d: (name not in d[0].lower(), "/" not in d[0], len(d[0])))
    desktop = desktops[0][0] if desktops else None

    if not real:
        kinds = {elf.architecture(os.path.join(target, f)) for f in files}
        for kind in ("arm64", "windows", "other"):
            if kind in kinds:
                refuse_architecture(kind, name)
        raise Error(_("{name} contains no x86-64 program", name=name))
    if wanted:
        found = [f for f in real if f == wanted or f.endswith("/" + os.path.basename(wanted))
                 or f == os.path.basename(wanted)]
        if wanted in found or len(found) == 1:
            return (wanted if wanted in found else found[0]), desktop
        if os.path.lexists(os.path.join(target, wanted)):
            raise Error(_("{file} is not an x86-64 program", file=wanted))

    names = [name]
    for file, entry in desktops:
        words = [w.strip('"') for w in entry["Exec"].split() if "=" not in w and os.path.basename(w) != "env"]
        command = os.path.basename(words[0]) if words else ""
        for candidate in files:
            if os.path.basename(candidate) == command:
                inside = os.path.relpath(os.path.realpath(os.path.join(target, candidate)), os.path.realpath(target))
                if inside in real:
                    return inside, file
        # A script, or AppRun: look for the program it is likely to start.
        names += [command, entry.get("Icon", ""), entry.get("Name", "")]
    candidates = [f for f in real if not HELPERS.search(os.path.basename(f))] or list(real)
    if len(candidates) == 1:
        return candidates[0], desktop
    for word in filter(None, map(plain, names)):
        same = [f for f in candidates if plain(os.path.basename(f)) in (word, word + "bin")]
        if len(same) == 1:
            return same[0], desktop
    candidates.sort(key=lambda f: -os.path.getsize(os.path.join(target, f)))
    raise Choice(candidates[:12])


@contextlib.contextmanager
def staging(data):
    """An empty folder on the same disk as the programs; removed at the end."""
    base = os.path.join(data, "programs", ".import")
    shutil.rmtree(base, ignore_errors=True)
    try:
        os.makedirs(os.path.join(base, "files"))
        os.makedirs(os.path.join(base, "work"))
        yield os.path.join(base, "files"), os.path.join(base, "work")
    finally:
        shutil.rmtree(base, ignore_errors=True)
