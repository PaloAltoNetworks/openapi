#!/usr/bin/env python3
"""Offline unit tests for scripts/apply_overlay.py."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import apply_overlay  # noqa: E402


def _sample_spec() -> dict:
    return {
        "openapi": "3.0.0",
        "info": {
            "title": "Sample API",
            "version": "1.0.0",
            "description": "",
            "contact": {"name": "Team", "email": "old@example.com"},
        },
        "tags": [
            {"name": "Chat", "description": ""},
            {"name": "Files", "description": ""},
        ],
        "paths": {
            "/chat/completions": {
                "post": {
                    "operationId": "createChatCompletion",
                    "summary": "",
                    "description": "",
                    "tags": ["Chat"],
                    "x-legacy": "remove-me",
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }


def test_merge_recursive_dicts_and_replaces_scalars_and_lists():
    target = {
        "a": {"x": 1, "y": 2},
        "tags": ["old-a", "old-b"],
        "scalar": "before",
    }
    update = {
        "a": {"y": 20, "z": 30},
        "tags": ["new"],
        "scalar": "after",
        "added": {"nested": [1, 2]},
    }
    update_snapshot = copy.deepcopy(update)

    result = apply_overlay.merge(target, update)

    assert result == {
        "a": {"x": 1, "y": 20, "z": 30},
        "tags": ["new"],
        "scalar": "after",
        "added": {"nested": [1, 2]},
    }
    # Deepcopy guard: mutating merged result must not mutate the overlay update.
    result["added"]["nested"].append(3)
    assert update == update_snapshot


def test_merge_replaces_dict_with_scalar_and_scalar_with_dict():
    assert apply_overlay.merge({"k": 1}, "plain") == "plain"
    assert apply_overlay.merge("plain", {"k": 1}) == {"k": 1}


def test_apply_updates_scalar_nested_and_filtered_tag_targets():
    spec = _sample_spec()
    overlay = {
        "overlay": "1.0.0",
        "actions": [
            {
                "target": "$.info",
                "update": {
                    "description": "Updated API description",
                    "contact": {"email": "new@example.com"},
                },
            },
            {
                "target": "$.tags[?(@.name=='Chat')]",
                "update": {"description": "Chat endpoints"},
            },
            {
                "target": "$.paths['/chat/completions'].post",
                "update": {"summary": "Create completion"},
            },
        ],
    }

    updated, unresolved = apply_overlay.apply(spec, overlay)

    assert unresolved == []
    assert updated["info"]["description"] == "Updated API description"
    assert updated["info"]["contact"] == {"name": "Team", "email": "new@example.com"}
    assert updated["tags"][0]["description"] == "Chat endpoints"
    assert updated["tags"][1]["description"] == ""
    assert updated["paths"]["/chat/completions"]["post"]["summary"] == "Create completion"


def test_apply_remove_action_deletes_key_from_parent_dict():
    spec = _sample_spec()
    overlay = {
        "overlay": "1.0.0",
        "actions": [
            {
                "target": "$.paths['/chat/completions'].post['x-legacy']",
                "remove": True,
            }
        ],
    }

    updated, unresolved = apply_overlay.apply(spec, overlay)

    assert unresolved == []
    assert "x-legacy" not in updated["paths"]["/chat/completions"]["post"]


def test_apply_remove_false_falls_through_to_update():
    spec = _sample_spec()
    overlay = {
        "overlay": "1.0.0",
        "actions": [
            {
                "target": "$.info",
                "remove": False,
                "update": {"description": "Kept and updated"},
            }
        ],
    }

    updated, unresolved = apply_overlay.apply(spec, overlay)

    assert unresolved == []
    assert updated["info"]["description"] == "Kept and updated"


def test_apply_missing_target_raises_value_error():
    spec = _sample_spec()
    overlay = {"overlay": "1.0.0", "actions": [{"update": {"description": "oops"}}]}

    with pytest.raises(ValueError, match="action 0: missing target"):
        apply_overlay.apply(spec, overlay)


def test_apply_unresolved_target_strict_vs_non_strict():
    spec = _sample_spec()
    overlay = {
        "overlay": "1.0.0",
        "actions": [
            {"target": "$.paths['/does-not-exist'].get", "update": {"summary": "x"}},
            {"target": "$.tags[?(@.name=='Missing')]", "update": {"description": "y"}},
        ],
    }

    with pytest.raises(ValueError, match="overlay targets matched nothing"):
        apply_overlay.apply(copy.deepcopy(spec), overlay, strict=True)

    updated, unresolved = apply_overlay.apply(copy.deepcopy(spec), overlay, strict=False)
    assert unresolved == [
        "$.paths['/does-not-exist'].get",
        "$.tags[?(@.name=='Missing')]",
    ]
    assert updated == spec


def test_apply_multiple_matches_updates_every_match():
    spec = _sample_spec()
    overlay = {
        "overlay": "1.0.0",
        "actions": [
            {"target": "$.tags[*]", "update": {"description": "Shared"}},
        ],
    }

    updated, unresolved = apply_overlay.apply(spec, overlay)

    assert unresolved == []
    assert [t["description"] for t in updated["tags"]] == ["Shared", "Shared"]


def test_main_applies_multiple_overlays_and_writes_output(tmp_path: Path, monkeypatch, capsys):
    spec_path = tmp_path / "spec.yaml"
    overlay_a = tmp_path / "a.yaml"
    overlay_b = tmp_path / "b.yaml"
    out_path = tmp_path / "out" / "resolved.yaml"

    spec_path.write_text(yaml.safe_dump(_sample_spec(), sort_keys=False), encoding="utf-8")
    overlay_a.write_text(
        yaml.safe_dump(
            {
                "overlay": "1.0.0",
                "actions": [{"target": "$.info", "update": {"description": "First"}}],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    overlay_b.write_text(
        yaml.safe_dump(
            {
                "overlay": "1.0.0",
                "actions": [
                    {
                        "target": "$.paths['/chat/completions'].post",
                        "update": {"summary": "Second"},
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        sys,
        "argv",
        ["apply_overlay.py", str(spec_path), str(overlay_a), str(overlay_b), "-o", str(out_path)],
    )
    rc = apply_overlay.main()

    assert rc == 0
    assert out_path.exists()
    resolved = yaml.safe_load(out_path.read_text(encoding="utf-8"))
    assert resolved["info"]["description"] == "First"
    assert resolved["paths"]["/chat/completions"]["post"]["summary"] == "Second"
    # Input spec file must remain untouched.
    original = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    assert original["info"]["description"] == ""
    captured = capsys.readouterr()
    assert f"wrote {out_path}" in captured.out


def test_main_rejects_non_1_0_0_overlay(tmp_path: Path, monkeypatch, capsys):
    spec_path = tmp_path / "spec.yaml"
    bad_overlay = tmp_path / "bad.yaml"
    out_path = tmp_path / "resolved.yaml"

    spec_path.write_text(yaml.safe_dump(_sample_spec(), sort_keys=False), encoding="utf-8")
    bad_overlay.write_text(
        yaml.safe_dump({"overlay": "0.9.0", "actions": []}, sort_keys=False),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        sys,
        "argv",
        ["apply_overlay.py", str(spec_path), str(bad_overlay), "-o", str(out_path)],
    )
    rc = apply_overlay.main()

    assert rc == 1
    assert not out_path.exists()
    assert "not an Overlay 1.0.0 document" in capsys.readouterr().err
