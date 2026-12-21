"""Prompting behind one small interface, so flows never touch the terminal."""

from __future__ import annotations

import getpass
import sys
import warnings
from typing import Protocol


class NeedsInput(Exception):
    """A step needs an answer that this prompter cannot give."""


class Prompter(Protocol):
    # False when no one can answer: browser steps and secrets must fail instead.
    interactive: bool

    def info(self, message: str) -> None: ...
    def warn(self, message: str) -> None: ...
    def confirm(self, question: str, default: bool = False) -> bool: ...
    def choose(self, title: str, options: list[str]) -> int | None: ...
    def text(self, prompt: str) -> str: ...
    def secret(self, label: str) -> str: ...


class TerminalPrompter:
    """Asks on the terminal. Secrets use getpass and are never echoed."""

    interactive = True

    def info(self, message: str) -> None:
        print(message)

    def warn(self, message: str) -> None:

        print(message, file=sys.stderr)

    def confirm(self, question: str, default: bool = False) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        answer = self.text(f"{question}? {hint} ").lower()
        return default if not answer else answer in {"y", "yes"}

    def choose(self, title: str, options: list[str]) -> int | None:
        """Numbered menu; None when the answer is empty (finish)."""
        print(f"\n{title}")
        for index, option in enumerate(options, 1):
            print(f"  {index:>2}  {option}")
        while True:
            answer = self.text("Select an item (Enter to finish): ")
            if not answer:
                return None
            try:
                number = int(answer)
            except ValueError:
                number = 0
            if 1 <= number <= len(options):
                return number - 1
            print("Choose a numbered item.")

    def text(self, prompt: str) -> str:
        try:
            return input(prompt).strip()
        except EOFError:
            print()
            return ""

    def secret(self, label: str) -> str:
        with warnings.catch_warnings():
            # getpass can otherwise fall back to reading with terminal echo on.
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(f"{label} (Enter to skip): ")


class AssumeYesPrompter(TerminalPrompter):
    """Answers yes to every confirmation and refuses to ask anything else."""

    interactive = False

    def confirm(self, question: str, default: bool = False) -> bool:
        print(f"{question} (--yes, proceeding)")
        return True

    def choose(self, title: str, options: list[str]) -> int | None:
        raise NeedsInput(title)

    def text(self, prompt: str) -> str:
        raise NeedsInput(prompt)

    def secret(self, label: str) -> str:
        raise NeedsInput(label)


def prompter_for(assume_yes: bool) -> Prompter:
    return AssumeYesPrompter() if assume_yes else TerminalPrompter()
