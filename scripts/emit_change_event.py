#!/usr/bin/env python3
"""Build the `spec.changed` payload by diffing two revisions of the spec.

Classifies each operation's change so the KB can tell the interesting case from
the noise: `structure_changed` means the shape moved and any claim describing
its behaviour may now be stale. `prose_changed` means docs moved and the KB
probably already knows; `provenance_changed` means only the claims or digest
behind unchanged prose moved.

The shape includes every component the operation reaches through `$ref`, so a
change to a shared schema is reported on each operation that uses it. Comparing
operations as standalone dicts reported nothing for those -- and dropped their
oasdiff grades, because only reported operations carry grades.

Usage:
    scripts/emit_change_event.py --base HEAD~1 --head HEAD -o build/event.json
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import fastyaml as yaml  # libyaml-backed safe_load / safe_dump

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import HTTP_METHODS, strip_prose, written_prose  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def oasdiff_breaking(base_file: Path, head_file: Path) -> list[dict]:
    """Grade the structural changes with oasdiff.

    `structure_changed` is a boolean; this turns it into a reason. For the KB
    that is the difference between "something moved" and "a claim describing
    this behaviour is probably now false".

    Degrades to an empty list if oasdiff is absent, so the payload is still
    produced -- just ungraded.
    """
    if not shutil.which("oasdiff"):
        print("note: oasdiff not installed; changes will not be graded", file=sys.stderr)
        return []
    proc = subprocess.run(
        ["oasdiff", "breaking", str(base_file), str(head_file), "-f", "json"],
        capture_output=True, text=True,
    )
    # oasdiff exits non-zero when it finds breaking changes; that is data here,
    # not an error. Only an unparseable stdout is a failure.
    if not proc.stdout.strip():
        return []
    try:
        return json.loads(proc.stdout) or []
    except json.JSONDecodeError:
        print(f"note: could not parse oasdiff output: {proc.stderr[:200]}", file=sys.stderr)
        return []


def at_revision(rev: str, path: str):
    try:
        blob = subprocess.run(
            ["git", "show", f"{rev}:{path}"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout
    except subprocess.CalledProcessError:
        return None
    return yaml.safe_load(blob)


def index(spec):
    """{(method, path): operation}"""
    out = {}
    for path, item in (spec or {}).get("paths", {}).items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method in HTTP_METHODS and isinstance(op, dict):
                out[(method, path)] = op
    return out


# Not API structure. x-mint is the docs URL and `tags` the navigation group;
# both move on a tag rename, which is a documentation migration -- reporting it
# as `structure_changed` would tell the KB to re-review claims about behaviour
# that did not move. (Stripping x-mint alone did not do that: the renamed tag
# itself still counted as structure.) Provenance is compared separately.
NOT_STRUCTURE = ("x-mint", "tags", "x-airs-provenance")


def _component(spec, ref: str):
    node = spec
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _direct_refs(node, out: set[str]) -> set[str]:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/"):
            out.add(ref)
        for v in node.values():
            _direct_refs(v, out)
    elif isinstance(node, list):
        for v in node:
            _direct_refs(v, out)
    return out


class Shapes:
    """Structure-only shapes of one revision's operations, components included."""

    def __init__(self, spec):
        self.spec = spec or {}
        self._refs: dict[str, set[str]] = {}
        self._shape: dict[str, object] = {}

    def _component_shape(self, ref: str):
        if ref not in self._shape:
            node = copy.deepcopy(_component(self.spec, ref))
            strip_prose(node)
            self._shape[ref] = node
            self._refs[ref] = _direct_refs(node, set())
        return self._shape[ref]

    def reachable(self, op) -> list[str]:
        seen: set[str] = set()
        todo = list(_direct_refs(op, set()))
        while todo:
            ref = todo.pop()
            if ref in seen:
                continue
            seen.add(ref)
            self._component_shape(ref)
            todo.extend(self._refs[ref] - seen)
        return sorted(seen)

    def own(self, op) -> str:
        """The operation's own structure, without the components it reaches."""
        stripped = copy.deepcopy(op)
        for key in NOT_STRUCTURE:
            stripped.pop(key, None)
        strip_prose(stripped)
        return json.dumps(stripped, sort_keys=True)

    def of(self, op) -> str:
        """The operation with everything documentation-shaped removed.

        What remains is the machine-verifiable half -- the same prose
        definition build.py strips by -- plus the shapes of every component it
        reaches. If this changes, the API changed, and that is what the KB
        needs to hear about.
        """
        stripped = copy.deepcopy(op)
        for key in NOT_STRUCTURE:
            stripped.pop(key, None)
        strip_prose(stripped)
        components = {ref: self._component_shape(ref) for ref in self.reachable(op)}
        return json.dumps({"operation": stripped, "components": components},
                          sort_keys=True)


