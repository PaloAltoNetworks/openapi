#!/usr/bin/env python3
"""Offline unit tests for the `docs: false` tag flag in scripts/build.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build  # noqa: E402


def spec():
    return {
        "paths": {
            "/logs": {"get": {"tags": ["Logs"]}},
            "/logs/charts/cost": {"get": {"tags": ["Logs > Analytics"]}},
            "/old": {"get": {"tags": ["Logs"], "x-excluded": True}},
        }
    }


TAGDOC = {
    "tags": [
        {"to": "Logs", "group": "observability"},
        {"to": "Logs > Analytics", "group": "observability", "docs": False},
        {"to": "Feedback", "group": "observability", "docs": True},
    ]
}


def test_hidden_tags_only_docs_false():
    assert build.hidden_tags(TAGDOC) == {"Logs > Analytics"}


def test_apply_marks_hidden_and_clears_the_rest():
    s = spec()
    excluded = build.apply_docs_visibility(s, build.hidden_tags(TAGDOC))
    assert excluded == ["GET /logs/charts/cost"]
    assert s["paths"]["/logs/charts/cost"]["get"]["x-excluded"] is True
    # A stale marker on a visible tag is removed: the flag is the only switch.
    assert "x-excluded" not in s["paths"]["/old"]["get"]
    assert "x-excluded" not in s["paths"]["/logs"]["get"]


def test_excluded_operations_stay_out_of_navigation():
    s = spec()
    build.apply_docs_visibility(s, build.hidden_tags(TAGDOC))
    assert build.nav_entries(s) == {"Logs": ["GET /logs", "GET /old"]}
