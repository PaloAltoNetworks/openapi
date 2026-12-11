#!/usr/bin/env python3
"""Unit tests for scripts/changelog.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import changelog  # noqa: E402


class ParseAndValidationTests(unittest.TestCase):
    def _write_repo(
        self,
        tmp: Path,
        *,
        version: str = "3.0.0\n",
        changelog_md: str = (
            "# Changelog\n\n"
            "## 3.0.0 · 4 December 2026\n\n"
            "Baseline release.\n\n"
            "- **Baseline.** Initial release.\n"
        ),
        spec_version: str = "3.0.0",
    ) -> tuple[Path, Path, Path]:
        v_path = tmp / "VERSION"
        c_path = tmp / "CHANGELOG.md"
        s_path = tmp / "openapi.yaml"
        v_path.write_text(version, encoding="utf-8")
        c_path.write_text(changelog_md, encoding="utf-8")
        s_path.write_text(
            f"openapi: 3.0.0\ninfo:\n  title: Test\n  version: {spec_version}\npaths: {{}}\n",
            encoding="utf-8",
        )
        return v_path, c_path, s_path

    def test_valid_files_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v, c, s = self._write_repo(Path(td))
            problems, releases, ver = changelog.validate_version_and_changelog(
                version_path=v, changelog_path=c, spec_path=s
            )
            self.assertEqual(problems, [])
            self.assertEqual(ver, "3.0.0")
            self.assertEqual(len(releases), 1)
            self.assertEqual(releases[0]["date"], "4 December 2026")

    def test_mismatched_top_changelog_heading_fails(self):
        with tempfile.TemporaryDirectory() as td:
            v, c, s = self._write_repo(Path(td), version="3.1.0\n", spec_version="3.1.0")
            problems, _, _ = changelog.validate_version_and_changelog(
                version_path=v, changelog_path=c, spec_path=s
            )
            self.assertTrue(any("top section" in p for p in problems), problems)

    def test_mismatched_spec_info_version_fails(self):
        with tempfile.TemporaryDirectory() as td:
            v, c, s = self._write_repo(Path(td), spec_version="2.9.0")
            problems, _, _ = changelog.validate_version_and_changelog(
                version_path=v, changelog_path=c, spec_path=s
            )
            self.assertTrue(any("info.version" in p for p in problems), problems)

    def test_bad_date_format_fails(self):
        with tempfile.TemporaryDirectory() as td:
            md = "# Changelog\n\n## 3.0.0 · 2026-12-04\n\n- ISO date is wrong.\n"
            v, c, s = self._write_repo(Path(td), changelog_md=md)
            problems, _, _ = changelog.validate_version_and_changelog(
                version_path=v, changelog_path=c, spec_path=s
            )
            self.assertTrue(any("date" in p for p in problems), problems)

    def test_out_of_order_releases_fail(self):
        with tempfile.TemporaryDirectory() as td:
            md = (
                "# Changelog\n\n"
                "## 3.0.0 · 4 December 2026\n\n- Older.\n\n"
                "## 3.1.0 · 5 December 2026\n\n- Newer listed below.\n"
            )
            v, c, s = self._write_repo(Path(td), changelog_md=md)
            problems, _, _ = changelog.validate_version_and_changelog(
                version_path=v, changelog_path=c, spec_path=s
            )
            self.assertTrue(any("newest first" in p for p in problems), problems)

    def test_empty_section_body_fails(self):
        with tempfile.TemporaryDirectory() as td:
            md = "# Changelog\n\n## 3.0.0 · 4 December 2026\n\n"
            v, c, s = self._write_repo(Path(td), changelog_md=md)
            problems, _, _ = changelog.validate_version_and_changelog(
                version_path=v, changelog_path=c, spec_path=s
            )
            self.assertTrue(any("empty" in p for p in problems), problems)

    def test_extract_notes_strips_v_prefix(self):
        with tempfile.TemporaryDirectory() as td:
            md = (
                "# Changelog\n\n"
                "## 3.1.0 · 11 December 2026\n\nAdded widget.\n\n- **Widget.** Works.\n\n"
                "## 3.0.0 · 4 December 2026\n\nBaseline.\n"
            )
            v, c, _ = self._write_repo(Path(td), version="3.1.0\n", changelog_md=md)
            notes = changelog.extract_notes("v3.1.0", version_path=v, changelog_path=c)
            self.assertIn("Added widget.", notes)
            self.assertNotIn("Baseline.", notes)

    def test_requires_version_bump_filtering(self):
        self.assertEqual(
            changelog.requires_version_bump([
                "_project/planes.yaml",
                "README.md",
                ".github/workflows/release.yml",
                "scripts/changelog.py",
                "tests/test_changelog.py",
            ]),
            [],
        )
        self.assertEqual(
            changelog.requires_version_bump([
                "README.md",
                "openapi.yaml",
                "overlays/docs-prose.yaml",
                "_project/servers.yaml",
            ]),
            ["openapi.yaml", "overlays/docs-prose.yaml"],
        )


class GitBumpCheckTests(unittest.TestCase):
    def _git(self, cwd: Path, *args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )

    def _init_repo(self, td: Path) -> None:
        self._git(td, "init", "-b", "main")
        self._git(td, "config", "user.email", "test@example.com")
        self._git(td, "config", "user.name", "Test")
        (td / "VERSION").write_text("3.0.0\n", encoding="utf-8")
        (td / "CHANGELOG.md").write_text(
            "# Changelog\n\n## 3.0.0 · 4 December 2026\n\nBaseline.\n",
            encoding="utf-8",
        )
        (td / "openapi.yaml").write_text(
            "openapi: 3.0.0\ninfo:\n  title: Test\n  version: 3.0.0\npaths: {}\n",
            encoding="utf-8",
        )
        (td / "README.md").write_text("hello\n", encoding="utf-8")
        (td / "_project").mkdir()
        (td / "_project" / "notes.md").write_text("notes\n", encoding="utf-8")
        self._git(td, "add", ".")
        self._git(td, "commit", "-m", "base")
        self._git(td, "checkout", "-b", "pr")

    def test_chore_only_change_passes_without_bump(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            self._init_repo(td)
            (td / "README.md").write_text("updated\n", encoding="utf-8")
            (td / "_project" / "notes.md").write_text("updated\n", encoding="utf-8")
            self._git(td, "add", ".")
            self._git(td, "commit", "-m", "chore")

            ok, msg = changelog.check_bumped(
                "main",
                cwd=td,
                version_path=td / "VERSION",
                changelog_path=td / "CHANGELOG.md",
                spec_path=td / "openapi.yaml",
            )
            self.assertTrue(ok, msg)

    def test_spec_change_without_bump_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            self._init_repo(td)
            (td / "openapi.yaml").write_text(
                "openapi: 3.0.0\ninfo:\n  title: Test\n  version: 3.0.0\npaths:\n  /ping: {}\n",
                encoding="utf-8",
            )
            self._git(td, "add", ".")
            self._git(td, "commit", "-m", "spec change")

            ok, msg = changelog.check_bumped(
                "main",
                cwd=td,
                version_path=td / "VERSION",
                changelog_path=td / "CHANGELOG.md",
                spec_path=td / "openapi.yaml",
            )
            self.assertFalse(ok, msg)
            self.assertIn("VERSION was not raised", msg)

    def test_spec_change_with_bump_and_changelog_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            self._init_repo(td)
            (td / "VERSION").write_text("3.1.0\n", encoding="utf-8")
            (td / "CHANGELOG.md").write_text(
                "# Changelog\n\n"
                "## 3.1.0 · 11 December 2026\n\n- Added `/ping`.\n\n"
                "## 3.0.0 · 4 December 2026\n\nBaseline.\n",
                encoding="utf-8",
            )
            (td / "openapi.yaml").write_text(
                "openapi: 3.0.0\ninfo:\n  title: Test\n  version: 3.1.0\npaths:\n  /ping: {}\n",
                encoding="utf-8",
            )
            self._git(td, "add", ".")
            self._git(td, "commit", "-m", "spec bump")

            ok, msg = changelog.check_bumped(
                "main",
                cwd=td,
                version_path=td / "VERSION",
                changelog_path=td / "CHANGELOG.md",
                spec_path=td / "openapi.yaml",
            )
            self.assertTrue(ok, msg)
            self.assertIn("3.0.0 -> 3.1.0", msg)


if __name__ == "__main__":
    unittest.main()
