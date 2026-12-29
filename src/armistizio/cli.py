# SPDX-License-Identifier: GPL-3.0-or-later
"""Command line."""

import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys

from . import __version__, copies, imports, programs, runners, settings, windows
from .doctor import KIRIGAMI, advice, doctor, install_command, missing
from .environment import Environment, Error
from .i18n import _
from .ui import choose, confirm


def human(size):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


TOOLS = 4  # programs opened in an environment that are remembered


def tree_size(path):
    total = 0
    for folder, _, names in os.walk(path):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(folder, name)).st_size
    return total


def command_path():
    return os.path.realpath(sys.argv[0])


def search(env, args):
    with env.lock():
        env.refresh()
    found = env.search(args.words)
    # The best matches last, next to the prompt.
    word = args.words[0].lower()
    found.sort(key=lambda p: (p[0] == word, p[0].startswith(word), word in p[0]))
    for name, version, text in found:
        mark = " " + _("[installed]") if name in env.programs or name in env.extras else ""
        print(f"{name} {version}{mark}\n    {text}")
    if not found:
        print(_("Nothing found."))
    return 0 if found else 1


def resolve(env, app_dir, names, extra=()):
    """The packages of these programs, with the extra ones of their pacts."""
    targets = {*extra, *env.extras}
    skip = set(programs.load_pact(app_dir)["skip_packages"])
    for name in names:
        program = env.programs.get(name, {})
        if program.get("imported"):
            targets.update(program["packages"], {*programs.pact_of(env, app_dir, name)["packages"]} - {*env.excluded})
        else:
            targets.add(name)
            targets.update({*programs.load_pact(app_dir, name)["packages"]} - {*env.excluded})
    return env.resolve(sorted(targets), skip)


def change(env, wanted, yes, question):
    """Say what has to be downloaded and ask."""
    installed = env.state["packages"]
    changed = [p for p in wanted.values() if installed.get(p.name, {}).get("version") != p.version]
    size = sum(p.size for p in changed)
    if changed:
        print(_("{count} packages to download, {size}, from the official Arch Linux repositories.",
                count=len(changed), size=human(size)))
        need_space(env, size * 6)
        confirm(question, yes)
    return bool(changed)


def need_space(env, size):
    free = shutil.disk_usage(env.base).free
    if free < size:
        raise Error(_("not enough space: about {size} needed, {free} free", size=human(size), free=human(free)))


def install(env, app_dir, args):
    name = args.name
    if not re.fullmatch(r"[a-z0-9@_+][a-z0-9@._+-]*", name):
        raise Error(_('"{name}" is not a package name', name=name))
    with env.lock():
        if name in env.programs or name in env.extras:
            print(_('{name} is already installed; "armistizio update" updates it.', name=name))
            return 0
        env.refresh()
        say_native(name)
        env.keep_list("excluded", {*env.excluded} - {name})
        before = set(env.programs)
        # All programs from the same package lists: libraries are shared and
        # never of mixed ages.
        wanted = resolve(env, app_dir, before | {name})
        change(env, wanted, args.yes, _("Install {name}?", name=name))
        env.apply(wanted)
        try:
            entry = programs.find_program(env, name, programs.load_pact(app_dir, name)["executable"])
            programs.binary_of(env, env.root, entry["executable"])
        except Error as e:
            # Not a program we can start: leave the environment as it was,
            # unless it is wanted for the programs that are there.
            old = resolve(env, app_dir, before)
            if isinstance(e, programs.NoProgram):
                if name in old:
                    print(_("{name} is in the x86 environment: the installed programs use it.", name=name))
                    return 0
                print(str(e))
                with contextlib.suppress(Error):  # declined
                    confirm(_("Keep {name} as an addition for the installed programs?", name=name), args.yes)
                    env.keep_list("extras", {*env.extras, name})
                    env.save()
                    print(_("{name} is added. Programs that can use it find it at their next start.", name=name))
                    return 0
            env.apply(old)
            raise
        entry["libraries"], missing, _folders = programs.libraries_of(env, env.root, entry["executable"])
        env.programs[name] = entry
        env.save()
        programs.write_menu(env, name, command_path())
    say_installed(env, app_dir, name, missing)
    return 0


def say_native(name):
    if subprocess.run(["pacman", "-Si", "--", name], capture_output=True, check=False).returncode == 0:
        print(_("Note: {name} also exists for ARM, faster and more stable: sudo pacman -S {name}", name=name))
    print(_("x86 programs run with your permissions, without isolation."))


