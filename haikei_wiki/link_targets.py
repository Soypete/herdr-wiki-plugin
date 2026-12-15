"""Resolve a link target to its entity type at the write boundary.

Capture-time range enforcement (2026-12-15: `part_of` accepted claim capture
ids and handoff page paths): a link whose predicate carries a `range` axiom
must resolve to a record or page whose entity type is inside the range. That
needs the type of the *target*, which vocabulary.py deliberately does not
know — it is pure config. This module does the targeted lookups:

- `P-NNNN`: the plan registry record, else a filed plan page carrying that
  `plan_id` frontmatter,
- `inbox:<id>`, `inbox:processed:<id>` or a bare capture id: the pending
  (then processed) record's entity type,
- a page path (`wiki/<cat>/<x>.md`, `<cat>/<x>.md`, with or without `.md`):
  the page's frontmatter `category`, else its directory name,
- anything else through the slug-alias map (organize v2) — a bare token can
  still name an older page.

Resolution is deliberately cheap: only ever targeted reads (one registry
record, one or two inbox files, one page), never a graph build or a full
scan. It mirrors what `graph.resolve_ref` accepts, minus wiki-wide stem
matching — a reference the write boundary cannot resolve cheaply does not
resolve.

Two enforcement levels in `check_ranges`:

- every ranged predicate: a target that *resolves* must be inside the range
  (this is what let claim capture ids slip through under `part_of`),
- `part_of` alone: the target must resolve, period. Its target namespace is
  closed — a plan id, a plan page, or the capture id of a plan — so an
  unresolvable `part_of` is an error, while other ranged predicates keep
  accepting out-of-wiki targets (the advisory audit reports those).
"""

import json
import re
from pathlib import Path

from .aliases import resolve_alias
from .plan_registry import PLAN_ID_RE, PlanRegistry
from .vocabulary import NEVER_FATAL_PREDICATE, Vocabulary, VocabularyViolation

# A capture id: YYYYMMDDTHHMMSSffffff-hex8 (capture.py's id format).
CAPTURE_ID_RE = re.compile(r"^\d{8}T\d{12}-[0-9a-f]{8}$")

_FM_CATEGORY_RE = re.compile(r"^category:\s*(.+)$", re.M)


def resolve_target_type(wiki_path: Path, target: str) -> str | None:
    """The entity type a link target resolves to, or None.

    Pending inbox records count (a `part_of` to a plan captured seconds ago
    must keep working); filed pages, the plan registry and slug aliases do
    too. Unresolvable text — URLs, issue keys, free words — returns None.
    """
    root = Path(wiki_path)
    t = target.strip()
    if not t:
        return None

    # P-NNNN: registry record first, then a filed plan page by plan_id.
    if PLAN_ID_RE.match(t):
        if PlanRegistry(root).get(t) is not None:
            return "plan"
        return "plan" if _plan_page_with_id(root, t) else None

    # inbox:<id>, inbox:processed:<id>, or a bare capture id: the record's
    # entity type, pending first, then processed.
    rid = t
    if rid.startswith("inbox:"):
        rid = rid[len("inbox:"):]
    if rid.startswith("processed:"):
        rid = rid[len("processed:"):]
    if rid != t or CAPTURE_ID_RE.match(rid):
        etype = _record_type(root, rid)
        if etype is not None:
            return etype
        if rid != t:
            return None  # an inbox: ref that names no record

    # Page paths (with or without the wiki/ prefix and the .md suffix).
    etype = _page_type(root, t)
    if etype is not None:
        return etype

    # Last cheap resort: the slug-alias map (organize v2 renames pages by
    # capture id; old-slug references keep resolving through it).
    page = resolve_alias(root, t)
    if page is not None:
        return _category_of(page)
    return None


def check_ranges(wiki_path: Path, links, vocab: Vocabulary) -> None:
    """Reject captures whose ranged-predicate links point out of range.

    Generic over every predicate with a `range` axiom. A target that
    resolves must be of a type inside the range. For `part_of` the target
    must resolve at all: its namespace is closed (plan id, plan page, plan
    capture id), so anything unresolvable is an error. Other ranged
    predicates keep accepting out-of-wiki targets; the advisory
    `wiki audit --vocabulary` keeps reporting unresolvable ones.
    """
    for link in links or []:
        if not isinstance(link, dict):
            continue
        predicate = str(link.get("predicate", ""))
        axioms = vocab.axioms.get(predicate)
        if axioms is None or not axioms.range:
            continue
        target = str(link.get("target", "")).strip()
        resolved = resolve_target_type(wiki_path, target)
        if resolved is None:
            if predicate == NEVER_FATAL_PREDICATE:
                raise VocabularyViolation(
                    f"'{predicate}' target {target!r} does not resolve to a "
                    f"wiki record or page; a plan id (P-NNNN), a plan page "
                    f"path, or the capture id of a plan is required"
                )
            continue  # out-of-wiki target: advisory, the audit reports it
        why = vocab.range_violation(predicate, resolved)
        if why:
            raise VocabularyViolation(f"{why} (target {target!r})")


def _record_type(root: Path, record_id: str) -> str | None:
    for sub in ("inbox", "inbox/processed"):
        path = root / sub / f"{record_id}.json"
        if path.is_file():
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # a corrupt record does not block the next location
            if isinstance(record, dict):
                etype = str(record.get("entity_type", "")).strip()
                return etype or None
    return None


def _page_type(root: Path, ref: str) -> str | None:
    base = ref[:-3] if ref.endswith(".md") else ref
    cands: list[Path] = []
    if base.startswith("wiki/"):
        cands.append(root / f"{base}.md")
    if "/" in base:
        cands.append(root / "wiki" / f"{base}.md")
    for path in cands:
        if path.is_file():
            return _category_of(path)
    return None


def _plan_page_with_id(root: Path, plan_id: str) -> Path | None:
    from .plans import _page_for_plan  # function-level: keeps import order flat

    return _page_for_plan(root, plan_id)


def _category_of(page: Path) -> str | None:
    try:
        text = page.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    m = _FM_CATEGORY_RE.search(text)
    if m:
        return m.group(1).strip().strip('"') or None
    name = page.parent.name
    return None if name in ("", "wiki") else name
