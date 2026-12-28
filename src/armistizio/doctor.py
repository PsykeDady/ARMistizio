# SPDX-License-Identifier: GPL-3.0-or-later
"""What ARMistizio needs on this system: read-only, it never installs anything.

One list for the command, the installer, the window and the messages shown
when something is missing. The idea (feature, package, exact command) is that
of the Dependency Advisor of AQTRunCat.
"""

import importlib.util
import os
import platform
import shutil

from .i18n import _

KEYRING = "/usr/share/pacman/keyrings/archlinux.gpg"
WEBKIT = "/usr/lib/libwebkit2gtk-4.1.so.0"
KIRIGAMI = "/usr/lib/qt6/qml/org/kde/kirigami/qmldir"
FIXES = ("libbox64fix.so", "libredirect.so", "libgtk3fix.so", "libchromiumfix.so", "libx11fix.so",
         "libexecfix.so", "libwebkitfix.so", "bwrap", "zenity")
# name: (what it is for, Arch package or None when not in the repositories,
# whether nothing works without it)
NEEDS = {
    "box64": ("run x86-64 programs", None, True),
    "pacman": ("read the Arch x86-64 repositories", "pacman", True),
    "fakeroot": ("update the x86-64 package lists without root", "fakeroot", True),
    "gpg": ("prepare the Arch signing keys", "gnupg", True),
    "gpgv": ("verify package signatures", "gnupg", True),
    "bsdtar": ("extract packages and archives", "libarchive", True),
    KEYRING: ("verify package signatures", "archlinux-keyring", True),
    "unsquashfs": ("import AppImage files", "squashfs-tools", False),
    "kdialog": ("choose files and folders in some programs", "kdialog", False),
    WEBKIT: ("show web pages quickly in some programs (Lutris)", "webkit2gtk-4.1", False),
    "proton": ("install and run Windows games from GOG", None, False),
    "PySide6": ("show the window of ARMistizio", "pyside6", False),
    KIRIGAMI: ("show the window of ARMistizio", "kirigami", False),
}


def present(name):
    if name.startswith("/"):
        return os.path.isfile(name)
    if name == "PySide6":
        return importlib.util.find_spec(name) is not None
    if name == "proton":
        from .windows import find_proton  # it needs this module
        return find_proton() is not None
    return shutil.which(name) is not None


def missing():
    return [name for name in NEEDS if not present(name)]


def install_command(names):
    """The command to give to the user, "" when no package has what is missing."""
    packages = sorted({NEEDS[n][1] for n in names if n in NEEDS and NEEDS[n][1]})
    return "sudo pacman -S --needed " + " ".join(packages) if packages else ""


def advice(name):
    """Message for something missing just when it is needed."""
    if name not in NEEDS:
        return _("{program} is missing", program=name)
    purpose, package, _required = NEEDS[name]
    if not package:
        return _("{program} is missing, needed to {purpose}.", program=name, purpose=_(purpose)) + "\n" + (proton_advice() if name == "proton" else box64_advice())
    return _("The package {package} is missing, needed to {purpose}. Install it from a terminal, then try again:\n{command}",
             package=package, purpose=_(purpose), command=install_command([name]))


def box64_advice():
    return _("box64 is not in the Arch Linux ARM repositories: ArchDroid builds it from its app, "
             "or see https://github.com/ptitSeb/box64")


def proton_advice():
    return _("Proton comes from Steam: open Steam, sign in, look for \"Proton\" among the tools of the library "
             "and install the newest version for ARM64. Steam does not have to stay open.")


def summary(names):
    """What is missing, by feature, and the command that installs it."""
    if not names:
        return _("Nothing is missing.")
    lines = []
    for title, required in ((_("Missing, ARMistizio cannot work without:"), True), (_("Missing, only for some features:"), False)):
        found = [n for n in names if NEEDS[n][2] == required]
        if found:
            lines.append(title)
            lines += dict.fromkeys(f"- {NEEDS[n][1] or n}: {_('needed to {purpose}', purpose=_(NEEDS[n][0]))}" for n in found)
    if command := install_command(names):
        lines += ["", _("Install from a terminal with:"), command]
    if "box64" in names:
        lines += ["", box64_advice()]
    if "proton" in names:
        lines += ["", proton_advice()]
    return "\n".join(lines)


def doctor(app_dir):
    """Print the state of every requirement; 1 when something essential is missing."""
    absent = missing()
    machine = platform.machine()
    broken = [f for f in FIXES if not os.path.isfile(os.path.join(app_dir, "fixes", f))]
    failed = machine not in ("aarch64", "arm64")
    if failed:
        print(_("This is not an ARM64 system: {machine}", machine=machine))
    for name, (purpose, _package, _required) in NEEDS.items():
        print(f"  {_('MISSING') if name in absent else 'ok'}  {os.path.basename(os.path.dirname(name)) if name == KIRIGAMI else name}: {_(purpose)}")
    if broken:
        print(_("Files of ARMistizio are missing, install it again:") + " " + ", ".join(broken))
    print()
    print(summary(absent))
    return 1 if failed or broken or any(NEEDS[n][2] for n in absent) else 0