def say_installed(env, app_dir, name, missing):
    if missing:
        print(_("Libraries that may be missing:") + " " + ", ".join(missing))
    print(_("{name} is installed. Start it from the menu, or with: armistizio run {name}", name=name)
          if os.path.exists(programs.menu_file(name)) else
          _("{name} is installed. Start it with: armistizio run {name}", name=name))
    pact = programs.pact_of(env, app_dir, name)
    print(_("Pacts:") + " " + ", ".join([pact["base"], *pact["tags"]]) + f' (armistizio pact {name})')
    print_tested(pact)


def import_(env, app_dir, args):
    """Import a program from a file or a folder; again: replace it, keeping its data."""
    path = os.path.abspath(args.file)
    kind = imports.inspect(path)
    if kind == "windows":
        return import_windows(env, app_dir, args, path)
    origin = origin_of(path)  # before reading it: a change during the import is noticed
    with env.lock(), imports.staging(env.data) as (files, work):
        need_space(env, tree_size(path) if kind == "folder" else os.path.getsize(path) * 6)
        print(_("Reading {file} ...", file=os.path.basename(path)), flush=True)
        found = imports.unpack(kind, path, files, work)
        name = imports.identifier(args.name) if args.name else found["name"]
        if name in env.programs and not env.programs[name].get("imported"):
            name += "-file"  # installed from the repositories too: keep both
        if name in programs.processes(env):
            raise Error(_("{name} is running: close it first", name=name))
        listed = imports.list_files(files)
        own = programs.load_pact(app_dir, name)
        wanted = args.executable or own["executable"]
        try:
            executable, desktop = imports.find_main(files, listed, name, wanted, programs.read_desktop)
        except imports.Choice as e:
            wanted = choose(_("Which of these is the program to start?"), e.candidates)
            executable, desktop = imports.find_main(files, listed, name, wanted, programs.read_desktop)
        print(_("Program: {name} {version} ({file})", name=name, version=found["version"], file=executable))
        if name in env.programs:
            print(_("It replaces version {version}; its settings and data are kept.", version=env.programs[name]["version"]))
        say_native(name)
        env.refresh()
        entry = {"imported": True, "version": found["version"], "source": os.path.basename(path), "executable": executable,
                 "desktop": desktop, "files": listed}
        if kind != "folder":
            entry["origin"] = origin
        entry["packages"] = programs.packages_for(env, files, executable, listed, own["skip_packages"])
        before = set(env.programs)
        # The tags depend on all the libraries, known once they are here: first
        # those of the program alone, enough for the packages of the pact.
        direct = programs.libraries_of(env, files, executable, listed)[0]
        extra = programs.load_pact(app_dir, name, direct, listed, os.path.join(files, executable))["packages"]
        packages = resolve(env, app_dir, before - {name}, {*entry["packages"], *extra})
        if not change(env, packages, args.yes, _("Import {name}?", name=name)):
            confirm(_("Import {name}?", name=name), args.yes)
        env.apply(packages)
        entry["libraries"], missing, entry["folders"] = programs.libraries_of(env, files, executable, listed)
        target = os.path.join(programs.folder(env, name), "files")
        old = os.path.join(work, "old")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(target):
            os.replace(target, old)
        os.replace(files, target)
        env.programs[name] = entry
        env.save()
        programs.write_menu(env, name, command_path())
    say_installed(env, app_dir, name, missing)
    return 0


