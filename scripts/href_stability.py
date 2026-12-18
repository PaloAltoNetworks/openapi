#!/usr/bin/env python3
"""Fail when a published docs URL disappears without a redirect.

`_project/hrefs.yaml` makes every operation's docs URL a recorded contract, and
the build stops when a derived href stops matching it. But it only stops the
*accidental* move. `build.py --apply-hrefs` adopts new URLs on purpose, and
dropping or merging an operation removes its href entirely. Either way the old
URL stops resolving, and nothing here noticed.

That is how PR #13 broke Portkey-AI/docs-core for three days: it merged
`POST /api-keys/{sub-type}` into the `/api-keys/{id}` path item, which moved
`post-api-keys-by-sub-type` to `post-api-keys-by-id`. Every check here passed,
and every pull request in docs-core failed until Portkey-AI/docs-core#1245.

So this compares `_project/hrefs.yaml` at the base revision with the working
tree. Every URL that was published and is not any more has to be listed in
`_project/redirects.yaml` with where it went. The redirect itself is served by
docs.json in docs-core; the failure message prints the entry to add there.

It also keeps `_project/redirects.yaml` honest on every run, base or not:

  - a source must not still be a live href, or the redirect hides a real page
  - a destination under /aigw/api-reference/ must be a live href
  - a source is listed once

Usage:
    scripts/href_stability.py                    check redirects.yaml only
    scripts/href_stability.py --base origin/main  also check URLs removed since
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import fastyaml as yaml  # libyaml-backed safe_load / safe_dump

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hrefs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REDIRECTS = ROOT / "_project" / "redirects.yaml"
HREFS_REL = "_project/hrefs.yaml"


def load_redirects(path: Path = REDIRECTS) -> list[dict]:
    if not path.exists():
        return []
    doc = yaml.safe_load(path.read_text()) or {}
    return list(doc.get("redirects") or [])


def hrefs_at(ref: str, *, cwd: Path = ROOT) -> dict[str, str] | None:
    """`_project/hrefs.yaml` at a revision, or None if it did not exist there."""
    proc = subprocess.run(
        ["git", "show", f"{ref}:{HREFS_REL}"],
        cwd=cwd, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        if "does not exist" in proc.stderr or "exists on disk, but not in" in proc.stderr:
            return None
        raise SystemExit(f"git show {ref}:{HREFS_REL} failed: {proc.stderr.strip()}")
    doc = yaml.safe_load(proc.stdout) or {}
    return dict(doc.get("hrefs") or {})


def check_redirects(live: set[str], redirects: list[dict]) -> list[str]:
    """Problems with redirects.yaml itself, against the live hrefs."""
    errors: list[str] = []
    seen: set[str] = set()
    for i, entry in enumerate(redirects):
        source = (entry or {}).get("source")
        destination = (entry or {}).get("destination")
        if not source or not destination:
            errors.append(f"redirects.yaml entry {i} needs both source and destination")
            continue
        if source in seen:
            errors.append(f"{source} is listed more than once in redirects.yaml")
        seen.add(source)
        if source in live:
            errors.append(
                f"{source} is still a live page, so redirecting it would hide it. "
                f"Remove the entry from redirects.yaml.")
        if destination.startswith(hrefs.PREFIX + "/") and destination not in live:
            errors.append(
                f"{source} redirects to {destination}, which is not a live page. "
                f"Point it at a current href from {HREFS_REL}.")
    return errors


def check_removed(base: dict[str, str], head: dict[str, str],
                  redirects: list[dict]) -> list[tuple[str, str]]:
    """Published URLs that went away with no redirect, as (url, operation)."""
    live = set(head.values())
    covered = {(r or {}).get("source") for r in redirects}
    return sorted(
        (url, op) for op, url in base.items()
        if url not in live and url not in covered
    )


def suggest(url: str, op: str, head: dict[str, str]) -> str | None:
    """The new URL of the same operation, if only its href moved."""
    return head.get(op)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", help="revision to compare _project/hrefs.yaml against")
    args = parser.parse_args(argv)

    head, _ = hrefs.load()
    live = set(head.values())
    redirects = load_redirects()

    errors = check_redirects(live, redirects)
    missing: list[tuple[str, str]] = []
    compared = False
    if args.base:
        base = hrefs_at(args.base)
        if base is None:
            print(f"  ok    no {HREFS_REL} at {args.base}, so nothing was published yet")
        else:
            missing = check_removed(base, head, redirects)
            compared = True

    if not errors and not missing:
        scope = f" and every URL published at {args.base} still resolves" if compared else ""
        print(f"  ok    {len(redirects)} redirect(s) in redirects.yaml are valid{scope}")
        return 0

    for e in errors:
        print(f"  FAIL  {e}")
    if missing:
        print(f"\n{len(missing)} published docs URL(s) would stop resolving:\n")
        entries = []
        for url, op in missing:
            dest = suggest(url, op, head)
            print(f"  {url}\n      was {op}"
                  + (f"; that operation is now at {dest}" if dest else "; that operation is gone"))
            entries.append({"source": url, "destination": dest or "<where readers should land>"})
        print(
            "\nOther repositories link to these. Add each one to _project/redirects.yaml"
            " with a `why`,\nand add the same redirect to `redirects` in docs.json in"
            " Portkey-AI/docs-core\nin the docs-core PR that syncs the navigation:\n")
        print(json.dumps(entries, indent=2))
    return 1


if __name__ == "__main__":
    sys.exit(main())
