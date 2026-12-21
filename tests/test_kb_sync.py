#!/usr/bin/env python3
"""KB sync (OAS-41): one provenance copy, the inbound payload, moved operations."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build  # noqa: E402
import drift  # noqa: E402
import emit_change_event as ev  # noqa: E402


def _spec(claims, summary="", digest=""):
    op = {
        "tags": ["A"],
        "summary": summary,
        "x-airs-provenance": {"claims": claims, "origin_kind": "human",
                              "text_digest": digest},
        "responses": {"200": {"description": ""}},
    }
    return {"paths": {"/a": {"get": op}}}


def _kinds(findings):
    return sorted(f["kind"] for f in findings)


# --- provenance has one home ------------------------------------------------

def test_reset_provenance_discards_a_copy_the_overlay_no_longer_has():
    spec = _spec([{"id": "C1", "revision": "r1"}])
    build.reset_provenance(spec)
    assert spec["paths"]["/a"]["get"]["x-airs-provenance"] == build.PROVENANCE_SCAFFOLD
    # A copy, not the shared constant.
    spec["paths"]["/a"]["get"]["x-airs-provenance"]["claims"].append("x")
    assert build.PROVENANCE_SCAFFOLD["claims"] == []


# --- drift ------------------------------------------------------------------

def test_the_payload_overrides_the_manifest():
    spec = _spec([{"id": "C1", "revision": "r1"}])
    manifest = {"claims": {"C1": {"revision": "r1", "status": "accepted"}}}
    changed = {"C1": {"revision": "r2", "status": "accepted", "supersedes": None}}
    findings, stats = drift.find_drift(spec, manifest, changed)
    assert _kinds(findings) == ["revision-drift"]
    assert stats["cite_changed"] == 1


def test_the_payload_alone_is_enough_and_absence_from_it_is_not_unknown():
    spec = _spec([{"id": "C1", "revision": "r1"}, {"id": "C9", "revision": "r1"}])
    changed = {"C1": {"revision": "r1", "status": "retracted", "supersedes": None}}
    findings, _ = drift.find_drift(spec, None, changed)
    assert _kinds(findings) == ["unaccepted-claim"]


def test_a_superseded_citation_names_its_successor():
    spec = _spec([{"id": "C1", "revision": "r1"}])
    manifest = {"claims": {
        "C1": {"revision": "r1", "status": "superseded"},
        "C2": {"revision": "r5", "status": "accepted", "supersedes": "C1"},
    }}
    findings, _ = drift.find_drift(spec, manifest, {})
    assert findings[0]["kind"] == "unaccepted-claim"
    assert "superseded by C2 at r5" in findings[0]["detail"]


def test_a_claim_without_a_revision_is_flagged():
    findings, _ = drift.find_drift(_spec([{"id": "C1"}]), None, {})
    assert _kinds(findings) == ["unpinned-claim"]


def test_drift_reads_prose_and_digest_from_the_published_spec():
    claims = [{"id": "C1", "revision": "r1"}]
    good = build.prose_digest({"/summary": "Lists things"})
    assert drift.find_drift(_spec(claims, "Lists things", good), None, {})[0] == []
    stale, _ = drift.find_drift(_spec(claims, "Lists other things", good), None, {})
    assert _kinds(stale) == ["stale-digest"]
    ungrounded, _ = drift.find_drift(_spec([], "Lists things"), None, {})
    assert _kinds(ungrounded) == ["ungrounded"]


def test_load_changed_claims_reads_a_webhook_payload(tmp_path: Path):
    path = tmp_path / "inbound.json"
    path.write_text(json.dumps({
        "event": "kb.claims.changed", "emitted_at": "2026-12-21T00:00:00Z",
        "claims": [{"id": "C1", "revision": "r2", "status": "accepted"}],
    }))
    assert drift.load_changed_claims(path) == {
        "C1": {"revision": "r2", "status": "accepted", "supersedes": None}}


# --- moved operations ---------------------------------------------------------

def _op(path_param, op_id=None, enum=("user", "service")):
    op = {"tags": ["API Keys"], "parameters": [
        {"name": path_param, "in": "path", "required": True,
         "schema": {"type": "string", "enum": list(enum)}}],
        "responses": {"200": {"description": ""}}}
    if op_id:
        op["operationId"] = op_id
    return op


def test_a_renamed_path_is_one_move_not_a_removal_and_an_addition():
    before = {("post", "/api-keys/{sub-type}"): _op("sub-type")}
    after = {("post", "/api-keys/{id}"): _op("id")}
    moves = ev.pair_moves(before, after, ev.Shapes(None), ev.Shapes(None))
    assert moves == {("post", "/api-keys/{id}"): ("post", "/api-keys/{sub-type}")}


def test_the_same_operation_id_pairs_even_when_the_shape_changed():
    before = {("get", "/old"): _op("x", "getThing")}
    after = {("get", "/new"): _op("x", "getThing", enum=("a",))}
    moves = ev.pair_moves(before, after, ev.Shapes(None), ev.Shapes(None))
    assert moves == {("get", "/new"): ("get", "/old")}


def test_ambiguous_shapes_are_not_paired():
    before = {("get", "/a"): _op("x"), ("get", "/b"): _op("x")}
    after = {("get", "/c"): _op("x")}
    assert ev.pair_moves(before, after, ev.Shapes(None), ev.Shapes(None)) == {}


def test_a_different_method_is_not_a_move_without_an_operation_id():
    before = {("get", "/a"): _op("x")}
    after = {("post", "/b"): copy.deepcopy(_op("x"))}
    assert ev.pair_moves(before, after, ev.Shapes(None), ev.Shapes(None)) == {}
