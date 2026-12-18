#!/usr/bin/env python3
"""Offline unit tests for the identity, drop and prose helpers in scripts/build.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build  # noqa: E402
import emit_change_event  # noqa: E402


# --- drops ------------------------------------------------------------------

def test_drop_key_lowers_only_the_method():
    assert build.drop_key("GET /guardrails/{guardrailId}") == "get /guardrails/{guardrailId}"
    assert build.drop_key("  post   /a/B ") == "post /a/B"


def test_a_drop_entry_with_a_capital_in_its_path_matches():
    drops = build.Drops(set(), {build.drop_key("GET /guardrails/{guardrailId}")}, set())
    assert build.matches_drop("/guardrails/{guardrailId}", "get", {"tags": ["X"]}, drops)


def _spec_with_ref_param():
    return {
        "components": {"parameters": {"OrgId": {"name": "organisation_id", "in": "query"}}},
        "paths": {
            "/a": {
                "parameters": [{"name": "organisation_id", "in": "query"}],
                "get": {
                    "tags": ["A"],
                    "parameters": [{"$ref": "#/components/parameters/OrgId"},
                                   {"name": "keep", "in": "query"}],
                },
            }
        },
    }


def test_dropped_params_follow_refs_and_path_level_parameters():
    spec = _spec_with_ref_param()
    drops = build.Drops(set(), set(), {"organisation_id"})
    item = spec["paths"]["/a"]
    assert build.dropped_params(spec, item["get"], drops) == [
        {"$ref": "#/components/parameters/OrgId"}]
    assert len(build.dropped_params(spec, item, drops)) == 1
    with pytest.raises(SystemExit) as exc:
        build.check_drops(spec, drops)
    assert "(path level)" in str(exc.value) and "GET /a ?organisation_id" in str(exc.value)


def test_apply_drops_removes_ref_and_path_level_parameters():
    spec = _spec_with_ref_param()
    gone = build.apply_drops(spec, build.Drops(set(), set(), {"organisation_id"}))
    assert len(gone) == 2
    assert "parameters" not in spec["paths"]["/a"]
    assert spec["paths"]["/a"]["get"]["parameters"] == [{"name": "keep", "in": "query"}]


# --- tags-map ---------------------------------------------------------------

def test_a_tag_in_an_undeclared_group_fails(tmp_path: Path):
    path = tmp_path / "tags-map.yaml"
    path.write_text("groups:\n- id: core\n  title: Core\n"
                    "tags:\n- to: Chat\n  group: core\n- to: Lost\n  group: nowhere\n")
    with pytest.raises(SystemExit, match="Lost -> nowhere"):
        build.load_tag_map(path)


# --- prose ------------------------------------------------------------------

def test_written_prose_sees_every_prose_key_and_only_prose():
    op = {
        "summary": "s",
        "description": "",
        "x-codeSamples": [{"lang": "curl", "source": "curl ..."}],
        "servers": [{"url": "https://x", "description": "engineering-owned"}],
        "requestBody": {"content": {"application/json": {"schema": {
            "properties": {"description": {"type": "string", "description": "d"}},
            "default": {"description": "a literal"},
        }}}},
    }
    found = build.written_prose(op)
    assert set(found) == {
        "/summary",
        "/x-codeSamples",
        "/requestBody/content/application~1json/schema/properties/description/description",
    }


def test_written_prose_agrees_with_strip_prose():
    op = {"summary": "s", "examples": {"a": 1},
          "parameters": [{"name": "p", "description": "d"}]}
    assert build.written_prose(op)
    build.strip_prose(op)
    assert build.written_prose(op) == {}


def test_prose_digest_is_unambiguous():
    a = build.prose_digest({"/summary": "a b", "/description": ""})
    b = build.prose_digest({"/summary": "a", "/description": "b"})
    assert a != b and a.startswith("sha256-")


# --- change events ------------------------------------------------------------

def _rev(enum):
    return {
        "components": {"schemas": {
            "Outer": {"type": "object", "properties": {"inner": {"$ref": "#/components/schemas/Inner"}}},
            "Inner": {"type": "string", "enum": enum, "description": "prose"},
        }},
    }


OP = {"tags": ["A"], "responses": {"200": {"description": "",
      "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Outer"}}}}}}


def test_a_change_to_a_shared_component_is_a_structure_change():
    base = emit_change_event.Shapes(_rev(["a"]))
    head = emit_change_event.Shapes(_rev(["a", "b"]))
    assert emit_change_event.classify(OP, OP, base, head) == "structure_changed"


def test_component_prose_alone_is_not_structure():
    spec = _rev(["a"])
    edited = _rev(["a"])
    edited["components"]["schemas"]["Inner"]["description"] = "other prose"
    assert emit_change_event.classify(
        OP, OP, emit_change_event.Shapes(spec), emit_change_event.Shapes(edited)) is None


def test_a_tag_rename_is_not_a_structure_change():
    renamed = {**OP, "tags": ["B"], "x-mint": {"href": "/aigw/api-reference/b/x"}}
    assert emit_change_event.classify(OP, renamed) is None


def test_a_grounded_prose_edit_is_prose_changed():
    claims = [{"id": "C1", "revision": "1"}]
    before = {**OP, "summary": "old", "x-airs-provenance": {"claims": claims, "text_digest": "d1"}}
    after = {**OP, "summary": "new", "x-airs-provenance": {"claims": claims, "text_digest": "d2"}}
    assert emit_change_event.classify(before, after) == "prose_changed"
