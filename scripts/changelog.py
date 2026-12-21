#!/usr/bin/env python3
"""The two version numbers, and the CHANGELOG.md they are released with.

Two things change here and they are versioned separately (OAS-40):

  API_VERSION   the API contract. Published as `info.version`, which is what
                Mintlify shows and SDK generators read. Engineering's. It moves
                only when the contract does, and a breaking change needs a major
                bump or a recorded acceptance (`contract`, below).
  VERSION       the document revision. Published as `info.x-document-revision`;
                the CHANGELOG.md headings, the `v<VERSION>` tags and the GitHub
                Releases follow it. Docs'. Any change to what is published
                raises it, prose included.

They used to be one number, so a prose edit bumped "the API version" and 86
breaking changes left it at 3.0.0.

Shared Watson + AI User Portal changelog format:
    ## X.Y.Z · D Month YYYY

Usage:
    python scripts/changelog.py check
    python scripts/changelog.py notes [version]
    python scripts/changelog.py bumped <base-ref>
    python scripts/changelog.py contract <base-ref> [--require-oasdiff]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fastyaml as yaml  # libyaml-backed safe_load / safe_dump

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
API_VERSION_FILE = ROOT / "API_VERSION"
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


# A CHANGELOG.md bullet that accepts a breaking change without a major bump:
#   - **Breaking (accepted):** why this is right and who agreed.
ACCEPTED_BREAKING_RE = re.compile(
    r"^[ \t]*[-*]?[ \t]*\**Breaking \(accepted\):?\**:?[ \t]*[^\s*:]", re.MULTILINE)


def read_api_version(api_version_path: Path = API_VERSION_FILE) -> str:
    return read_version(api_version_path)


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
    spec_info: dict | None = None,
    api_version_path: Path | None = None,
) -> tuple[list[str], list[dict[str, str]], str | None]:
    """Validate VERSION, API_VERSION, CHANGELOG.md, and openapi.yaml's info.

    info.version must be API_VERSION and info.x-document-revision must be
    VERSION. API_VERSION defaults to the file beside VERSION.

    Returns (problems, releases, version).
    """
    problems: list[str] = []
    version: str | None = None
    api_version: str | None = None
    api_version_path = api_version_path or version_path.parent / "API_VERSION"
    if not api_version_path.exists():
        problems.append(f"{api_version_path.name} does not exist")
    else:
        raw_api = api_version_path.read_text(encoding="utf-8").strip()
        if SEMVER_RE.match(raw_api):
            api_version = raw_api
        else:
            problems.append(f"{api_version_path.name} is {raw_api!r}; expected X.Y.Z")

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

    info = spec_info
    if info is None and spec_path is not None and spec_path.exists():
        doc = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        info = doc.get("info") if isinstance(doc, dict) else None
        info = info if isinstance(info, dict) else {}

    if info is not None:
        published_api = str(info.get("version", ""))
        published_rev = str(info.get("x-document-revision", ""))
        if api_version is not None and published_api != api_version:
            problems.append(
                f"openapi.yaml info.version is {published_api!r}, expected "
                f"{api_version!r} from API_VERSION (run scripts/build.py)"
            )
        if version is not None and published_rev != version:
            problems.append(
                f"openapi.yaml info.x-document-revision is {published_rev!r}, "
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


def oasdiff_breaking_errors(base_text: str, head_path: Path) -> list[dict] | None:
    """oasdiff's error-level (breaking) findings, or None if oasdiff is absent."""
    if not shutil.which("oasdiff"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        base_file = Path(tmp) / "base.yaml"
        base_file.write_text(base_text, encoding="utf-8")
        proc = subprocess.run(
            ["oasdiff", "breaking", str(base_file), str(head_path), "-f", "json"],
            capture_output=True, text=True,
        )
    # Non-zero is how oasdiff says it found something; only bad output is an error.
    try:
        found = json.loads(proc.stdout) if proc.stdout.strip() else []
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"could not parse oasdiff output: {proc.stderr[:300]}") from exc
    return [f for f in found or [] if f.get("level") == 3]


