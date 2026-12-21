#!/usr/bin/env python3
"""Detect drift between the specification and the KB.

The specification is a second trusted source. It is authoritative in its own
domain and not subordinate to the KB, which has a specific consequence for this
script: **it never fixes anything.** Drift is a defect regardless of which
artifact moved, there is no authoritative side to fall back on, and conflicts
are resolved by maintainers -- never automatically, never last-write-wins. So
this reports and exits non-zero. The workflow that runs it opens an issue.

`x-airs-provenance.claims` is the join key. An operation with no claims is not
"fine", it is invisible to this check: nothing can tell that the KB moved and
the specification did not.

Usage:
    scripts/drift.py --manifest kb-manifest.json
    scripts/drift.py --manifest-url https://kb.example/claims.json
    scripts/drift.py --changed-claims payload.json   # a kb-claims-changed webhook
    scripts/drift.py --dry-run        # no KB: report grounding coverage only
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import fastyaml as yaml  # libyaml-backed safe_load / safe_dump

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import operations, prose_digest, written_prose  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "openapi.yaml"


def load_manifest(path: Path | None, url: str | None):
    """KB claim manifest: {"claims": {"<id>": {"revision": ..., "status": ...}}}"""
    if url:
        with urllib.request.urlopen(url, timeout=30) as fh:  # noqa: S310
            return json.load(fh)
    if path:
        return json.loads(path.read_text())
    return None


def load_changed_claims(path: Path | None) -> dict[str, dict]:
    """The claims a `kb-claims-changed` payload reports, as manifest entries.

    The webhook used to be validated and then thrown away: the run refetched
    the whole manifest and never looked at what the KB said had moved. The
    payload is now read. Its entries are newer than any manifest fetched in the
    same run, so they win, and with no manifest at all they are still enough to
    check every operation that cites one of them.
    """
    if not path:
        return {}
    payload = json.loads(path.read_text())
    return {
        c["id"]: {k: c.get(k) for k in ("revision", "status", "supersedes")}
        for c in payload.get("claims") or []
    }


def find_drift(spec, manifest: dict | None, changed: dict[str, dict]):
    """Findings and coverage for one revision of the published specification.

    One copy of provenance: openapi.yaml's. build.py resets it and reapplies
    the overlay on every run, and check.py fails if the two differ, so reading
    the overlay as well only gave this script two copies to reconcile -- which
    it did with different rules, the orphan check reading one and the rest
    reading both.
    """
    findings: list[dict] = []
    stats = {"operations": 0, "grounded": 0, "written": 0, "cite_changed": 0}

    def flag(kind: str, where: str, detail: str) -> None:
        findings.append({"kind": kind, "where": where, "detail": detail})

    full = (manifest or {}).get("claims", {})
    known = {**full, **changed}
    # A claim names what it replaced; the reverse is what a citing operation
    # needs, so a superseded citation can say where to go.
    superseded_by = {meta["supersedes"]: cid for cid, meta in known.items()
                     if meta.get("supersedes")}

    for path, method, op in operations(spec):
        stats["operations"] += 1
        where = f"{method.upper()} {path}"
        prov = op.get("x-airs-provenance") or {}
        claims = prov.get("claims") or []
        prose = written_prose(op)

        if prose:
            stats["written"] += 1
        if claims:
            stats["grounded"] += 1
        if any(c.get("id") in changed for c in claims):
            stats["cite_changed"] += 1

        # Prose exists but rests on nothing. The failure the split exists to stop.
        if prose and not claims:
            flag("ungrounded", where, "prose with no claim")
        # Prose was edited without re-grounding it.
        if prose and claims and prov.get("text_digest") != prose_digest(prose):
            flag("stale-digest", where, "text_digest does not match the prose it ships")

        for claim in claims:
            cid, cited = claim.get("id"), claim.get("revision")
            # Without a revision, the KB moving is invisible: revision-drift
            # needs both sides.
            if not cited:
                flag("unpinned-claim", where,
                     f"cites {cid} with no revision, so drift on it cannot be seen")
            if cid not in known:
                # A payload lists only what moved, so absence from it says
                # nothing; only a full manifest makes a claim unknown.
                if manifest is not None:
                    flag("unknown-claim", where, f"cites {cid}, absent from the KB manifest")
                continue
            kb = known[cid]
            if kb.get("status") != "accepted":
                detail = f"cites {cid}, which the KB now reports as {kb.get('status')}"
                if cid in superseded_by:
                    successor = superseded_by[cid]
                    rev = known[successor].get("revision")
                    detail += f"; superseded by {successor}" + (f" at {rev}" if rev else "")
                flag("unaccepted-claim", where, detail)
            if cited and kb.get("revision") and cited != kb["revision"]:
                flag("revision-drift", where,
                     f"cites {cid} at {cited}; the KB is at {kb['revision']}")

    # Claims the KB holds that nothing in the specification cites. Not a defect
    # on its own -- most claims are not about the API -- so it is reported only
    # when the KB marks a claim as belonging to the spec's domain, and only
    # against a full manifest.
    if manifest:
        cited_ids = {
            c.get("id")
            for _, _, op in operations(spec)
            for c in (op.get("x-airs-provenance") or {}).get("claims") or []
        }
        for cid, meta in full.items():
            if meta.get("domain") == "api" and cid not in cited_ids:
                flag("orphan-claim", cid,
                     "KB marks this claim as API-domain, but no operation cites it")

    return findings, stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--manifest-url")
    parser.add_argument("--changed-claims", type=Path,
                        help="a kb-claims-changed payload; its claims override the manifest")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", type=Path, help="write the findings as JSON")
    args = parser.parse_args()

    spec = yaml.safe_load(SPEC.read_text())
    manifest = load_manifest(args.manifest, args.manifest_url)
    changed = load_changed_claims(args.changed_claims)
    findings, stats = find_drift(spec, manifest, changed)

    # --- report -----------------------------------------------------------
    print(f"operations              {stats['operations']}")
    print(f"with a claim reference  {stats['grounded']}")
    print(f"with written prose      {stats['written']}")
    print(f"KB manifest             "
          f"{'not supplied' if manifest is None else 'loaded'}")
    if args.changed_claims:
        print(f"changed claims          {len(changed)} from the payload, cited by "
              f"{stats['cite_changed']} operation(s)")
    print()

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(findings, indent=2) + "\n")

    if not findings:
        if manifest is None and not changed and not args.dry_run:
            print("no KB manifest: nothing to compare against")
            return 0
        print("no drift detected")
        return 0

    by_kind: dict[str, list[dict]] = {}
    for f in findings:
        by_kind.setdefault(f["kind"], []).append(f)

    for kind, items in sorted(by_kind.items()):
        print(f"{kind} ({len(items)})")
        for item in items[:20]:
            print(f"    {item['where']}: {item['detail']}")
        if len(items) > 20:
            print(f"    ... and {len(items) - 20} more")
        print()

    print(f"{len(findings)} finding(s). Drift is a defect on whichever side moved;")
    print("resolve it by maintainer decision, not by regenerating either artifact.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
