"""Shell completion: candidates for ``exoshell <TAB>`` and the shell glue.

``exoshell __complete -- WORD...`` prints candidates for the last word, one per
line, and the scripts from ``exoshell completion bash|zsh`` call it. Commands
and options come from the registry and each command's ``build_parser()``;
profile IDs and overlay names come from local files, with no call to OpenShell, so
completion stays instant.
"""

from __future__ import annotations

import argparse
import importlib
from collections.abc import Sequence

import yaml

from exoshell import paths
from exoshell.commands import COMMANDS, Command

# Commands whose positional arguments are provider profile IDs.
PROFILE_ID_COMMANDS = {
    "providers",
    "providers status",
    "providers add",
    "providers sync",
}


def profile_ids() -> list[str]:
    ids: list[str] = []
    for path in paths.list_resources("provider-profiles").values():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            ids.append(data["id"])
    return sorted(set(ids))


def overlay_names() -> list[str]:
    names = paths.list_resources("policy-overlays")
    return [name.removesuffix(".yaml") for name in names]


def _match(done: Sequence[str]) -> tuple[Command, list[str]] | None:
    for command in sorted(COMMANDS, key=lambda c: -len(c.name.split())):
        words = command.name.split()
        if list(done[: len(words)]) == words:
            return command, list(done[len(words) :])
    return None


def _parser(command: Command) -> argparse.ArgumentParser | None:
    try:
        module = importlib.import_module(command.module)
        return module.build_parser()
    except (ImportError, AttributeError):
        return None


def _names(done: Sequence[str]) -> list[str]:
    """Next command word after the words already typed."""
    names = []
    for command in COMMANDS:
        words = command.name.split()
        if list(done) == words[: len(done)] and len(words) > len(done):
            names.append(words[len(done)])
    return sorted(set(names))


def candidates(words: Sequence[str]) -> list[str]:
    """Return completions for ``words[-1]`` given the words before it."""
    if not words:
        return []
    *done, current = words
    found = _match(done)
    if found is None:
        options = ["--help", "--version"] if not done else []
        return [c for c in _names(done) + options if c.startswith(current)]
    command, rest = found
    parser = _parser(command)
    if parser is None:
        return []
    actions = parser._actions
    if rest:
        previous = next(
            (a for a in actions if rest[-1] in a.option_strings and a.nargs != 0), None
        )
        if previous is not None:
            values = [str(c) for c in previous.choices or []]
            return [v for v in values if v.startswith(current)]
    if current.startswith("-"):
        options = sorted({o for a in actions for o in a.option_strings})
        return [o for o in options if o.startswith(current)]
    found_values: list[str] = []
    if not rest:
        # A command that is also a group offers its subcommands first.
        found_values += _names(done)
    if command.name in PROFILE_ID_COMMANDS:
        found_values += profile_ids()
    if command.name == "policy apply":
        found_values += overlay_names()
    return [v for v in found_values if v.startswith(current)]


BASH = """\
_exoshell() {
    local words=("${COMP_WORDS[@]:1:$COMP_CWORD}")
    local candidates
    candidates="$(exoshell __complete -- "${words[@]}" 2>/dev/null)"
    COMPREPLY=()
    if [ -n "$candidates" ]; then
        local IFS=$'\\n'
        COMPREPLY=($(compgen -W "$candidates" -- "${COMP_WORDS[COMP_CWORD]}"))
    else
        # Nothing to suggest (a path, a free-form value): complete file names.
        compopt -o default 2>/dev/null
    fi
}
complete -F _exoshell exoshell
"""

ZSH = "autoload -U +X bashcompinit && bashcompinit\n" + BASH


def script(shell: str) -> str:
    return {"bash": BASH, "zsh": ZSH}[shell]
