#!/usr/bin/env python3
"""scripts/build.py writes nothing unless every guard passes (OAS-42)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
COPY = ["openapi.yaml", "overlays", "_project", "tags-map.yaml", "VERSION", "API_VERSION",
        "CHANGELOG.md", "scripts", "docs-navigation.json", "build-report.txt"]
WATCHED = ["openapi.yaml", "overlays/docs-prose.yaml", "_project/hrefs.yaml",
           "docs-navigation.json", "build-report.txt"]


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    for name in COPY:
        src = REPO / name
        if src.is_dir():
            shutil.copytree(src, tmp_path / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, tmp_path / name)
    return tmp_path


def snapshot(root: Path) -> dict[str, bytes]:
    return {name: (root / name).read_bytes() for name in WATCHED}


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / "scripts" / "build.py"), *args],
                          cwd=root, capture_output=True, text=True)


def test_a_drop_that_fails_a_later_guard_writes_nothing(repo: Path):
    # POST /feedback is the only operation on its path, so dropping it leaves
    # planes.yaml classifying a path that is gone -- a guard that runs after
    # the overlay prune, which used to have rewritten the overlay already.
    drops = repo / "_project" / "drops.yaml"
    drops.write_text(drops.read_text().replace(
        "operations: []", "operations:\n  - POST /feedback"))
    before = snapshot(repo)
    proc = run(repo, "--apply-drops")
    assert proc.returncode != 0
    assert "planes.yaml" in proc.stdout + proc.stderr
    assert snapshot(repo) == before


def test_check_never_writes(repo: Path):
    # A new operation makes the build want to record a new href. --check must
    # report that, not do it.
    spec = repo / "openapi.yaml"
    spec.write_text(spec.read_text().replace(
        "  /feedback:\n",
        "  /feedback/new:\n    get:\n      tags:\n      - Feedback\n"
        "      responses:\n        '200':\n          description: ''\n"
        "  /feedback:\n", 1))
    planes = repo / "_project" / "planes.yaml"
    planes.write_text(planes.read_text().replace(
        '  "/feedback": inherited\n',
        '  "/feedback": inherited\n  "/feedback/new": inherited\n'))
    before = snapshot(repo)
    proc = run(repo, "--check")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert snapshot(repo) == before