def import_windows(env, app_dir, args, path):
    """Install a Windows program or game from its installer."""
    found = windows.inspect(path)
    title, game = found["title"], found["game"]
    name = re.sub("-{2,}", "-", imports.identifier(args.name or title))
    origin = origin_of(path)
    if not runners.protons():
        print(_("To run Windows programs GE-Proton is needed."))
        runner_install(env, args.yes)
    with env.lock(), imports.staging(env.data) as (_files, work):
        if name in env.programs or os.path.lexists(programs.folder(env, name)):
            # Its saves or data are among its files: never replace them.
            raise Error(_("{name} is already installed. To install it again remove it first, after copying the saves or data you want to keep from {folder}",
                          name=title, folder=programs.base_of(env, name) if name in env.programs else programs.folder(env, name)))
        need_space(env, os.path.getsize(path) * 2 + (1 << 30))
        print(_("Program: {name} {version} ({file})", name=title, version=found["version"], file=os.path.basename(path)))
        print(_("A Windows game is about to be installed. It runs with your permissions, without isolation.") if game else
              _("A Windows program is about to be installed. It runs with your permissions, without isolation."))
        print(_("There is a pact for it.") if os.path.isfile(os.path.join(app_dir, "pacts/programs", name + ".toml"))
              else _("There is no pact for it: it may not work."))
        if not game and any(programs.is_game(env, n) for n in env.programs):
            print(_("If it is meant for an installed game (patch, editor), answer no and use \"Open a program in this environment\" in the menu of the game."))
        confirm(_("Install {name}?", name=title), args.yes)
        print(_("Preparing Windows for {name} ...", name=title), flush=True)
        compat = os.path.join(work, "proton")
        pact = programs.load_pact(app_dir, name, runner=programs.PROTON)
        chosen = next(iter(runners.protons()))
        if game:
            entry = windows.install(path, chosen, compat, pact, title)
        else:
            print(_("The installer opens its own window: follow it to the end. If the program opens, close it: only then the installation is complete."), flush=True)
            entry = windows.install_program(path, chosen, compat, pact, found, args.executable, args.yes)
        entry.update(proton=chosen, imported=True, runner=programs.PROTON, title=title, version=found["version"], origin=origin,
                     source=os.path.basename(path), desktop=None, files=[], packages=[], libraries=[], folders=[])
        os.makedirs(programs.folder(env, name))
        os.replace(compat, os.path.join(programs.folder(env, name), "proton"))
        env.programs[name] = entry
        env.save()
        programs.write_menu(env, name, command_path())
    say_installed(env, app_dir, name, [])
    return 0


def inside(env, app_dir, args):
    """Open a Windows program (patch, editor, tool) in the environment of an installed one."""
    name = args.name
    if name not in env.programs:
        raise Error(_("{name} is not installed", name=name))
    title = programs.title_of(env, name)
    if not programs.is_windows(env, name):
        raise Error(_("{name} is not a Windows program", name=title))
    if not (args.undo or args.drop or args.file):
        raise Error(_("say which program to open"))
    with env.lock(), imports.staging(env.data) as (_files, work):
        if name in programs.processes(env):
            raise Error(_("{name} is running: close it first", name=title))
        program = env.programs[name]
        if args.undo or args.drop:
            if not program.get("patches"):
                raise Error(_("there is no copy of {name}", name=title))
            if args.drop:
                print(_("The copy of {name} takes {size}. {name} stays as it is now.", name=title, size=human(tree_size(copies.folder(env, name)))))
                confirm(_("Delete the copy?"), args.yes)
                copies.drop(env, name)
                print(_("Copy deleted."))
                return 0
            pact = programs.pact_of(env, app_dir, name)
            print(_("{name} goes back to how it was before: {patches}", name=title, patches=", ".join(program["patches"])))
            print(_("The saves are kept.") if pact["saves"] else
                  _("ARMistizio does not know where {name} keeps saves and documents: those made after the copy may be lost. Copy them first from {folder}",
                    name=title, folder=programs.base_of(env, name)))
            confirm(_("Go back to the copy of {name}?", name=title), args.yes)
            copies.undo(env, name, pact, work)
            print(_("{name} is as it was in the copy.", name=title))
            return 0
        path = os.path.abspath(args.file)
        file = os.path.basename(path)
        if imports.inspect(path) != "windows":
            raise Error(_("{file} is not a Windows program", file=file))
        origin, tools = origin_of(path), program.get("tools", [])
        copy = settings.copy_first() and not program.get("patches")
        if copy:
            size = tree_size(programs.base_of(env, name))
            need_space(env, size + (256 << 20))
        if copy or origin not in tools:
            print(_("{file} will run in the environment of {name}, and can change it. It is a program of others: it runs with your permissions, without isolation.",
                    file=file, name=title))
            print(_("{name} is copied first ({size}): you can go back.", name=title, size=human(size)) if copy else
                  _("There is already a copy of {name}: you can go back to it.", name=title) if program.get("patches") else
                  _("No copy is made: what it changes cannot be undone. Copies can be turned on in the Settings."))
            confirm(_("Open {file}?", file=file), args.yes)
        if copy:
            print(_("Copying {name} ...", name=title), flush=True)
            copies.make(env, name, work)
        if copy or program.get("patches"):
            program["patches"] = [*(p for p in program.get("patches", []) if p != file), file]
        program["tools"] = [origin, *(t for t in tools if t[0] != origin[0])][:TOOLS]
        env.save()
    return 0 if args.prepare else programs.run_inside(env, app_dir, name, path)


