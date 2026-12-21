"""Provider core: OpenShell access, definitions, refresh logic and prompting.

Nothing in this package prints, reads stdin or parses command lines on its own.
Commands in ``exoshell.commands`` own the user interface and call into it.
"""