def shape_of(op, spec=None) -> str:
    return Shapes(spec).of(op)


def classify(before, after, base: Shapes | None = None,
             head: Shapes | None = None) -> str | None:
    """Precedence: structure, then the claims, then prose, then the digest.

    Grounded prose carries its digest inside x-airs-provenance, so comparing the
    whole provenance block before the prose reported every grounded prose edit
    as `provenance_changed`: `prose_changed` could only fire for ungrounded
    prose. The claims are what the KB cares about, so they still win; a digest
    that moved with its prose is part of the prose edit.
    """
    if before is None:
        return "added"
    if after is None:
        return "removed"
    base = base or Shapes(None)
    head = head or Shapes(None)
    if base.of(before) != head.of(after):
        return "structure_changed"
    prov_a = dict(before.get("x-airs-provenance") or {})
    prov_b = dict(after.get("x-airs-provenance") or {})
    digest_a, digest_b = prov_a.pop("text_digest", None), prov_b.pop("text_digest", None)
    if prov_a != prov_b:
        return "provenance_changed"
    if written_prose(before) != written_prose(after):
        return "prose_changed"
    if digest_a != digest_b:
        return "provenance_changed"
    return None


def _address_free(op):
    """The operation with its inline path parameters' names blanked. A path
    rename usually renames its template variables too -- PR #13 turned
    {sub-type} into {id} -- and that is part of the address, not the shape."""
    op = copy.deepcopy(op)
    for param in op.get("parameters") or []:
        if isinstance(param, dict) and param.get("in") == "path":
            param["name"] = ""
    return op


