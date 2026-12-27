# SPDX-License-Identifier: GPL-3.0-or-later
"""Command line."""

import argparse
import contextlib
import os
import platform
import re
import shutil
import subprocess
import sys

from . import __version__, programs
from .doctor import doctor
from .environment import Environment, Error


def human(size):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def tree_size(path):
    total = 0
    for folder, _, names in os.walk(path):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(folder, name)).st_size
    return total


def confirm(question, yes):
    if yes:
        return
    if not sys.stdin.isatty():
        raise Error("no terminal to ask for confirmation; add --yes")
    if input(f"{question} [y/N] ").strip().lower() not in ("y", "yes", "s", "si", "sì"):
        raise Error("nothing was changed")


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
        mark = " [installed]" if name in env.programs else ""
        print(f"{name} {version}{mark}\n    {text}")
    if not found:
        print("Nothing found.")
    return 0 if found else 1


def resolve(env, app_dir, names):
    """The packages of these programs, with the extra ones of their recipes."""
    targets = set(names)
    for name in names:
        targets.update(programs.load_recipe(app_dir, name)["packages"])
    return env.resolve(sorted(targets), set(programs.load_recipe(app_dir)["skip_packages"]))


def change(env, app_dir, names, yes, question):
    """Bring the environment to what the programs in names need, all from the
    same package lists: libraries are shared and never of mixed ages."""
    wanted = resolve(env, app_dir, names)
    installed = env.state["packages"]
    changed = [p for p in wanted.values() if installed.get(p.name, {}).get("version") != p.version]
    size = sum(p.size for p in changed)
    if changed:
        print(f"{len(changed)} packages to download, {human(size)}, from the official Arch Linux repositories.")
        free = shutil.disk_usage(env.base).free
        if free < size * 6:
            raise Error(f"not enough space: about {human(size * 6)} needed, {human(free)} free")
        confirm(question, yes)
    return wanted


def install(env, app_dir, args):
    name = args.name
    if not re.fullmatch(r"[a-z0-9@_+][a-z0-9@._+-]*", name):
        raise Error(f'"{name}" is not a package name')
    with env.lock():
        if name in env.programs:
            print(f'{name} is already installed; "armistizio update" updates it.')
            return 0
        env.refresh()
        if subprocess.run(["pacman", "-Si", "--", name], capture_output=True, check=False).returncode == 0:
            print(f"Note: {name} also exists for ARM, faster and more stable: sudo pacman -S {name}")
        print("x86 programs run with your permissions, without isolation.")
        before = set(env.programs)
        wanted = change(env, app_dir, before | {name}, args.yes, f"Install {name}?")
        env.apply(wanted)
        try:
            entry = programs.find_program(env, name, programs.load_recipe(app_dir, name)["executable"])
            programs.binary_of(env, entry["executable"])
        except Error:
            # Not a program we can start: leave the environment as it was.
            env.apply(resolve(env, app_dir, before))
            raise
        entry["libraries"], missing = programs.libraries_of(env, entry["executable"])
        env.programs[name] = entry
        env.save()
        programs.write_menu(env, name, command_path())
    if missing:
        print("Libraries that may be missing: " + ", ".join(missing))
    print(f"{name} is installed. Start it with: armistizio run {name}"
          + (", or from the menu." if entry["desktop"] else ""))
    recipe = programs.recipe_of(env, app_dir, name)
    print("Recipes: " + ", ".join(["default", *recipe["tags"]]) + f' (see "armistizio recipe {name}")')
    print_tested(recipe)
    return 0


def print_tested(recipe):
    tested = recipe["tested"]
    if tested:
        print(f"Tested: {tested['version']} on {tested['device']}: {tested['result']}.")
    else:
        print("Nobody has recorded a test of this program: it may not work.")


def recipe(env, app_dir, args):
    if args.name not in env.programs:
        raise Error(f"{args.name} is not installed")
    found = programs.recipe_of(env, app_dir, args.name)
    print("Tags: " + (", ".join(found["tags"]) or "none"))
    for fix in found["fix"]:
        print(f"- {fix['symptom']}\n    cause: {fix['cause']}\n    solution: {fix['solution']}")
    print_tested(found)
    return 0


