"""Print the shell completion script.

Add one line to your shell startup file:

  bash:  eval "$(exoshell completion bash)"   # ~/.bashrc
  zsh:   eval "$(exoshell completion zsh)"    # ~/.zshrc
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from exoshell import completion


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell completion",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("shell", choices=["bash", "zsh"])
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(completion.script(args.shell), end="")
    return 0
