"""Tests for academia.read.zotero.mcp_client."""

from __future__ import annotations

import json

import pytest

from academia.core.errors import SourceError
from academia.core.http import Response
from academia.read.zotero import mcp_client


def test_extract_key_reads_direct_and_listed_results():
    assert mcp_client._extract_key({"itemKey": "AB12"}) == "AB12"
    assert mcp_client._extract_key({"items": [{"key": "CD34"}]}) == "CD34"
    assert mcp_client._extract_key({"items": []}) is None


def test_http_rpc_returns_the_result(monkeypatch):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}).encode()
    monkeypatch.setattr(mcp_client, "request", lambda *a, **k: Response(200, body, "", ""))
    assert mcp_client.ZoteroMCPClient()._http_rpc("ping") == {"ok": True}


def test_http_rpc_turns_a_transport_failure_into_a_client_error(monkeypatch):
    def refused(*args, **kwargs):
        raise SourceError("network_error: refused", "zotero-mcp", remedy="start zotero-mcp")

    monkeypatch.setattr(mcp_client, "request", refused)
    with pytest.raises(mcp_client.ZoteroMCPError, match="Connection failed"):
        mcp_client.ZoteroMCPClient()._http_rpc("ping")


def test_http_rpc_raises_the_servers_error(monkeypatch):
    body = json.dumps({"error": {"message": "no such tool", "code": -32601}}).encode()
    monkeypatch.setattr(mcp_client, "request", lambda *a, **k: Response(200, body, "", ""))
    with pytest.raises(mcp_client.ZoteroMCPError, match="no such tool"):
        mcp_client.ZoteroMCPClient()._http_rpc("ping")
