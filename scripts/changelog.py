#!/usr/bin/env python3
"""Validate VERSION, CHANGELOG.md, and openapi.yaml info.version consistency.

Shared Watson + AI User Portal changelog format:
    ## X.Y.Z · D Month YYYY

Usage:
    python scripts/changelog.py check
    python scripts/changelog.py notes [version]
    python scripts/changelog.py bumped <base-ref>
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import fastyaml as yaml  # libyaml-backed safe_load / safe_dump

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
CHANGELOG_FILE = ROOT / "CHANGELOG.md"
SPEC_FILE = ROOT / "openapi.yaml"

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
DATE_RE = re.compile(rf"^([1-9]|[12]\d|3[01]) ({'|'.join(MONTHS)}) \d{{4}}$")

# Paths whose changes require bumping VERSION and adding a CHANGELOG.md entry.
# Chores under _project/, README.md, .github/workflows/, scripts/, tests/, etc.
# do not require a spec release unless they also change a published spec/overlay
# artifact or tags-map.yaml. Generated files are not listed: docs-navigation.json,
# _project/hrefs.yaml and the planes/servers decisions only change the published
# document through openapi.yaml, which build.py --check keeps in step.
SPEC_FILES = (
    "openapi.yaml",
    "overlays/",
    "tags-map.yaml",
)

IGNORED_PREFIXES = (
    "_project/",
    ".github/",
)

IGNORED_FILES = {
    "README.md",
}


def parse_semver(version: str) -> tuple[int, int, int]:
    if not SEMVER_RE.match(version):
        raise ValueError(f"{version!r} is not a valid X.Y.Z semantic version")
    major, minor, patch = version.split(".")
    return int(major), int(minor), int(patch)


def is_newer(a: str, b: str) -> bool:
    return parse_semver(a) > parse_semver(b)


def read_version(version_path: Path = VERSION_FILE) -> str:
    if not version_path.exists():
        raise FileNotFoundError(f"missing {version_path}")
    raw = version_path.read_text(encoding="utf-8").strip()
    if not SEMVER_RE.match(raw):
        raise ValueError(
            f"{version_path.name} contains {raw!r}; expected semantic version X.Y.Z"
        )
    return raw


def parse_releases(markdown: str) -> list[dict[str, str]]:
    """Parse `## X.Y.Z · D Month YYYY` sections from CHANGELOG.md."""
    parts = re.split(r"^## ", markdown, flags=re.MULTILINE)
    releases: list[dict[str, str]] = []
    for section in parts[1:]:
        lines = section.split("\n")
        heading = lines[0].strip()
        body = "\n".join(lines[1:]).strip()
        if "·" in heading:
            version_part, date_part = [p.strip() for p in heading.split("·", 1)]
        else:
            version_part, date_part = heading, ""
        releases.append({
            "heading": heading,
            "version": version_part,
            "date": date_part,
            "body": body,
        })
    return releases


def requires_version_bump(changed_files: list[str]) -> list[str]:
    """Return the subset of changed files that require a VERSION + CHANGELOG bump."""
    triggered: list[str] = []
    for path in changed_files:
        norm = path.strip().lstrip("./")
        if not norm:
            continue
        if norm in IGNORED_FILES or any(norm.startswith(p) for p in IGNORED_PREFIXES):
            continue
        for spec_path in SPEC_FILES:
            if spec_path.endswith("/"):
                if norm.startswith(spec_path):
                    triggered.append(norm)
                    break
            elif norm == spec_path:
                triggered.append(norm)
                break
    return triggered


def validate_version_and_changelog(
    *,
    version_path: Path = VERSION_FILE,
    changelog_path: Path = CHANGELOG_FILE,
    spec_path: Path | None = SPEC_FILE,
    spec_version: str | None = None,
) -> tuple[list[str], list[dict[str, str]], str | None]:
    """Validate VERSION, CHANGELOG.md, and optional openapi.yaml info.version.

    Returns (problems, releases, version).
    """
    problems: list[str] = []
    version: str | None = None

    if not version_path.exists():
        problems.append(f"{version_path.name} does not exist")
    else:
        raw = version_path.read_text(encoding="utf-8").strip()
        if not SEMVER_RE.match(raw):
            problems.append(
                f"{version_path.name} is {raw!r}; expected semantic version like 3.0.0"
            )
        else:
            version = raw

    if not changelog_path.exists():
        problems.append(f"{changelog_path.name} does not exist")
        return problems, [], version

    releases = parse_releases(changelog_path.read_text(encoding="utf-8"))
    if not releases:
        problems.append(f"{changelog_path.name} has no release sections")
        return problems, releases, version

    if version is not None and releases[0]["version"] != version:
        problems.append(
            f"VERSION is {version}, but the top section in {changelog_path.name} "
            f"is {releases[0]['version']!r}"
        )

    seen_versions: set[str] = set()
    for rel in releases:
        ver = rel["version"]
        if not SEMVER_RE.match(ver):
            problems.append(
                f'"## {rel["heading"]}" does not start with a version like 3.0.0'
            )
        elif ver in seen_versions:
            problems.append(f"duplicate release section for {ver}")
        else:
            seen_versions.add(ver)

        if not DATE_RE.match(rel["date"]):
            problems.append(
                f'{ver}: date "{rel["date"]}" should look like "4 December 2026" '
                f'in "## X.Y.Z · D Month YYYY"'
            )
        if not rel["body"]:
            problems.append(f"{ver}: release section body is empty")

    for i in range(1, len(releases)):
        prev_v = releases[i - 1]["version"]
        curr_v = releases[i]["version"]
        if SEMVER_RE.match(prev_v) and SEMVER_RE.match(curr_v):
            if not is_newer(prev_v, curr_v):
                problems.append(
                    f"{prev_v} is listed above {curr_v}; releases must be newest first"
                )

    resolved_spec_version = spec_version
    if resolved_spec_version is None and spec_path is not None and spec_path.exists():
        doc = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("info"), dict):
            resolved_spec_version = str(doc["info"].get("version", ""))
        else:
            resolved_spec_version = ""

    if version is not None and resolved_spec_version is not None:
        if resolved_spec_version != version:
            problems.append(
                f"openapi.yaml info.version is {resolved_spec_version!r}, "
                f"expected {version!r} from VERSION (run scripts/build.py)"
            )

    return problems, releases, version


def extract_notes(
    target_version: str | None = None,
    *,
    version_path: Path = VERSION_FILE,
    changelog_path: Path = CHANGELOG_FILE,
) -> str:
    want = (target_version or read_version(version_path)).lstrip("v")
    releases = parse_releases(changelog_path.read_text(encoding="utf-8"))
    for rel in releases:
        if rel["version"] == want:
            return rel["body"]
    raise KeyError(f"{changelog_path.name} has no section for {want}")


def git_changed_files(base_ref: str, *, cwd: Path = ROOT) -> list[str]:
    out = subprocess.check_output(
        ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
        cwd=cwd,
        text=True,
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def git_file_at_ref(ref: str, rel_path: str, *, cwd: Path = ROOT) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=cwd,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def check_bumped(
    base_ref: str,
    *,
    cwd: Path = ROOT,
    version_path: Path = VERSION_FILE,
    changelog_path: Path = CHANGELOG_FILE,
    spec_path: Path = SPEC_FILE,
) -> tuple[bool, str]:
    """Verify VERSION was bumped and CHANGELOG.md updated if spec/overlay files changed."""
    problems, _, current_version = validate_version_and_changelog(
        version_path=version_path,
        changelog_path=changelog_path,
        spec_path=spec_path,
    )
    if problems:
        formatted = "\n".join(f"  - {p}" for p in problems)
        return False, f"Version/changelog check failed:\n{formatted}"

    assert current_version is not None
    changed = git_changed_files(base_ref, cwd=cwd)
    triggered = requires_version_bump(changed)
    if not triggered:
        return True, "No spec/overlay files changed; version bump not required."

    base_version_raw = git_file_at_ref(base_ref, "VERSION", cwd=cwd)
    if base_version_raw is None:
        return True, (
            f"VERSION introduced at {current_version} (no VERSION on {base_ref})."
        )

    base_version = base_version_raw.strip()
    if not SEMVER_RE.match(base_version):
        return False, f"Base {base_ref}:VERSION is invalid ({base_version!r})."

    if not is_newer(current_version, base_version):
        files_list = ", ".join(triggered)
        return False, (
            f"Spec/overlay files changed ({files_list}), but VERSION was not raised "
            f"above {base_version} (currently {current_version}).\n"
            f"Bump VERSION, run `python scripts/build.py` to sync openapi.yaml "
            f"info.version, and add a `## <version> · <D Month YYYY>` section at "
            f"the top of CHANGELOG.md."
        )

    if "CHANGELOG.md" not in changed:
        return False, (
            f"VERSION was raised ({base_version} -> {current_version}), "
            f"but CHANGELOG.md was not updated."
        )

    return True, f"Version raised {base_version} -> {current_version} for: {', '.join(triggered)}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="validate VERSION, CHANGELOG.md, and openapi.yaml info.version")

    notes_p = sub.add_parser("notes", help="print release notes body for a version")
    notes_p.add_argument("version", nargs="?", help="version (defaults to VERSION)")

    bumped_p = sub.add_parser(
        "bumped",
        help="fail if spec/overlay files changed since <base_ref> without bumping VERSION",
    )
    bumped_p.add_argument("base_ref", help="git ref to diff against (e.g. origin/main)")

    args = parser.parse_args(argv)

    if args.cmd == "check":
        problems, releases, version = validate_version_and_changelog()
        if problems:
            print("Changelog check failed:", file=sys.stderr)
            for p in problems:
                print(f"  - {p}", file=sys.stderr)
            return 1
        print(
            f"Changelog check passed: VERSION {version}, "
            f"{len(releases)} release(s) in CHANGELOG.md."
        )
        return 0

    if args.cmd == "notes":
        try:
            body = extract_notes(args.version)
        except (FileNotFoundError, ValueError, KeyError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        sys.stdout.write(body + "\n")
        return 0

    if args.cmd == "bumped":
        ok, message = check_bumped(args.base_ref)
        stream = sys.stdout if ok else sys.stderr
        print(message, file=stream)
        return 0 if ok else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