def pair_moves(before, after, base: Shapes, head: Shapes) -> dict:
    """{new key: old key} for operations that moved rather than came and went.

    Operations are keyed by (method, path), so a renamed path used to arrive as
    one `removed` and one `added`, and the KB could only drop the claims cited
    on the old one. Paired, in order of confidence:

    1. The same operationId on both sides. That is the operation's own name, so
       it is a move even if its shape changed too.
    2. Otherwise the same method and identical structure of the operation
       itself (path parameter names aside, shared components not compared),
       when exactly one removed and one added operation share it. Components
       are left out because a move often lands with a schema edit -- PR #13
       moved POST /api-keys/{sub-type} in the same commit that changed
       CreateApiKeyObject -- and `previous.structure_changed` reports that. Ambiguity is left
       as removed and added: a wrong pairing would move claims onto an
       operation they do not describe.
    """
    removed = [k for k in before if k not in after]
    added = [k for k in after if k not in before]
    moves: dict = {}

    old_by_id: dict[str, list] = {}
    for k in removed:
        if before[k].get("operationId"):
            old_by_id.setdefault(before[k]["operationId"], []).append(k)
    new_by_id: dict[str, list] = {}
    for k in added:
        if after[k].get("operationId"):
            new_by_id.setdefault(after[k]["operationId"], []).append(k)
    for op_id, olds in old_by_id.items():
        news = new_by_id.get(op_id, [])
        if len(olds) == 1 and len(news) == 1:
            moves[news[0]] = olds[0]

    paired_old = set(moves.values())
    old_by_shape: dict[tuple, list] = {}
    for k in removed:
        if k not in paired_old:
            old_by_shape.setdefault((k[0], base.own(_address_free(before[k]))), []).append(k)
    new_by_shape: dict[tuple, list] = {}
    for k in added:
        if k not in moves:
            new_by_shape.setdefault((k[0], head.own(_address_free(after[k]))), []).append(k)
    for shape, olds in old_by_shape.items():
        news = new_by_shape.get(shape, [])
        if len(olds) == 1 and len(news) == 1:
            moves[news[0]] = olds[0]
    return moves


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="HEAD~1")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--repository", default="PaloAltoNetworks/openapi")
    parser.add_argument("--ref", default="refs/heads/main")
    parser.add_argument("-o", "--out", type=Path, default=Path("build/spec-changed.json"))
    args = parser.parse_args()

    base_doc = at_revision(args.base, "openapi.yaml")
    head_doc = at_revision(args.head, "openapi.yaml")
    before = index(base_doc)
    after = index(head_doc)

    # Grade the diff. Keyed by (method, path) so it can be attached per
    # operation below.
    graded: dict[tuple[str, str], list[dict]] = {}
    if base_doc and head_doc:
        with tempfile.TemporaryDirectory() as tmp:
            base_file = Path(tmp) / "base.yaml"
            head_file = Path(tmp) / "head.yaml"
            base_file.write_text(yaml.safe_dump(base_doc, sort_keys=False))
            head_file.write_text(yaml.safe_dump(head_doc, sort_keys=False))
            for entry in oasdiff_breaking(base_file, head_file):
                key = (entry.get("operation", "").lower(), entry.get("path", ""))
                graded.setdefault(key, []).append(
                    {
                        "id": entry.get("id"),
                        "text": entry.get("text"),
                        "level": entry.get("level"),
                    }
                )

    base_shapes, head_shapes = Shapes(base_doc), Shapes(head_doc)
    moves = pair_moves(before, after, base_shapes, head_shapes)
    moved_from = set(moves.values())
    changes = []
    for key in sorted(set(before) | set(after)):
        if key in moved_from:
            continue  # reported once, under its new key
        method, path = key
        previous = None
        if key in moves:
            old = moves[key]
            change = "moved"
            previous = {
                "method": old[0],
                "path": old[1],
                "structure_changed": (base_shapes.of(_address_free(before[old]))
                                      != head_shapes.of(_address_free(after[key]))),
            }
        else:
            change = classify(before.get(key), after.get(key), base_shapes, head_shapes)
        # oasdiff saw a breaking change here; never let a classification gap
        # drop it from the payload or from breaking_change_count.
        if not change and graded.get(key):
            change = "structure_changed"
        if not change:
            continue
        op = after.get(key) or before.get(key)
        prov = op.get("x-airs-provenance") or {}
        breaking = graded.get(key, [])
        if key in moves:
            # oasdiff grades a move as the old path removed; keep that grade.
            breaking = graded.get(moves[key], []) + breaking
        entry = {
            "operation_id": op.get("operationId"),
            "method": method,
            "path": path,
            "change": change,
            "breaking": bool(breaking),
            "breaking_changes": breaking,
            "claims": [
                {"id": c.get("id"), "revision": c.get("revision")}
                for c in prov.get("claims") or []
            ],
            "text_digest": prov.get("text_digest") or None,
        }
        if previous:
            entry["previous"] = previous
        changes.append(entry)

    def sha(rev):
        try:
            return subprocess.run(
                ["git", "rev-parse", rev], cwd=ROOT,
                capture_output=True, text=True, check=True,
            ).stdout.strip()
        except subprocess.CalledProcessError:
            return None

    payload = {
        "event": "spec.changed",
        "emitted_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "spec": {
            "repository": args.repository,
            "ref": args.ref,
            "commit": sha(args.head),
            "previous_commit": sha(args.base),
        },
        "breaking_change_count": sum(len(c["breaking_changes"]) for c in changes),
        "operations": changes,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n")

    kinds: dict[str, int] = {}
    for c in changes:
        kinds[c["change"]] = kinds.get(c["change"], 0) + 1
    print(f"{len(changes)} changed operation(s) -> {args.out}")
    for kind, count in sorted(kinds.items()):
        print(f"    {kind:22} {count}")

    breaking = [c for c in changes if c["breaking"]]
    if breaking:
        print(f"\n{payload['breaking_change_count']} breaking change(s):")
        for c in breaking:
            for b in c["breaking_changes"]:
                print(f"    {c['method'].upper():6} {c['path']}")
                print(f"           {b['text']}  [{b['id']}]")

    ungrounded = sum(1 for c in changes if c["change"] == "structure_changed" and not c["claims"])
    if ungrounded:
        print(f"\nnote: {ungrounded} structurally changed operation(s) cite no claim,")
        print("so the KB cannot tell which of its claims this affects.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
