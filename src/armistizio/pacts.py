# SPDX-License-Identifier: GPL-3.0-or-later
"""The pacts that come with ARMistizio, to show them: read-only."""

import os
import tomllib

from . import programs
from .environment import Error

RUNNERS = {"default": programs.RUNNER, "proton": programs.PROTON}


def catalogue(env, app_dir):
    """Every pact: programs, then tags, then those of the runners.

    {"id", "kind", "name", "about", "runner", "tags", "tested", "installed",
    "used", "toml"}; "used": titles of the installed programs it applies to.
    """
    applied = {}  # pact: titles
    for name in sorted(env.programs):
        try:
            pact = programs.pact_of(env, app_dir, name)
        except (Error, OSError):
            continue
        for part in (pact["file"], *("tags/" + tag for tag in pact["tags"]), pact["base"]):
            applied.setdefault(part, []).append(programs.title_of(env, name))
    found = []
    base = os.path.join(app_dir, "pacts")
    for kind, folder in (("program", "programs"), ("tag", "tags"), ("runner", "")):
        path = os.path.join(base, folder)
        for file in sorted(os.listdir(path) if os.path.isdir(path) else []):
            name, extension = os.path.splitext(file)
            if extension != ".toml":
                continue
            try:
                with open(os.path.join(path, file), encoding="utf-8") as f:
                    text = f.read()
                data = tomllib.loads(text)
            except (OSError, ValueError) as e:
                text, data = str(e), {}
            id_ = os.path.join(folder, name)
            used = applied.get(id_, [])
            found.append({
                "id": id_, "kind": kind, "name": RUNNERS.get(name, name) if kind == "runner" else name,
                "about": data.get("about", ""), "tested": data.get("tested"), "toml": text.strip(), "used": used,
                "installed": kind == "program" and bool(used),
                "runner": RUNNERS.get(name, "") if kind == "runner" else data.get("runner", programs.RUNNER),
                "tags": [name] if kind == "tag" else data.get("tags", [])})
    return found
