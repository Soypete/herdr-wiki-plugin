"""Advisory vocabulary audit: domain, range and unknown-term findings.

Read-only. The write boundary enforces that types and predicates exist, and
since 2026-12-15 also link ranges (haikei_wiki/link_targets.py: a ranged
predicate's target must resolve into range; `part_of` must resolve at all).
Domain stays advisory here, and this audit keeps reporting range findings on
records written before that change.

A target is resolved to an entity type when it is an `inbox:<id>` reference
or the exact (case-insensitive) title of a record. Everything else (issue
keys, repos, URLs, file paths) is counted as unresolved and never reported
as a range violation.
"""

import json
from collections import Counter
from pathlib import Path

from .vocabulary import Vocabulary

_INBOX_DIRS = ("inbox", "inbox/processed")


def _records(wiki_path: Path):
    for sub in _INBOX_DIRS:
        d = Path(wiki_path) / sub
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict):
                yield rec


def _links(rec: dict):
    for link in rec.get("links") or []:
        if isinstance(link, dict):
            yield str(link.get("predicate", "")), str(link.get("target", ""))
        else:  # legacy "predicate:target" string
            pred, _, target = str(link).partition(":")
            yield pred, target


def vocabulary_audit(wiki_path: Path, vocab: Vocabulary, examples: int = 0) -> dict:
    records = list(_records(wiki_path))
    by_id = {str(r.get("id")): r.get("entity_type") for r in records if r.get("id")}
    by_title = {
        str(r.get("title", "")).strip().lower(): r.get("entity_type")
        for r in records
        if r.get("title")
    }

    def resolve(target: str):
        if target.startswith("inbox:"):
            return by_id.get(target[len("inbox:") :])
        return by_title.get(target.strip().lower())

    findings = []
    links = unresolved = 0
    for rec in records:
        rid, etype = str(rec.get("id", "")), str(rec.get("entity_type", ""))
        if etype and etype not in vocab.entity_types:
            findings.append({"kind": "unknown_type", "record": rid, "detail": etype})
        for pred, target in _links(rec):
            links += 1
            if pred not in vocab.link_predicates:
                findings.append(
                    {"kind": "unknown_predicate", "record": rid, "detail": f"{pred}:{target}"}
                )
                continue
            why = vocab.domain_violation(etype, pred)
            if why:
                findings.append({"kind": "domain", "record": rid, "detail": why})
            target_type = resolve(target)
            if target_type is None:
                unresolved += 1
                continue
            why = vocab.range_violation(pred, target_type)
            if why:
                findings.append({"kind": "range", "record": rid, "detail": f"{why} ({target})"})
    counts = Counter(f["kind"] for f in findings)
    by_rule = Counter(
        (f["kind"], f["detail"].split(" (")[0]) for f in findings if f["kind"] in ("domain", "range")
    )
    return {
        "advisory": True,
        "records_scanned": len(records),
        "links_scanned": links,
        "unresolved_targets": unresolved,
        "counts": {k: counts.get(k, 0) for k in ("domain", "range", "unknown_predicate", "unknown_type")},
        "top_rules": [{"kind": k, "rule": r, "count": n} for (k, r), n in by_rule.most_common(10)],
        "findings": findings,
    }
