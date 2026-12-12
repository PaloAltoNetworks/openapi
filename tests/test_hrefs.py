#!/usr/bin/env python3
"""Offline unit tests for scripts/hrefs.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import hrefs  # noqa: E402


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("createChatCompletion", "create-chat-completion"),
        ("API Keys", "api-keys"),
        ("MCPServerID", "mcp-server-id"),
        ("getHTTPResponse200", "get-http-response200"),
        ("fine_tuning/jobs", "fine-tuning-jobs"),
        ("  --Spaces & Symbols!!--  ", "spaces-symbols"),
        ("Fine-Tuning", "fine-tuning"),
    ],
)
def test_kebab(raw: str, expected: str):
    assert hrefs.kebab(raw) == expected


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("Chat", "chat"),
        ("MCP Servers > User Access", "mcp-servers/user-access"),
        ("Analytics > Graphs", "analytics/graphs"),
        ("Integrations > > Models", "integrations/models"),
    ],
)
def test_tag_path(tag: str, expected: str):
    assert hrefs.tag_path(tag) == expected


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("get", "/analytics/graphs/cache/hit-rate", "get-analytics-graphs-cache-hit-rate"),
        ("GET", "/api-keys/{id}", "get-api-keys-by-id"),
        ("DELETE", "/api-keys/{id}", "delete-api-keys-by-id"),
        (
            "put",
            "/guardrails/{guardrailId}/mcp-servers/{mcpServerId}",
            "put-guardrails-by-guardrail-id-mcp-servers-by-mcp-server-id",
        ),
        ("get", "/", "get"),
    ],
)
def test_path_slug(method: str, path: str, expected: str):
    assert hrefs.path_slug(method, path) == expected


def test_key_normalizes_method_uppercase():
    assert hrefs.key("post", "/chat/completions") == "POST /chat/completions"
    assert hrefs.key("GET", "/models/{model}") == "GET /models/{model}"


def test_derive_uses_operation_id_and_first_tag():
    op = {
        "operationId": "createChatCompletion",
        "tags": ["Chat", "Ignored Secondary Tag"],
    }
    assert (
        hrefs.derive("post", "/chat/completions", op)
        == "/aigw/api-reference/chat/create-chat-completion"
    )


def test_derive_falls_back_to_path_slug_without_operation_id():
    op = {"tags": ["Analytics > Graphs"]}
    assert (
        hrefs.derive("get", "/analytics/graphs/cache/{metricId}", op)
        == "/aigw/api-reference/analytics/graphs/get-analytics-graphs-cache-by-metric-id"
    )


def test_derive_raises_system_exit_when_untagged():
    with pytest.raises(SystemExit, match="GET /orphan has no tag"):
        hrefs.derive("get", "/orphan", {"operationId": "getOrphan"})

    with pytest.raises(SystemExit, match="POST /empty-tags has no tag"):
        hrefs.derive("post", "/empty-tags", {"tags": []})


def test_load_returns_empty_when_file_missing(tmp_path: Path, monkeypatch):
    missing = tmp_path / "hrefs.yaml"
    monkeypatch.setattr(hrefs, "HREFS", missing)

    loaded_hrefs, loaded_pinned = hrefs.load()

    assert loaded_hrefs == {}
    assert loaded_pinned == set()


def test_save_and_load_roundtrip_with_sorted_pinned(tmp_path: Path, monkeypatch):
    target = tmp_path / "hrefs.yaml"
    monkeypatch.setattr(hrefs, "HREFS", target)

    mapping = {
        "POST /chat/completions": "/aigw/api-reference/chat/create-chat-completion",
        "GET /models": "/aigw/api-reference/models/list-models",
    }
    pinned = {"GET /models", "DELETE /legacy/{id}"}

    hrefs.save(mapping, pinned)

    text = target.read_text(encoding="utf-8")
    assert text.startswith("# The published URL of every operation's reference page.")
    # Pinned entries should be serialized in deterministic sorted order.
    pinned_block = text.split("pinned:\n", 1)[1]
    assert pinned_block.index("DELETE /legacy/{id}") < pinned_block.index("GET /models")

    loaded_hrefs, loaded_pinned = hrefs.load()
    assert loaded_hrefs == mapping
    assert loaded_pinned == pinned
