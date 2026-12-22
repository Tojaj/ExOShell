"""Command registry.

A command is a module with ``main(argv: Sequence[str]) -> int`` that parses its
own arguments. Commands load lazily, so ``exoshell --help`` never imports a
command's dependencies. To add a command, write the module and add one entry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    """A named command, possibly in a group (``providers add``)."""

    name: str
    summary: str
    module: str


COMMANDS: tuple[Command, ...] = (
    Command("agent", "run a coding agent in a disposable sandbox", "exoshell.launcher"),
    Command(
        "doctor", "check the host, gateway, image and setup", "exoshell.commands.doctor"
    ),
    Command(
        "update",
        "pull the image and refresh profiles after an upgrade",
        "exoshell.commands.update",
    ),
    Command(
        "completion",
        "print the bash or zsh completion script",
        "exoshell.commands.completion",
    ),
    Command(
        "uninstall",
        "remove sandboxes, images, providers and state before uninstalling",
        "exoshell.commands.uninstall",
    ),
    Command(
        "image pull",
        "pull the published sandbox image used by default",
        "exoshell.commands.image_pull",
    ),
    Command(
        "providers",
        "show provider status and what to fix",
        "exoshell.commands.providers_status",
    ),
    Command(
        "providers status",
        "same as `providers`",
        "exoshell.commands.providers_status",
    ),
    Command(
        "providers add",
        "import provider profiles as needed and create providers",
        "exoshell.commands.providers_add",
    ),
    Command(
        "providers rotate",
        "replace stored provider credentials",
        "exoshell.commands.providers_rotate",
    ),
    Command(
        "providers remove",
        "delete provider instances (revoking OAuth where used)",
        "exoshell.commands.providers_remove",
    ),
    Command(
        "providers sync",
        "bring imported provider profiles up to date",
        "exoshell.commands.providers_sync",
    ),
    Command(
        "policy apply",
        "apply policy overlays to a running sandbox, or revert them",
        "exoshell.commands.policy_apply",
    ),
)
