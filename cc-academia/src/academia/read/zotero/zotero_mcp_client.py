"""Client for the zotero-mcp server (stdio and HTTP transports), the first sync backend."""

from __future__ import annotations

import contextlib
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from academia.core.http import open_web

# Default HTTP port for zotero-mcp serve
MCP_DEFAULT_PORT = 8484
MCP_HTTP_BASE = f"http://127.0.0.1:{MCP_DEFAULT_PORT}"
# Use uv tool run for cross-platform portability — identical to .mcp.json config.
# NOTE: the CLI entry point is "zotero-mcp", NOT "pyzotero-mcp" (that name
# belongs to the much smaller read-only `pyzotero` dependency package and
# silently resolves to the wrong, write-less server).
MCP_CMD = "uv"
MCP_ARGS = ["tool", "run", "--from", "zotero-mcp-server==0.6.3", "zotero-mcp"]


# ── zotero-mcp client (stdio + HTTP) ─────────────────────────────────


class ZoteroMCPError(Exception):
    """Error from the zotero-mcp server."""

    def __init__(self, message: str, code: int = -1):
        super().__init__(f"[zotero-mcp] {message}")
        self.code = code


class ZoteroMCPClient:
    """Client for the 54yyyu/zotero-mcp MCP server.

    Supports two transports:
      - stdio: spawn ``zotero-mcp serve --transport stdio``
      - http:  connect to ``zotero-mcp serve --transport streamable-http --port N``

    Tool names are the well-known names from the 54yyyu/zotero-mcp repo.
    """

    def __init__(self, http_url: str | None = None, timeout: float = 30.0):
        self._http_url = http_url or MCP_HTTP_BASE
        self._timeout = timeout
        self._req_id = 0
        self._proc: subprocess.Popen | None = None
        self._stdio_lock = threading.Lock()
        self._initialized = False

    # ── low-level JSON-RPC ───────────────────────────────────────

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _http_rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send JSON-RPC via HTTP POST."""
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {},
        }
        data = json.dumps(payload).encode("utf-8")
        try:
            with open_web(
                f"{self._http_url}/mcp",
                data=data,
                method="POST",
                headers={"Content-Type": "application/json"},
                timeout=self._timeout,
            ) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.URLError as e:
            raise ZoteroMCPError(f"Connection failed: {e.reason}") from e
        except OSError as e:
            raise ZoteroMCPError(f"OS error: {e}") from e
        if "error" in body:
            err = body["error"]
            raise ZoteroMCPError(err.get("message", "?"), err.get("code", -1))
        return body.get("result", body)

    def _stdio_rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send JSON-RPC via spawned subprocess stdio."""
        if not self._proc or self._proc.poll() is not None:
            raise ZoteroMCPError("stdio process not running")

        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {},
        }
        line = json.dumps(payload) + "\n"

        with self._stdio_lock:
            try:
                self._proc.stdin.write(line.encode("utf-8"))  # type: ignore[union-attr]
                self._proc.stdin.flush()  # type: ignore[union-attr]
                response_line = self._proc.stdout.readline()  # type: ignore[union-attr]
                body = json.loads(response_line)
            except (BrokenPipeError, json.JSONDecodeError) as e:
                raise ZoteroMCPError(f"stdio communication failed: {e}") from e

        if "error" in body:
            err = body["error"]
            raise ZoteroMCPError(err.get("message", "?"), err.get("code", -1))
        return body.get("result", body)

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._proc and self._proc.poll() is None:
            return self._stdio_rpc(method, params)
        return self._http_rpc(method, params)

    # ── lifecycle ────────────────────────────────────────────────

    def available(self) -> bool:
        """Check whether zotero-mcp can be reached.

        Tries HTTP first (quick 2s check), then stdio spawn.
        """
        # 1) Quick HTTP check
        try:
            with open_web(f"{self._http_url}/mcp", method="HEAD", timeout=2):
                pass
            # If reachable, do full initialize
            self._http_rpc(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "cc-academia", "version": "1.0"},
                },
            )
            self._initialized = True
            return True
        except (OSError, ValueError, ZoteroMCPError):
            pass  # no HTTP server answering: fall through to the stdio spawn

        # 2) Try spawning stdio process
        try:
            self._proc = subprocess.Popen(
                [MCP_CMD, *MCP_ARGS, "serve", "--transport", "stdio"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            time.sleep(0.5)
            if self._proc.poll() is not None:
                self._proc = None
                return False
            self._stdio_rpc(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "cc-academia", "version": "1.0"},
                },
            )
            self._stdio_rpc("notifications/initialized", {})
            self._initialized = True
            return True
        except (ZoteroMCPError, FileNotFoundError, OSError):
            self._cleanup_proc()
            return False

    def _cleanup_proc(self) -> None:
        if self._proc:
            try:
                self._proc.stdin.close()
                self._proc.stdout.close()
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                with contextlib.suppress(Exception):
                    self._proc.kill()
            self._proc = None

    def close(self) -> None:
        """Shut down the stdio subprocess if running."""
        self._cleanup_proc()

    # ── well-known tool calls ────────────────────────────────────

    def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._rpc("tools/call", {"name": tool, "arguments": arguments})

    def import_pdf(self, pdf_path: Path, collection: str = "Literature Review") -> str | None:
        """Import a PDF file; Zotero extracts metadata automatically.

        Uses ``zotero_add_from_file``. Returns the Zotero item key.
        """
        abs_path = str(pdf_path.resolve())
        result = self._call(
            "zotero_add_from_file",
            {
                "path": abs_path,
                "collections": [collection],
                "create_missing_collections": True,
                "if_exists": "skip",
            },
        )
        return _extract_key(result)

    def add_by_doi(
        self, doi: str, pdf_path: str | None = None, collection: str = "Literature Review"
    ) -> str | None:
        """Add a paper by DOI; the OA PDF cascade runs automatically.

        Uses ``zotero_add_by_doi``. If *pdf_path* is provided and no OA PDF
        is found, the local PDF is attached via ``zotero_add_from_file``.
        """
        result = self._call(
            "zotero_add_by_doi",
            {
                "doi": doi,
                "collections": [collection],
                "create_missing_collections": True,
                "if_exists": "skip",
            },
        )
        key = _extract_key(result)
        if key and pdf_path and Path(pdf_path).exists():
            # Attach local PDF if OA cascade didn't find one
            with contextlib.suppress(ZoteroMCPError):
                self._call(
                    "zotero_add_from_file",
                    {
                        "path": str(Path(pdf_path).resolve()),
                        "collections": [collection],
                    },
                )
        return key

    def add_by_bibtex(self, bibtex: str, collection: str = "Literature Review") -> str | None:
        """Add a paper via BibTeX."""
        result = self._call(
            "zotero_add_by_bibtex",
            {
                "bibtex": bibtex,
                "collections": [collection],
                "create_missing_collections": True,
                "if_exists": "skip",
            },
        )
        return _extract_key(result)

    def ensure_collection(self, name: str) -> bool:
        """Create a collection if it doesn't exist (idempotent)."""
        try:
            self._call("zotero_create_collection", {"name": name})
            return True
        except ZoteroMCPError:
            return False  # already exists

    def add_to_collection(self, item_key: str, collection: str) -> bool:
        """Add an item to a collection."""
        try:
            self._call(
                "zotero_manage_collections",
                {
                    "action": "add",
                    "item_keys": [item_key],
                    "collection": collection,
                },
            )
            return True
        except ZoteroMCPError:
            return False


def _extract_key(result: dict[str, Any]) -> str | None:
    """Extract a Zotero item key from a tool result, trying common fields."""
    key = result.get("key") or result.get("itemKey") or result.get("item_key")
    if key:
        return str(key)
    # Some tools return a list of results
    items = result.get("items") or result.get("results") or []
    if isinstance(items, list) and items:
        first = items[0]
        if isinstance(first, dict):
            key = first.get("key") or first.get("itemKey")
            if key:
                return str(key)
    return None
