#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build ARMistizio. This file alone decides what gets installed.

build.py build OUT   create OUT/root/{bin,share} and OUT/build-info
build.py check OUT   exit 0 when OUT matches the current sources
"""

import hashlib
import os
import shutil
import subprocess
import sys

SOURCE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
# The fixes run inside x86-64 programs, so they are x86-64 code whatever the
# build machine is. No x86 headers or libraries are needed.
CLANG = ["clang", "--target=x86_64-linux-gnu", "-shared", "-fPIC", "-O2", "-Wall", "-Werror",
         "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-nostdlib", "-fuse-ld=lld"]
LIBRARIES = {"libbox64fix.so": "box64fix.c", "libredirect.so": "redirect.c",
             "libgtk3fix.so": "gtk3fix.c", "libchromiumfix.so": "chromiumfix.c",
             "libx11fix.so": "x11fix.c", "libexecfix.so": "execfix.c",
             "libwebkitfix.so": "webkitfix.c", "libfullscreenfix.so": "fullscreenfix.c"}


def inputs():
    """Every source file of the build, relative to SOURCE."""
    found = ["README.md", "LICENSE", "tools/build.py"]
    for top in ("src", "fixes", "pacts", "data"):
        for folder, dirs, files in os.walk(os.path.join(SOURCE, top)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            found += [os.path.relpath(os.path.join(folder, f), SOURCE)
                      for f in files if not f.endswith(".pyc")]
    return sorted(found)


def digest():
    total = hashlib.sha256()
    for name in inputs():
        with open(os.path.join(SOURCE, name), "rb") as f:
            total.update(f"{name}\0{hashlib.sha256(f.read()).hexdigest()}\n".encode())
    return total.hexdigest()


def version():
    scope = {}
    with open(os.path.join(SOURCE, "src/armistizio/__init__.py"), encoding="utf-8") as f:
        exec(f.read(), scope)
    return scope["__version__"]


def put(source, target, mode):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(os.path.join(SOURCE, source), target)
    os.chmod(target, mode)


def build(out):
    info = os.path.join(out, "build-info")
    root = os.path.join(out, "root")
    if os.path.exists(info):  # an interrupted build must never look complete
        os.remove(info)
    if os.path.isdir(root):
        shutil.rmtree(root)
    app = os.path.join(root, "share/armistizio/app")
    doc = os.path.join(root, "share/doc/armistizio")
    stamp = digest()

    put("src/armistizio.in", os.path.join(root, "bin/armistizio"), 0o755)
    for name in inputs():
        if name.startswith("src/armistizio/"):
            put(name, os.path.join(app, "python", name[len("src/"):]), 0o644)
        elif name.startswith("pacts/"):
            put(name, os.path.join(app, name), 0o644)
    put("data/armistizio.desktop", os.path.join(root, "share/applications/armistizio.desktop"), 0o644)
    put("data/armistizio.svg", os.path.join(root, "share/icons/hicolor/scalable/apps/armistizio.svg"), 0o644)
    for name in ("bwrap", "zenity"):
        put("fixes/" + name, os.path.join(app, "fixes", name), 0o755)
    for library, source in LIBRARIES.items():
        target = os.path.join(app, "fixes", library)
        subprocess.run(CLANG + [f"-Wl,-soname,{library}", "-o", target,
                                os.path.join(SOURCE, "fixes", source)], check=True)
        with open(target, "rb") as f:
            header = f.read(20)
        if header[:4] != b"\x7fELF" or header[18:20] != b"\x3e\x00":
            sys.exit(f"{library} is not an x86-64 library")
        os.chmod(target, 0o644)
    for name in ("README.md", "LICENSE"):
        put(name, os.path.join(doc, name), 0o644)

    with open(info, "w", encoding="utf-8") as f:
        f.write(f"source={SOURCE}\nversion={version()}\ndigest={stamp}\n")


def check(out):
    try:
        with open(os.path.join(out, "build-info"), encoding="utf-8") as f:
            return f"digest={digest()}" in f.read().splitlines()
    except OSError:
        return False


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("build", "check"):
        sys.exit(__doc__)
    if sys.argv[1] == "check":
        sys.exit(0 if check(sys.argv[2]) else 1)
    build(os.path.abspath(sys.argv[2]))