def runner_install(env, yes):
    ge = runners.GE
    with env.lock():
        if ge["folder"] in runners.own():
            print(_("{name} is already installed.", name=ge["name"]))
            return
        need_space(env, ge["size"] + ge["unpacked"])
        print(_("{name}: {size} to download from the page of its author on GitHub, {unpacked} on disk.",
                name=ge["name"], size=human(ge["size"]), unpacked=human(ge["unpacked"])))
        confirm(_("Install {name}?", name=ge["name"]), yes)
        runners.install()
    print(_("{name} is installed.", name=ge["name"]))


def runner(env, _app_dir, args):
    """List, install or remove what runs Windows games."""
    if args.action == "install":
        runner_install(env, args.yes)
    elif args.action == "remove":
        with env.lock():
            found = runners.own()
            name = args.name or next(iter(found), "")
            if name not in found:
                raise Error(_("{name} is not installed", name=name or "GE-Proton"))
            if used := runners.users(env, name):
                raise Error(_("{name} is needed by these games, remove them first: {games}", name=name,
                              games=", ".join(programs.title_of(env, n) for n in used)))
            print(_("Will be removed:") + f"\n  {found[name]}: {human(tree_size(found[name]))}")
            confirm(_("Remove {name}?", name=name), args.yes)
            shutil.rmtree(found[name])
        print(_("{name} is removed.", name=name))
    else:
        for name, path in runners.protons().items():
            print(f"{name}: {path}")
        if not runners.protons():
            print(advice("proton"))
    return 0


def origin_of(path):
    """What tells whether a file is the one imported before."""
    info = os.stat(path)
    return [os.path.realpath(path), info.st_size, info.st_mtime_ns]


def open_(env, app_dir, args):
    """Start the program in a file, importing it when it is new or changed.
    Used for the AppImages started by x86 programs (fixes/execfix.c): nobody is
    there to answer, and who starts it already has the user's permissions."""
    try:
        path = os.path.realpath(args.file)
        imports.inspect(path)
        origin = origin_of(path)

        def known(parts):
            return next((n for n, p in env.programs.items() if p.get("origin", [])[:parts] == origin[:parts]), None)

        name = known(3)
        if name is None:
            programs.tell(_("Preparing {file}: only the first time, it can take some minutes.", file=os.path.basename(path)))
            import_(env, app_dir, argparse.Namespace(file=path, name=known(1), executable=None, yes=True))
            name = known(3)
    except Error as e:
        programs.tell(str(e))
        return 1
    return programs.run(env, app_dir, name, args.args)


def print_tested(pact):
    tested = pact["tested"]
    if tested:
        print(_("Tested: {version} on {device}: {result}.", **tested))
    else:
        print(_("Nobody has recorded a test of this program: it may not work."))


def pact(env, app_dir, args):
    if args.name not in env.programs:
        raise Error(_("{name} is not installed", name=args.name))
    found = programs.pact_of(env, app_dir, args.name)
    print(_("Tags:") + " " + (", ".join(found["tags"]) or "-"))
    for fix in found["fix"]:
        print("- " + fix["symptom"] + "\n    " + _("cause:") + " " + fix["cause"] + "\n    " + _("solution:") + " " + fix["solution"])
    print_tested(found)
    return 0


def update(env, app_dir, args):
    with env.lock():
        env.refresh(force=True)
        wanted = resolve(env, app_dir, set(env.programs))
        change(env, wanted, args.yes, _("Update?"))
        env.apply(wanted)
        for name, entry in env.programs.items():
            if programs.is_windows(env, name):
                pass
            elif entry.get("imported"):
                entry["libraries"], _missing, entry["folders"] = programs.libraries_of(
                    env, programs.base_of(env, name), entry["executable"], entry["files"])
            else:
                entry = programs.find_program(env, name, programs.load_pact(app_dir, name)["executable"])
                entry["libraries"] = programs.libraries_of(env, env.root, entry["executable"])[0]
                env.programs[name] = entry
            programs.write_menu(env, name, command_path())
        env.save()
    print(_("Everything is up to date."))
    return 0


