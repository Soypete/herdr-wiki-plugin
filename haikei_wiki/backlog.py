"""Backlog items (PR 7): the `backlog` entity type with a small lifecycle.

States: open -> picked_up -> done (or dropped). The state travels in the
capture record as `backlog_status` (never the record's own `status`, which
stays the inbox lifecycle: pending/organized/superseded/withdrawn) and lands
in the filed page's frontmatter `status:`, so `wiki search --status done`
and the audit read it like any other status.

An optional `for:` field names what the item is for (e.g. a plan id).

The lifecycle is written by explicit commands (`wiki backlog set`), mirroring
the lifecycle module's discipline: organize stamps the state it was captured
with, and only `backlog set` moves it afterwards.
"""

import json
import os
from pathlib import Path

from .capture import Capture, CaptureInbox
from .context import Provenance

BACKLOG_STATES = ("open", "picked_up", "done", "dropped")
DEFAULT_STATE = "open"


class BacklogError(ValueError):
    """A backlog command could not be applied (bad state, bad ref)."""


def add(
    wiki_path: Path | None,
    title: str,
    content: str,
    for_ref: str = "",
    provenance: Provenance | None = None,
    links: list[dict] | None = None,
) -> Path:
    """Capture a backlog item (type `backlog`, state open).

    `provenance` and `links` come from the caller (`wiki backlog add`
    resolves them exactly like `wiki capture`: herdr context and the
    session's plan); a bare `add()` call without them still works.
    """
    extra = {"backlog_status": DEFAULT_STATE}
    if for_ref:
        extra["for"] = for_ref
    capture = Capture(
        title=title,
        entity_type="backlog",
        content=content,
        links=list(links) if links else [],
        extra=extra,
        provenance=provenance or Provenance(),
    )
    from .vocabulary import load_vocabulary

    return CaptureInbox(wiki_path).write(capture, load_vocabulary())


def _page_items(wiki_path: Path) -> list[dict]:
    from .lifecycle import parse_frontmatter

    items = []
    d = wiki_path / "wiki" / "backlog"
    if d.is_dir():
        for page in sorted(d.glob("*.md")):
            fields, _, _ = parse_frontmatter(page.read_text(encoding="utf-8", errors="ignore"))
            items.append(
                {
                    "ref": page.relative_to(wiki_path).as_posix(),
                    "id": "",
                    "status": str(fields.get("status", "")).strip() or DEFAULT_STATE,
                    "for": str(fields.get("for", "")).strip(),
                    "title": str(fields.get("title", "")).strip() or page.stem,
                }
            )
    return items


def _record_items(wiki_path: Path) -> list[dict]:
    items = []
    inbox_dir = wiki_path / "inbox"
    if inbox_dir.is_dir():
        for path in sorted(inbox_dir.glob("*.json")):
            try:
                record = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError):
                continue
            if record.get("entity_type") != "backlog":
                continue
            items.append(
                {
                    "ref": f"inbox:{record.get('id', path.stem)}",
                    "id": str(record.get("id", path.stem)),
                    "status": str(record.get("backlog_status", "")).strip()
                    or DEFAULT_STATE,
                    "for": str(record.get("for", "")).strip(),
                    "title": str(record.get("title", "")).strip(),
                }
            )
    return items


def list_items(wiki_path: Path) -> list[dict]:
    """Backlog items: pending inbox records first, then filed pages."""
    wiki_path = Path(wiki_path)
    return _record_items(wiki_path) + _page_items(wiki_path)


def _set_record_state(path: Path, status: str) -> Path:
    record = json.loads(path.read_text())
    record["backlog_status"] = status
    payload = (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)
    return path


def set_status(wiki_path: Path | None, ref: str, status: str) -> Path:
    """Move a backlog item to `status`. Returns the written path.

    `ref` is a pending inbox id (`inbox:<id>` or the bare id) or a filed page
    path (`wiki/backlog/<slug>.md`; a page-relative form also resolves).
    """
    from .lifecycle import apply_lifecycle_status

    wiki_path = Path(wiki_path) if wiki_path else None
    if status not in BACKLOG_STATES:
        raise BacklogError(
            f"unknown backlog state '{status}' (known: {', '.join(BACKLOG_STATES)})"
        )
    root = wiki_path if wiki_path is not None else Path("")
    if not ref.strip():
        raise BacklogError("backlog set requires a ref (inbox:<id> or a page path)")

    # pending inbox record: inbox:<id>, bare id, or an absolute inbox path
    rid = ref[6:] if ref.startswith("inbox:") else ref
    if rid.endswith(".json"):
        rec_path = Path(rid) if Path(rid).is_absolute() else root / "inbox" / rid
        if rec_path.is_file():
            return _set_record_state(rec_path, status)
        raise BacklogError(f"no such backlog item: {ref}")
    if "/" not in rid:
        rec_path = root / "inbox" / f"{rid}.json"
        if wiki_path is not None and rec_path.is_file():
            return _set_record_state(rec_path, status)

    # filed page: absolute, wiki-root relative, or category-relative
    candidates = [Path(ref)]
    if not Path(ref).is_absolute():
        candidates += [root / ref, root / "wiki" / ref]
        if not ref.endswith(".md"):
            candidates += [root / f"{ref}.md", root / "wiki" / f"{ref}.md"]
    for cand in candidates:
        if cand.is_file() and cand.suffix == ".md":
            return apply_lifecycle_status(cand, status=status)

    raise BacklogError(f"no such backlog item: {ref}")
