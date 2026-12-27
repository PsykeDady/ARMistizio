# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only check of the runtime requirements."""

import os

# program: (what it is for, Arch package or None when not in the repositories)
PROGRAMS = {
    "box64": ("runs x86-64 programs", None),
    "pacman": ("reads the Arch x86-64 repositories", "pacman"),
    "fakeroot": ("updates the x86-64 package lists without root", "fakeroot"),
    "gpg": ("prepares the Arch signing keys", "gnupg"),
    "gpgv": ("verifies package signatures", "gnupg"),
    "bsdtar": ("extracts packages", "libarchive"),
}
KEYRING = "/usr/share/pacman/keyrings/archlinux.gpg"
FIXES = ("libbox64fix.so", "libredirect.so", "libgtk3fix.so", "libchromiumfix.so", "bwrap")


def doctor(app_dir, machine, which, is_file):
    """Print one line per requirement; return 0 when nothing is missing."""
    missing, packages = 0, []

    def report(ok, name, text):
        nonlocal missing
        missing += not ok
        print(f"  {'ok     ' if ok else 'MISSING'} {name}: {text}")

    report(machine in ("aarch64", "arm64"), "ARM64 system", machine)
    for name, (purpose, package) in PROGRAMS.items():
        path = which(name)
        report(bool(path), name, path or purpose)
        if not path and package and package not in packages:
            packages.append(package)
    found = is_file(KEYRING)
    report(found, "Arch Linux signing keys", KEYRING)
    if not found:
        packages.append("archlinux-keyring")
    for name in FIXES:
        path = os.path.join(app_dir, "fixes", name)
        report(is_file(path), f"fix {name}", path)

    if packages:
        print("On Arch Linux ARM: sudo pacman -S --needed " + " ".join(packages))
    if not which("box64"):
        print("box64 is not in the Arch Linux ARM repositories: ArchDroid builds it from its app, "
              "or see https://github.com/ptitSeb/box64")
    return 1 if missing else 0
