#!/usr/bin/env python3
"""Offline unit tests for scripts/href_stability.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import href_stability as hs  # noqa: E402

OLD = "/aigw/api-reference/api-keys/post-api-keys-by-sub-type"
NEW = "/aigw/api-reference/api-keys/post-api-keys-by-id"
LIST = "/aigw/api-reference/api-keys/get-api-keys"

BASE = {"POST /api-keys/{sub-type}": OLD, "GET /api-keys": LIST}
HEAD = {"POST /api-keys/{id}": NEW, "GET /api-keys": LIST}


def test_removed_url_without_redirect_fails():
    assert hs.check_removed(BASE, HEAD, []) == [(OLD, "POST /api-keys/{sub-type}")]


def test_removed_url_with_redirect_passes():
    assert hs.check_removed(BASE, HEAD, [{"source": OLD, "destination": NEW}]) == []


def test_unchanged_hrefs_pass():
    assert hs.check_removed(HEAD, HEAD, []) == []


def test_href_moved_for_same_operation_is_caught_and_suggested():
    base = {"GET /api-keys": "/aigw/api-reference/keys/list"}
    missing = hs.check_removed(base, HEAD, [])
    assert missing == [("/aigw/api-reference/keys/list", "GET /api-keys")]
    assert hs.suggest(*missing[0], HEAD) == LIST


def test_added_operation_needs_nothing():
    assert hs.check_removed({}, HEAD, []) == []


def test_redirect_from_live_page_is_rejected():
    errors = hs.check_redirects(set(HEAD.values()), [{"source": NEW, "destination": LIST}])
    assert any("still a live page" in e for e in errors)


def test_redirect_to_dead_reference_page_is_rejected():
    errors = hs.check_redirects(set(HEAD.values()), [{"source": OLD, "destination": OLD + "-x"}])
    assert any("not a live page" in e for e in errors)


def test_redirect_to_guide_page_is_accepted():
    errors = hs.check_redirects(
        set(HEAD.values()),
        [{"source": OLD, "destination": "/aigw/product/enterprise-offering/org-management/api-keys-authn-and-authz"}])
    assert errors == []


def test_duplicate_and_incomplete_entries_are_rejected():
    live = set(HEAD.values())
    dup = hs.check_redirects(live, [{"source": OLD, "destination": NEW}] * 2)
    assert any("more than once" in e for e in dup)
    assert hs.check_redirects(live, [{"source": OLD}])


def test_hrefs_at_reads_a_revision(tmp_path: Path):
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "README").write_text("x")
    git("add", "README")
    git("commit", "-qm", "no hrefs yet")
    assert hs.hrefs_at("HEAD", cwd=tmp_path) is None

    (tmp_path / "_project").mkdir()
    (tmp_path / "_project" / "hrefs.yaml").write_text(f"hrefs:\n  GET /api-keys: {LIST}\n")
    git("add", "_project/hrefs.yaml")
    git("commit", "-qm", "hrefs")
    assert hs.hrefs_at("HEAD", cwd=tmp_path) == {"GET /api-keys": LIST}


def test_repository_redirects_are_valid():
    head, _ = hs.hrefs.load()
    assert hs.check_redirects(set(head.values()), hs.load_redirects()) == []