def check_contract(
    base_ref: str,
    *,
    cwd: Path = ROOT,
    api_version_path: Path = API_VERSION_FILE,
    changelog_path: Path = CHANGELOG_FILE,
    spec_path: Path = SPEC_FILE,
    require_oasdiff: bool = False,
    breaking: list[dict] | None = None,
) -> tuple[bool, str]:
    """A breaking change needs a major API_VERSION bump or a recorded acceptance.

    Breaking is oasdiff's error level. A breaking change is sometimes the right
    change -- this repository does not decide that -- so a major bump is not
    the only way through: a `Breaking (accepted): <reason>` bullet in the top
    CHANGELOG.md section records that it was decided, and by whom. What is no
    longer possible is a breaking change nobody noticed, which is how 86 of
    them reached 3.0.0.

    Also: API_VERSION never goes down. `breaking` is for tests; normally oasdiff
    is run against the base revision's openapi.yaml.
    """
    head_api = read_api_version(api_version_path)
    base_api_raw = git_file_at_ref(base_ref, api_version_path.name, cwd=cwd)
    base_api = base_api_raw.strip() if base_api_raw else None
    if base_api and SEMVER_RE.match(base_api) and parse_semver(head_api) < parse_semver(base_api):
        return False, f"API_VERSION went down: {base_api} -> {head_api}."

    if breaking is None:
        base_spec = git_file_at_ref(base_ref, SPEC_FILE.name, cwd=cwd)
        if base_spec is None:
            return True, f"No openapi.yaml on {base_ref}; nothing to compare."
        breaking = oasdiff_breaking_errors(base_spec, spec_path)
        if breaking is None:
            if require_oasdiff:
                return False, "oasdiff is not installed, and this check requires it."
            return True, "oasdiff is not installed; breaking changes were not checked."

    if not breaking:
        return True, "No breaking changes."

    listed = "\n".join(
        f"  - {b.get('operation', '').upper()} {b.get('path', '')}: {b.get('text', '')} [{b.get('id')}]"
        for b in breaking[:20]
    )
    if base_api is None:
        major_bumped = False
        how = f"API_VERSION is new at {head_api}"
    else:
        major_bumped = parse_semver(head_api)[0] > parse_semver(base_api)[0]
        how = f"API_VERSION {base_api} -> {head_api}"
    if major_bumped:
        return True, f"{len(breaking)} breaking change(s), major version raised ({how})."

    releases = parse_releases(changelog_path.read_text(encoding="utf-8"))
    top = releases[0]["body"] if releases else ""
    if ACCEPTED_BREAKING_RE.search(top):
        return True, (f"{len(breaking)} breaking change(s) accepted in the top "
                      f"CHANGELOG.md section ({how}).")
    return False, (
        f"{len(breaking)} breaking change(s), and the API major version was not "
        f"raised ({how}):\n{listed}\n"
        "Either raise the major version in API_VERSION and run scripts/build.py, "
        "or, if the break is deliberate, add a bullet to the top CHANGELOG.md "
        "section:\n  - **Breaking (accepted):** <why, and who agreed>"
    )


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

    contract_p = sub.add_parser(
        "contract",
        help="fail on a breaking change without a major API_VERSION bump or an acceptance",
    )
    contract_p.add_argument("base_ref", help="git ref to diff against (e.g. origin/main)")
    contract_p.add_argument("--require-oasdiff", action="store_true",
                            help="fail, rather than skip, when oasdiff is missing (CI)")

    args = parser.parse_args(argv)

    if args.cmd == "check":
        problems, releases, version = validate_version_and_changelog()
        if problems:
            print("Changelog check failed:", file=sys.stderr)
            for p in problems:
                print(f"  - {p}", file=sys.stderr)
            return 1
        print(
            f"Changelog check passed: VERSION {version}, API_VERSION "
            f"{read_api_version()}, {len(releases)} release(s) in CHANGELOG.md."
        )
        return 0

    if args.cmd == "notes":
        try:
            body = extract_notes(args.version)
        except (FileNotFoundError, ValueError, KeyError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        sys.stdout.write(f"API contract version: `{read_api_version()}`\n\n{body}\n")
        return 0

    if args.cmd == "contract":
        try:
            ok, message = check_contract(args.base_ref, require_oasdiff=args.require_oasdiff)
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(message, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if args.cmd == "bumped":
        ok, message = check_bumped(args.base_ref)
        stream = sys.stdout if ok else sys.stderr
        print(message, file=stream)
        return 0 if ok else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
