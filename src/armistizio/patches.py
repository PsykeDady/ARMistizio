# SPDX-License-Identifier: GPL-3.0-or-later
"""Patches (translations, corrections) for the Windows games already installed.

A patch is a Windows program that changes the files of the game: it is run in
the environment of that game alone. The game as it was before the first one is
kept beside it, to undo them all.
"""

import contextlib
import os
import shutil
import signal
import subprocess

from . import programs, windows
from .environment import Error
from .i18n import _

REGISTRY = ("system.reg", "user.reg", "userdef.reg")  # a patch may change these too


def compat_of(env, name):
    return os.path.join(programs.folder(env, name), "proton")


def copy_of(env, name):
    """The game without patches."""
    return os.path.join(programs.folder(env, name), "unpatched")


def snapshot(folder):
    """{file: what changes when it is written}"""
    found = {}
    for base, _folders, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            with contextlib.suppress(OSError):
                info = os.lstat(path)
                found[os.path.relpath(path, folder)] = info.st_size, info.st_mtime_ns, info.st_ino
    return found


def save(compat, target):
    """Copy the game and its registry into target."""
    os.makedirs(target)
    shutil.copytree(os.path.join(compat, "pfx/drive_c", windows.GAME), os.path.join(target, windows.GAME), symlinks=True)
    for file in REGISTRY:
        with contextlib.suppress(FileNotFoundError):
            shutil.copy2(os.path.join(compat, "pfx", file), target)


def restore(compat, copy, old):
    """Put a copy back; the present game goes to old, on the same disk."""
    game = os.path.join(compat, "pfx/drive_c", windows.GAME)
    if os.path.lexists(game):
        os.replace(game, old)
    os.replace(os.path.join(copy, windows.GAME), game)
    for file in REGISTRY:
        with contextlib.suppress(FileNotFoundError):
            os.replace(os.path.join(copy, file), os.path.join(compat, "pfx", file))
    shutil.rmtree(copy)


def execute(env, name, path, pact):
    """Run the patch, with its windows, until it ends."""
    chosen, compat = env.programs[name].get("proton", "steam"), compat_of(env, name)
    proton, variables = windows.environment(chosen, compat, pact["env"])
    with open(os.path.join(programs.folder(env, name), "patch.log"), "wb") as output:
        process = subprocess.Popen([os.path.join(proton, "proton"), "waitforexitandrun", path], env=variables,
                                   cwd=programs.base_of(env, name), stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        try:
            process.wait()
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            windows.end(chosen, compat)
            process.wait()


def apply(env, name, path, pact, work):
    """Copy the game, run the patch and check it. Whatever goes wrong, the game stays as it was."""
    program, compat = env.programs[name], compat_of(env, name)
    game, copy, first = programs.base_of(env, name), copy_of(env, name), not program.get("patches")
    if first:
        shutil.rmtree(copy, ignore_errors=True)
    else:
        copy = os.path.join(work, "copy")  # the kept one is without any patch
    print(_("Copying the game, to be able to go back ..."), flush=True)
    partial = os.path.join(work, "partial")
    save(compat, partial)
    os.replace(partial, copy)
    before, done = snapshot(game), False
    try:
        # Written first: after a sudden end the copy can still be put back.
        program["patches"] = [*program.get("patches", []), os.path.basename(path)]
        env.save()
        print(_("The patch opens its own window: follow it to the end."), flush=True)
        execute(env, name, path, pact)
        after = snapshot(game)
        changed = sum(after.get(f) != before.get(f) for f in {*before, *after})
        if not changed:
            raise Error(_("the patch changed nothing in the game: it was cancelled, or it is not for this game or version"))
        if not windows.inside(game, program["executable"]):
            raise Error(_("the patch removed the program that starts the game"))
        done = True
        return changed
    finally:
        if not done:
            restore(compat, copy, os.path.join(work, "failed"))
            program["patches"].pop()
            if first:
                del program["patches"]
            env.save()


def undo(env, name, pact, work):
    """Go back to the game without patches, keeping the saves the pact knows."""
    program, game, old = env.programs[name], programs.base_of(env, name), os.path.join(work, "old")
    restore(compat_of(env, name), copy_of(env, name), old)
    for folder in pact["saves"]:
        now, then = windows.inside(old, folder), windows.inside(game, folder)
        if now:
            if then:
                shutil.rmtree(os.path.join(game, then))
            os.replace(os.path.join(old, now), os.path.join(game, then or now))
    del program["patches"]
    env.save()