def remove_extra(env, app_dir, name, yes):
    """Remove a package without programs, and what only it uses."""
    packages, users = env.state["packages"], programs.additions(env, app_dir).get(name, [])
    for user in users:
        if user in programs.processes(env):
            raise Error(_("{name} is running: close it first", name=programs.title_of(env, user)))
    env.keep_list("extras", {*env.extras} - {name})
    if users:
        env.keep_list("excluded", {*env.excluded, name})
        print(_("{programs} uses it: without it something may stop working. To have it again, install it from the search.",
                programs=", ".join(programs.title_of(env, u) for u in users)))
    wanted = {n: p for n, p in resolve(env, app_dir, set(env.programs)).items() if n in packages}
    for n, package in wanted.items():
        package.version = packages[n]["version"]  # what stays is not updated here
    print(_("Will be removed:") + " " + (", ".join(n for n in packages if n not in wanted) or _("nothing: the installed programs use it")))
    confirm(_("Remove {name}?", name=name), yes)
    env.apply(wanted)
    print(_("{name} is removed.", name=name))
    return 0


def remove(env, app_dir, args):
    name = args.name
    with env.lock():
        if name in env.extras or name not in env.programs and name in programs.additions(env, app_dir):
            return remove_extra(env, app_dir, name, args.yes)
        if name not in env.programs:
            raise Error(_("{name} is not installed", name=name))
        if name in programs.processes(env):
            raise Error(_("{name} is running: close it first", name=name))
        imported = env.programs[name].get("imported")
        game = programs.is_windows(env, name)
        if game and args.keep_data:
            raise Error(_("the saves and data of {name} are among its files: copy those you want to keep from {folder}, then remove it without --keep-data",
                          name=name, folder=programs.base_of(env, name)))
        others = set(env.programs) - {name}
        packages = env.state["packages"]
        # Games use no package, and the package lists may not even be there.
        keep = dict.fromkeys(packages) if game else resolve(env, app_dir, others)
        # Only remove: what stays is not updated here.
        wanted = {n: p for n, p in keep.items() if n in packages}
        for n, package in () if game else wanted.items():
            package.version = packages[n]["version"]
        unused = [n for n in packages if n not in wanted]
        size = 0
        for n in unused:
            for file in packages[n]["files"]:
                with contextlib.suppress(OSError):
                    size += os.lstat(os.path.join(env.root, file)).st_size
        own = programs.folder(env, name)
        print(_("Will be removed:"))
        if imported or name in unused:
            print("  " + name + (f": {human(tree_size(os.path.join(own, 'files')))}" if imported and not game else ""))
        if libraries := [n for n in unused if n != name]:
            print("  " + _("{count} packages used only by it", count=len(libraries)))
        if unused:
            print("  " + _("in all {size} from {folder}", size=human(size), folder=env.root))
        if game:
            print("  " + (_("the game WITH ITS SAVES, in {folder}", folder=programs.base_of(env, name)) if programs.is_game(env, name) else
                          _("the program WITH THE FILES SAVED IN ITS DISK C:, in {folder}", folder=programs.base_of(env, name))))
        parts = [p for p in sorted(os.listdir(own)) if p != "files"] if os.path.isdir(own) else []
        if parts:
            data = sum(tree_size(os.path.join(own, p)) if os.path.isdir(os.path.join(own, p))
                       else os.path.getsize(os.path.join(own, p)) for p in parts)
            print("  " + _("its settings, data and log in {folder}:", folder=own) + " "
                  + (_("kept") + " (--keep-data)" if args.keep_data else human(data)))
            for part in parts:
                print(f"    {part}")
        confirm(_("Remove {name}?", name=name), args.yes)
        with contextlib.suppress(FileNotFoundError):
            os.remove(programs.menu_file(name))
        del env.programs[name]
        # A program installed again comes with everything.
        wished = {p for n in env.programs for p in programs.load_pact(app_dir, n)["additions"]}
        env.keep_list("excluded", {*env.excluded} & wished)
        if game:
            env.save()
        else:
            env.apply(wanted)
        if args.keep_data:
            shutil.rmtree(os.path.join(own, "files"), ignore_errors=True)
        elif os.path.isdir(own):
            shutil.rmtree(own)
    print(_("{name} is removed.", name=name))
    return 0


def show(env, _args):
    for name in sorted(env.programs):
        print(f"{name} {programs.version_of(env, name)}" + (" " + _("[imported]") if env.programs[name].get("imported") else ""))
    for name in env.extras:
        print(f"{name} {env.state['packages'][name]['version']} " + _("[addition]"))
    if not env.programs:
        print(_('No program is installed; try "armistizio search WORD".'))
    return 0


