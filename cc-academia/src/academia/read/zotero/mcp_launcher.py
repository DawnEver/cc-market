"""Console entry point for the Zotero MCP server.

Installed as ``academia-zotero-mcp``, so ``.mcp.json`` names a command instead of
a script path -- a path breaks the moment the plugin updates.

Two jobs before handing over: load the environment, and apply the pyzotero
attachment-filename patch.
"""

from __future__ import annotations

import sys

from academia.core import environment, paths


def load_env() -> None:
    """Read the ``.env`` files the CLI reads (:func:`academia.core.paths.env_file_candidates`).

    Stdlib only, and non-overriding: a value already exported by the host wins over the file.
    """
    for candidate in paths.env_file_candidates():
        environment.load_file(candidate)


def main() -> int:
    load_env()

    from academia.read.zotero import mcp_patch

    mcp_patch.apply()

    try:
        from zotero_mcp.cli import main as server_main
    except ImportError:
        print(
            "zotero-mcp-server is not installed. Launch it with:\n"
            "  uv run --no-project --with 'zotero-mcp-server[semantic,pdf]' academia-zotero-mcp",
            file=sys.stderr,
        )
        return 2

    return int(server_main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