def update(env, app_dir, args):
    with env.lock():
        env.refresh(force=True)
        wanted = change(env, app_dir, set(env.programs), args.yes, "Update?")
        env.apply(wanted)
        for name in env.programs:
            entry = programs.find_program(env, name, programs.load_recipe(app_dir, name)["executable"])
            entry["libraries"] = programs.libraries_of(env, entry["executable"])[0]
            env.programs[name] = entry
            programs.write_menu(env, name, command_path())
        env.save()
    print("Everything is up to date.")
    return 0


def remove(env, app_dir, args):
    name = args.name
    with env.lock():
        if name not in env.programs:
            raise Error(f"{name} is not installed")
        others = set(env.programs) - {name}
        keep = resolve(env, app_dir, others)
        packages = env.state["packages"]
        # Only remove: what stays is not updated here.
        wanted = {n: p for n, p in keep.items() if n in packages}
        for n, package in wanted.items():
            package.version = packages[n]["version"]
        unused = [n for n in packages if n not in wanted]
        size = 0
        for n in unused:
            for file in packages[n]["files"]:
                with contextlib.suppress(OSError):
                    size += os.lstat(os.path.join(env.root, file)).st_size
        own = programs.folder(env, name)
        print(f"Will be removed:\n  {name} and {len(unused) - 1} packages used only by it: {human(size)}")
        if os.path.isdir(own):
            text = "kept (--keep-data)" if args.keep_data else human(tree_size(own))
            print(f"  its settings, data and log in {own}: {text}")
            for part in sorted(os.listdir(own)):
                print(f"    {part}")
        confirm(f"Remove {name}?", args.yes)
        with contextlib.suppress(FileNotFoundError):
            os.remove(programs.menu_file(name))
        del env.programs[name]
        env.apply(wanted)
        if os.path.isdir(own) and not args.keep_data:
            shutil.rmtree(own)
    print(f"{name} is removed.")
    return 0


def show(env, _args):
    for name in sorted(env.programs):
        print(f"{name} {env.state['packages'][name]['version']}")
    if not env.programs:
        print('No program is installed; try "armistizio search WORD".')
    return 0


def main(app_dir, argv=None):
    parser = argparse.ArgumentParser(
        prog="armistizio",
        description="Run x86-64 Linux programs on ARM64 through a runner (box64).")
    parser.add_argument("-v", "--version", action="version", version=f"ARMistizio {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    def command(name, text, yes=False):
        sub = commands.add_parser(name, help=text, description=text)
        if yes:
            sub.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
        return sub

    command("search", "search the official Arch Linux x86-64 repositories").add_argument("words", nargs="+", metavar="WORD")
    command("install", "install an x86-64 program", yes=True).add_argument("name")
    sub = command("run", "start an installed program")
    sub.add_argument("name")
    sub.add_argument("args", nargs=argparse.REMAINDER, help="files or options for the program")
    command("list", "list the installed programs")
    command("update", "update every program and library", yes=True)
    sub = command("remove", "remove a program, its data and the libraries only it uses", yes=True)
    sub.add_argument("name")
    sub.add_argument("--keep-data", action="store_true", help="keep the settings and data of the program")
    command("recipe", "show the corrections applied to an installed program").add_argument("name")
    command("doctor", "check what ARMistizio needs on this system (read-only)")
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "doctor":
        return doctor(app_dir, platform.machine(), shutil.which, os.path.isfile)
    try:
        env = Environment(os.path.join(programs.xdg("XDG_DATA_HOME", "~/.local/share"), "armistizio"))
        if args.command == "run":
            return programs.run(env, app_dir, args.name, args.args)
        if args.command == "search":
            return search(env, args)
        if args.command == "list":
            return show(env, args)
        return {"install": install, "update": update, "remove": remove, "recipe": recipe}[args.command](env, app_dir, args)
    except Error as e:
        print(f"armistizio: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\narmistizio: interrupted", file=sys.stderr)
        return 130
