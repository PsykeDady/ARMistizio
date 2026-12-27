# SPDX-License-Identifier: GPL-3.0-or-later
"""Questions to the user: on the terminal, or to the graphical interface.

The interface runs this same command with ARMISTIZIO_FRONTEND=1. Then a line
starting with MARK is a request, its parts separated by tabs; the answer is a
line on standard input.
"""

import os
import sys

from .environment import Error
from .i18n import _

MARK = "\x1f"


def frontend():
    return os.environ.get("ARMISTIZIO_FRONTEND") == "1"


def request(*parts):
    print(MARK + "\t".join(p.replace("\t", " ").replace("\n", " ") for p in parts), flush=True)


def confirm(question, yes=False):
    if yes:
        return
    if frontend():
        request("confirm", question)
        answer = sys.stdin.readline()
    elif sys.stdin.isatty():
        answer = input(f"{question} [y/N] ")
    else:
        raise Error(_("no terminal to ask for confirmation; add --yes"))
    if answer.strip().lower() not in ("y", "yes", "s", "si", "sì"):
        raise Error(_("nothing was changed"))


def choose(question, options):
    """One of the options."""
    if frontend():
        request("choose", question, *options)
        answer = sys.stdin.readline().strip()
    else:
        print(question)
        for number, option in enumerate(options, 1):
            print(f"  {number}. {option}")
        if not sys.stdin.isatty():
            raise Error(_("choose one with --executable"))
        answer = input("> ").strip()
    if answer.isdigit() and 1 <= int(answer) <= len(options):
        return options[int(answer) - 1]
    raise Error(_("nothing was changed"))


def progress(text, done, total):
    if frontend():
        request("progress", text, str(done), str(total))
    elif sys.stdout.isatty() or done == total:
        print(f"\r{text}: {done}/{total}", end="\n" if done == total else "", flush=True)
