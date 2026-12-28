# SPDX-License-Identifier: GPL-3.0-or-later
"""The copy of a Windows program, made before other programs (patches, editors)
are opened in its environment, when the user wants it in the Settings.

There is one at most, in the folder of the program: as it was before the first
of them. "patches" in the state are the programs opened since then.
"""

import contextlib
import os
import shutil

from . import programs, windows

REGISTRY = ("system.reg", "user.reg", "userdef.reg")  # they may change these too


def folder(env, name):
    return os.path.join(programs.folder(env, name), "unpatched")


def _places(env, name):
    """(files of the program, folder of its registry)"""
    return programs.base_of(env, name).rstrip("/"), os.path.join(programs.folder(env, name), "proton/pfx")


def make(env, name, work):
    files, registry = _places(env, name)
    partial = os.path.join(work, "partial")
    os.makedirs(partial)
    shutil.copytree(files, os.path.join(partial, windows.GAME), symlinks=True)
    for file in REGISTRY:
        with contextlib.suppress(FileNotFoundError):
            shutil.copy2(os.path.join(registry, file), partial)
    shutil.rmtree(folder(env, name), ignore_errors=True)  # left by a sudden end
    os.replace(partial, folder(env, name))


def undo(env, name, pact, work):
    """Go back to the copy, keeping the saves the pact knows."""
    (files, registry), copy, old = _places(env, name), folder(env, name), os.path.join(work, "old")
    if os.path.lexists(files):
        os.replace(files, old)
    os.replace(os.path.join(copy, windows.GAME), files)
    for file in REGISTRY:
        with contextlib.suppress(FileNotFoundError):
            os.replace(os.path.join(copy, file), os.path.join(registry, file))
    for saves in pact["saves"]:
        now, then = windows.inside(old, saves), windows.inside(files, saves)
        if now:
            if then:
                shutil.rmtree(os.path.join(files, then))
            os.replace(os.path.join(old, now), os.path.join(files, then or now))
    drop(env, name)


def drop(env, name):
    env.programs[name].pop("patches", None)
    env.save()
    shutil.rmtree(folder(env, name), ignore_errors=True)