def stop(env, _app_dir, args):
    if programs.stop(env, args.name, args.force):
        print(_("{name} was closed.", name=args.name))
        return 0
    raise Error(_("{name} does not close; end it with: armistizio stop --force {name} (unsaved work is lost)", name=args.name))


def main(app_dir, argv=None):
    parser = argparse.ArgumentParser(
        prog="armistizio",
        description="Run x86-64 Linux programs on ARM64 through a runner (box64).")
    parser.add_argument("-v", "--version", action="version", version=f"ARMistizio {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    def command(name, text, yes=False):
        sub = commands.add_parser(name, help=text, description=text)
        if yes:
            sub.add_argument("-y", "--yes", action="store_true", help=_("do not ask for confirmation"))
        return sub

    command("gui", _("open the window of ARMistizio")).add_argument("file", nargs="?", metavar="FILE", help=_("a file to import"))
    command("search", _("search the official Arch Linux x86-64 repositories")).add_argument("words", nargs="+", metavar="WORD")
    command("install", _("install an x86-64 program from those repositories"), yes=True).add_argument("name")
    sub = command("import", _("import a program from a folder, an archive, a .deb, an AppImage or a Windows installer"), yes=True)
    sub.add_argument("file", metavar="FILE")
    sub.add_argument("--name", help=_("name to give to the program"))
    sub.add_argument("--executable", metavar="PATH", help=_("the file to start, when it is not found alone"))
    sub = command("inside", _("open a Windows program (patch, editor, tool) in the environment of an installed one"), yes=True)
    sub.add_argument("name")
    sub.add_argument("file", nargs="?", metavar="FILE")
    sub.add_argument("--undo", action="store_true", help=_("go back to the copy made before"))
    sub.add_argument("--drop", action="store_true", help=_("delete that copy"))
    sub.add_argument("--prepare", action="store_true", help=argparse.SUPPRESS)  # for the window, which then calls again
    sub = command("run", _("start an installed program"))
    sub.add_argument("name")
    sub.add_argument("args", nargs=argparse.REMAINDER, help=_("files or options for the program"))
    sub = command("open", _("start the program in a file, importing it if needed"))
    sub.add_argument("file", metavar="FILE")
    sub.add_argument("args", nargs=argparse.REMAINDER, help=_("files or options for the program"))
    sub = command("stop", _("close a running program"))
    sub.add_argument("name")
    sub.add_argument("--force", action="store_true", help=_("end it at once: unsaved work is lost"))
    command("list", _("list the installed programs"))
    command("update", _("update every program and library of the repositories"), yes=True)
    sub = command("remove", _("remove a program, its data and the libraries only it uses"), yes=True)
    sub.add_argument("name")
    sub.add_argument("--keep-data", action="store_true", help=_("keep the settings and data of the program"))
    sub = command("runner", _("list, install or remove what runs Windows games (GE-Proton)"), yes=True)
    sub.add_argument("action", nargs="?", choices=("list", "install", "remove"), default="list")
    sub.add_argument("name", nargs="?")
    command("pact", _("show the corrections applied to an installed program")).add_argument("name")
    command("doctor", _("check what ARMistizio needs on this system (read-only)"))
    args = parser.parse_args(argv)
    programs.restore_session()

    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "doctor":
        return doctor(app_dir)
    try:
        env = Environment(os.path.join(programs.xdg("XDG_DATA_HOME", "~/.local/share"), "armistizio"))
        if args.command == "gui":
            absent = [n for n in missing() if n in ("PySide6", KIRIGAMI)]
            if absent:
                text = advice(absent[0]).rsplit("\n", 1)[0] + "\n" + install_command(absent)
                programs.tell(text)  # started from the menu, nobody sees the terminal
                return 1
            from .gui import main as window
            return window(env, app_dir, command_path(), args.file)
        if args.command == "run":
            return programs.run(env, app_dir, args.name, args.args)
        if args.command == "search":
            return search(env, args)
        if args.command == "list":
            return show(env, args)
        return {"install": install, "import": import_, "open": open_, "update": update, "remove": remove, "inside": inside, "pact": pact, "runner": runner, "stop": stop}[args.command](env, app_dir, args)
    except Error as e:
        print(f"armistizio: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\narmistizio: " + _("interrupted"), file=sys.stderr)
        return 130
