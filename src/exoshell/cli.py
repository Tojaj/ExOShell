"""The ``exoshell`` command: dispatch to lazily loaded commands."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Sequence

from exoshell import __version__
from exoshell.commands import COMMANDS, Command


def _usage(prefix: str = "") -> str:
    """Return help for all commands, or for the commands in one group."""
    selected = [c for c in COMMANDS if c.name.startswith(prefix)]
    width = max(len(c.name) for c in selected)
    lines = [f"usage: exoshell {prefix}<command> [options]", "", "commands:"]
    lines += [f"  {c.name:<{width}}  {c.summary}" for c in selected]
    lines += ["", "Run `exoshell <command> --help` for a command's options."]
    return "\n".join(lines)


def find_command(argv: Sequence[str]) -> tuple[Command, list[str]] | None:
    """Match the longest command name at the start of argv."""
    for command in sorted(COMMANDS, key=lambda c: -len(c.name.split())):
        words = command.name.split()
        if list(argv[: len(words)]) == words:
            return command, list(argv[len(words) :])
    return None


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``exoshell`` command and return its exit status."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        print(_usage())
        return 0 if args else 2
    if args[0] == "__complete":
        from exoshell import completion

        words = args[2:] if args[1:2] == ["--"] else args[1:]
        print("\n".join(completion.candidates(words)))
        return 0
    if args[0] == "--version":
        print(f"exoshell {__version__}")
        return 0
    match = find_command(args)
    if match is not None:
        command, rest = match
        module = importlib.import_module(command.module)
        return int(module.main(rest))
    groups = {c.name.split()[0] for c in COMMANDS if " " in c.name}
    if args[0] in groups:
        print(_usage(f"{args[0]} "))
        return 0 if len(args) > 1 and args[1] in ("-h", "--help") else 2
    print(f"exoshell: unknown command '{args[0]}'\n\n{_usage()}", file=sys.stderr)
    return 2
