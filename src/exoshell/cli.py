"""Command-line entry point.

For now the command runs the agent launcher unchanged. A modular command tree
(``exoshell agent``, ``exoshell providers ...``) replaces this delegation
without changing the entry point.
"""

from __future__ import annotations

from exoshell import launcher


def main() -> int:
    """Run the ``exoshell`` command and return its exit status."""
    return launcher.main()
