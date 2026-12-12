#!/usr/bin/env python3
"""Offline unit tests for scripts/emit_change_event.py and spec-changed.schema.json."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "webhooks" / "spec-changed.schema.json"

sys.path.insert(0, str(ROOT / "scripts"))
import emit_change_event  # noqa: E402


def _load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _validate_payload(payload: dict) -> None:
    schema = _load_schema()
    jsonschema.validate(
        instance=payload,
        schema=schema,
        format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER,
    )


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _base_spec() -> dict:
    return {
        "openapi": "3.0.0",
        "info": {"title": "Fixture API", "version": "1.0.0"},
        "paths": {
            "/unchanged": {
                "parameters": [{"name": "x-trace", "in": "header", "schema": {"type": "string"}}],
                "get": {
                    "operationId": "getUnchanged",
                    "summary": "Unchanged",
                    "responses": {"200": {"description": "OK"}},
                },
            },
            "/removed": {
                "delete": {
                    "operationId": "deleteLegacy",
                    "summary": "Delete legacy",
                    "responses": {"204": {"description": "No content"}},
                }
            },
            "/prose": {
                "get": {
                    "operationId": "getProse",
                    "summary": "Old summary",
                    "description": "Old description",
                    "x-mint": {"href": "/aigw/api-reference/prose/get-prose"},
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/provenance": {
                "post": {
                    "operationId": "createProvenance",
                    "summary": "Create",
                    "x-airs-provenance": {
                        "claims": [{"id": "CLM-1", "revision": "r1"}],
                        "text_digest": "sha256:aaa",
                    },
                    "responses": {"201": {"description": "Created"}},
                }
            },
            "/structure": {
                "put": {
                    "operationId": "updateStructure",
                    "summary": "Update",
                    "x-airs-provenance": {
                        "claims": [{"id": "CLM-2", "revision": "r2"}],
                        "text_digest": "sha256:bbb",
                    },
                    "parameters": [
                        {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer"}}
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            },
        },
    }


def _head_spec() -> dict:
    spec = yaml.safe_load(yaml.safe_dump(_base_spec()))
    # Removed operation
    del spec["paths"]["/removed"]
    # Added operation (without operationId to cover nullable operation_id)
    spec["paths"]["/added"] = {
        "post": {
            "summary": "Added endpoint",
            "responses": {"201": {"description": "Created"}},
        }
    }
    # Prose-only change + x-mint move (must still classify as prose_changed, not structure_changed)
    spec["paths"]["/prose"]["get"]["summary"] = "New summary"
    spec["paths"]["/prose"]["get"]["x-mint"] = {"href": "/aigw/api-reference/new-tag/get-prose"}
    # Provenance-only change
    spec["paths"]["/provenance"]["post"]["x-airs-provenance"] = {
        "claims": [{"id": "CLM-1", "revision": "r2"}],
        "text_digest": "sha256:ccc",
    }
    # Structural change
    spec["paths"]["/structure"]["put"]["parameters"][0]["required"] = True
    return spec


def test_index_extracts_http_methods_only_and_ignores_non_dict_paths():
    spec = {
        "paths": {
            "/ok": {
                "parameters": [{"name": "p", "in": "query"}],
                "summary": "path-level summary",
                "get": {"operationId": "listOk"},
                "post": {"operationId": "createOk"},
                "x-custom": {"ignored": True},
            },
            "/malformed": None,
        }
    }
    indexed = emit_change_event.index(spec)
    assert set(indexed.keys()) == {("get", "/ok"), ("post", "/ok")}
    assert emit_change_event.index(None) == {}


def test_shape_of_ignores_documentation_and_mint_fields():
    op_a = {
        "operationId": "getItem",
        "summary": "Old",
        "description": "Old desc",
        "externalDocs": {"url": "https://example.com/a"},
        "x-airs-provenance": {"claims": [{"id": "C1"}], "text_digest": "d1"},
        "x-mint": {"href": "/aigw/api-reference/old/get-item"},
        "responses": {"200": {"description": "OK"}},
    }
    op_b = {
        "operationId": "getItem",
        "summary": "New",
        "description": "New desc",
        "externalDocs": {"url": "https://example.com/b"},
        "x-airs-provenance": {"claims": [{"id": "C2"}], "text_digest": "d2"},
        "x-mint": {"href": "/aigw/api-reference/new/get-item"},
        "responses": {"200": {"description": "OK"}},
    }
    assert emit_change_event.shape_of(op_a) == emit_change_event.shape_of(op_b)


def test_classify_covers_all_change_types_and_precedence():
    base_op = {
        "operationId": "op",
        "summary": "s1",
        "description": "d1",
        "x-airs-provenance": {"claims": [{"id": "C1", "revision": "1"}]},
        "responses": {"200": {"description": "OK"}},
    }

    assert emit_change_event.classify(None, base_op) == "added"
    assert emit_change_event.classify(base_op, None) == "removed"
    assert emit_change_event.classify(base_op, dict(base_op)) is None

    # Only x-mint changed -> no change emitted
    mint_only = {**base_op, "x-mint": {"href": "/aigw/api-reference/x/op"}}
    assert emit_change_event.classify(base_op, mint_only) is None

    # Prose change
    prose = {**base_op, "summary": "s2"}
    assert emit_change_event.classify(base_op, prose) == "prose_changed"

    # Provenance takes precedence over prose
    prov = {**prose, "x-airs-provenance": {"claims": [{"id": "C1", "revision": "2"}]}}
    assert emit_change_event.classify(base_op, prov) == "provenance_changed"

    # Structure takes precedence over provenance and prose
    struct = {**prov, "responses": {"200": {"description": "OK"}, "400": {"description": "Bad"}}}
    assert emit_change_event.classify(base_op, struct) == "structure_changed"


def test_oasdiff_breaking_degrades_when_binary_missing(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(emit_change_event.shutil, "which", lambda _: None)
    result = emit_change_event.oasdiff_breaking(tmp_path / "a.yaml", tmp_path / "b.yaml")
    assert result == []
    assert "oasdiff not installed" in capsys.readouterr().err


def test_oasdiff_breaking_parses_json_and_handles_invalid_json(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(emit_change_event.shutil, "which", lambda _: "/usr/local/bin/oasdiff")

    sample_entries = [
        {
            "id": "new-required-request-parameter",
            "text": "added new required query param 'limit'",
            "level": 3,
            "operation": "PUT",
            "path": "/structure",
        }
    ]
    monkeypatch.setattr(
        emit_change_event.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0], returncode=1, stdout=json.dumps(sample_entries), stderr=""
        ),
    )
    assert emit_change_event.oasdiff_breaking(tmp_path / "a.yaml", tmp_path / "b.yaml") == sample_entries

    # Empty stdout returns []
    monkeypatch.setattr(
        emit_change_event.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], returncode=0, stdout="  \n", stderr=""),
    )
    assert emit_change_event.oasdiff_breaking(tmp_path / "a.yaml", tmp_path / "b.yaml") == []

    # Unparseable stdout returns [] with stderr note
    monkeypatch.setattr(
        emit_change_event.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0], returncode=2, stdout="{not-json", stderr="boom"
        ),
    )
    assert emit_change_event.oasdiff_breaking(tmp_path / "a.yaml", tmp_path / "b.yaml") == []
    assert "could not parse oasdiff output" in capsys.readouterr().err


def test_main_emits_schema_valid_payload_from_isolated_git_repo(tmp_path: Path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")

    (repo / "openapi.yaml").write_text(yaml.safe_dump(_base_spec(), sort_keys=False), encoding="utf-8")
    _git(repo, "add", "openapi.yaml")
    _git(repo, "commit", "-m", "base spec")
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "openapi.yaml").write_text(yaml.safe_dump(_head_spec(), sort_keys=False), encoding="utf-8")
    _git(repo, "add", "openapi.yaml")
    _git(repo, "commit", "-m", "head spec")
    head_sha = _git(repo, "rev-parse", "HEAD")

    monkeypatch.setattr(emit_change_event, "ROOT", repo)
    monkeypatch.setattr(
        emit_change_event,
        "oasdiff_breaking",
        lambda _b, _h: [
            {
                "id": "new-required-request-parameter",
                "text": "query parameter 'limit' became required",
                "level": 3,
                "operation": "PUT",
                "path": "/structure",
            }
        ],
    )

    out_path = tmp_path / "build" / "spec-changed.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "emit_change_event.py",
            "--base",
            "HEAD~1",
            "--head",
            "HEAD",
            "--repository",
            "PaloAltoNetworks/openapi",
            "--ref",
            "refs/heads/main",
            "-o",
            str(out_path),
        ],
    )

    rc = emit_change_event.main()
    assert rc == 0
    assert out_path.exists()

    payload = json.loads(out_path.read_text(encoding="utf-8"))
    _validate_payload(payload)

    assert payload["event"] == "spec.changed"
    assert payload["spec"] == {
        "repository": "PaloAltoNetworks/openapi",
        "ref": "refs/heads/main",
        "commit": head_sha,
        "previous_commit": base_sha,
    }
    assert payload["breaking_change_count"] == 1

    by_key = {(op["method"], op["path"]): op for op in payload["operations"]}
    assert set(by_key.keys()) == {
        ("post", "/added"),
        ("delete", "/removed"),
        ("get", "/prose"),
        ("post", "/provenance"),
        ("put", "/structure"),
    }

    assert by_key[("post", "/added")]["change"] == "added"
    assert by_key[("post", "/added")]["operation_id"] is None
    assert by_key[("post", "/added")]["breaking"] is False

    assert by_key[("delete", "/removed")]["change"] == "removed"
    assert by_key[("get", "/prose")]["change"] == "prose_changed"

    prov_entry = by_key[("post", "/provenance")]
    assert prov_entry["change"] == "provenance_changed"
    assert prov_entry["claims"] == [{"id": "CLM-1", "revision": "r2"}]
    assert prov_entry["text_digest"] == "sha256:ccc"

    struct_entry = by_key[("put", "/structure")]
    assert struct_entry["change"] == "structure_changed"
    assert struct_entry["breaking"] is True
    assert struct_entry["breaking_changes"] == [
        {
            "id": "new-required-request-parameter",
            "text": "query parameter 'limit' became required",
            "level": 3,
        }
    ]
    assert struct_entry["claims"] == [{"id": "CLM-2", "revision": "r2"}]

    out_text = capsys.readouterr().out
    assert "5 changed operation(s)" in out_text
    assert "1 breaking change(s):" in out_text


def test_main_emits_schema_valid_payload_when_no_changes_and_no_oasdiff(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")

    (repo / "openapi.yaml").write_text(yaml.safe_dump(_base_spec(), sort_keys=False), encoding="utf-8")
    _git(repo, "add", "openapi.yaml")
    _git(repo, "commit", "-m", "initial")

    monkeypatch.setattr(emit_change_event, "ROOT", repo)
    monkeypatch.setattr(emit_change_event.shutil, "which", lambda _: None)

    out_path = tmp_path / "event.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["emit_change_event.py", "--base", "HEAD", "--head", "HEAD", "-o", str(out_path)],
    )

    assert emit_change_event.main() == 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    _validate_payload(payload)
    assert payload["breaking_change_count"] == 0
    assert payload["operations"] == []


def test_schema_rejects_malformed_webhook_payloads():
    schema = _load_schema()
    valid = {
        "event": "spec.changed",
        "emitted_at": "2026-12-12T00:00:00Z",
        "spec": {
            "repository": "PaloAltoNetworks/openapi",
            "ref": "refs/heads/main",
            "commit": "a" * 40,
            "previous_commit": None,
        },
        "breaking_change_count": 0,
        "operations": [],
    }
    _validate_payload(valid)

    bad_commit = {**valid, "spec": {**valid["spec"], "commit": "not-a-sha"}}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad_commit, schema)

    bad_change = {
        **valid,
        "operations": [{"method": "get", "path": "/x", "change": "unknown_kind"}],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad_change, schema)

    extra_field = {**valid, "unexpected": True}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(extra_field, schema)
