"""Session plan lifecycle (issue #22).

A wiki `plan` capture is a session-scoped execution plan. This module gives
each plan a lifecycle so a crashed or rate-limited session leaves recoverable
work instead of an orphan:

- **active** — being worked on now
- **completed** — all tasks landed; kept for the record
- **interrupted** — the session ended early (crash/rate limit); unfinished
  work listed in the body is recoverable
- **archived** — superseded or parked; out of the active view
- **expired** — the TTL ran out (registry plans only); takeover still lists
  it with its open tasks so a new session can extend and re-own it

Plans started with `wiki plan start` are registry plans: a serial id
(`P-0042`) in `<wiki>/plans/` plus a filed page under `wiki/plan/`. Legacy
plans are page-only (no `plan_id` frontmatter). Status lives in the page
frontmatter (`status:`, plus `interrupt_reason:` when interrupted);
`takeover` merges both kinds and lists any tasks still open. Nothing is
deleted; lifecycle writes touch only status fields.
"""

import json
from pathlib import Path

from .lifecycle import LifecycleError, _apply_status, parse_frontmatter
from .plan_registry import EXPIRED, PlanRegistry  # EXPIRED re-exported

ACTIVE = "active"
COMPLETED = "completed"
INTERRUPTED = "interrupted"
ARCHIVED = "archived"
LIFECYCLE = (ACTIVE, COMPLETED, INTERRUPTED, ARCHIVED, EXPIRED)


class PlanError(ValueError):
    pass


def _plan_dir(wiki_path: Path) -> Path:
    return Path(wiki_path) / "wiki" / "plan"


def plan_fields_status(fields: dict) -> str:
    """Lifecycle status from plan-page frontmatter; an unstamped plan is active.

    Pre-lifecycle plan pages (written before statuses existed) carry no
    `status:` frontmatter; `wiki plan status` has always treated those as
    active, so search and every other reader must agree.
    """
    return str(fields.get("status", "")).strip() or ACTIVE


def plan_page_status(page: Path) -> str:
    """Lifecycle status of a filed plan page; an unstamped plan is active."""
    try:
        fields, _, _ = parse_frontmatter(
            page.read_text(encoding="utf-8", errors="ignore")
        )
    except (OSError, ValueError):
        return ACTIVE
    return plan_fields_status(fields)


def plan_category_pages(wiki_path: Path) -> list[Path]:
    d = _plan_dir(wiki_path)
    if not d.exists():
        return []
    return sorted(p for p in d.glob("*.md") if p.is_file())


def _page_full_path(page: str | Path, wiki_path: Path) -> Path:
    p = Path(page)
    if p.is_absolute():
        return p
    name = page if str(page).endswith(".md") else f"{page}.md"
    return _plan_dir(wiki_path) / name


def set_status(
    page: str | Path,
    status: str,
    wiki_path: Path,
    reason: str | None = None,
) -> Path:
    """Set one plan lifecycle status in the page frontmatter."""
    if status not in LIFECYCLE:
        raise PlanError(f"bad plan status {status!r} (one of {', '.join(LIFECYCLE)})")
    p = _page_full_path(page, wiki_path)
    if not p.exists():
        raise PlanError(f"no such plan page: {page}")
    text = p.read_text(encoding="utf-8", errors="strict")
    fields, _, _ = parse_frontmatter(text)
    if fields.get("category") != "plan" and p.parent.name != "plan":
        raise PlanError(
            f"{page} is not a plan page (category {fields.get('category')!r})"
        )
    extra: dict[str, str] = {}
    if status == INTERRUPTED:
        if not reason:
            raise PlanError("interrupt requires a reason (crash, rate limit, ...)")
        extra["interrupt_reason"] = reason
    try:
        new_text = _apply_status(
            text,
            status=status,
            reason=reason if status in (COMPLETED, ARCHIVED) else None,
            extra=extra,
        )
    except LifecycleError as e:  # unparseable page
        raise PlanError(str(e)) from e
    p.write_text(new_text, encoding="utf-8")
    return p


def open_tasks(text: str) -> list[str]:
    """Unfinished `- [ ]` task lines from a plan body."""
    import re

    return [
        m.group(1).strip() for m in re.finditer(r"^\s*-\s*\[\s\]\s*(.+)$", text, re.M)
    ]


def _page_for_plan(wiki_path: Path, plan_id: str) -> Path | None:
    """The filed plan page carrying `plan_id: <id>` frontmatter, if any."""
    for p in plan_category_pages(wiki_path):
        try:
            fields, _, _ = parse_frontmatter(
                p.read_text(encoding="utf-8", errors="ignore")
            )
        except (OSError, ValueError):
            continue
        if fields.get("plan_id") == plan_id:
            return p
    return None


def _inbox_plan_tasks(wiki_path: Path, capture_id: str) -> list[str]:
    """Open tasks from a plan's capture when no page is filed yet."""
    if not capture_id:
        return []
    inbox_dir = Path(wiki_path) / "inbox"
    for path in (
        inbox_dir / f"{capture_id}.json",
        inbox_dir / "processed" / f"{capture_id}.json",
    ):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        content = str(record.get("content", ""))
        if content:
            return open_tasks(content)
    return []


def records_for_plan(wiki_path: Path, plan_id: str) -> list[dict]:
    """Captures linked `part_of` this plan: pending inbox + processed.

    Matching is by the record's `part_of` link target (the plan id), so a
    plan's own capture is never listed as its own record. Each entry:
    {ref, title, entity_type}. A processed record whose page was filed is
    listed by that page path (wiki/<type>/<capture-id>.md) — the ref the
    rest of the wiki uses — falling back to the inbox:processed ref for
    records organized before pages were filed by capture id.
    """
    out: list[dict] = []
    root = Path(wiki_path)
    inbox_dir = root / "inbox"
    for sub, ref_prefix in (
        (inbox_dir, "inbox"),
        (inbox_dir / "processed", "inbox:processed"),
    ):
        if not sub.is_dir():
            continue
        for path in sorted(sub.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(record, dict):
                continue
            if not any(
                l.get("predicate") == "part_of" and l.get("target") == plan_id
                for l in record.get("links", []) or []
            ):
                continue
            ref = f"{ref_prefix}:{path.stem}"
            if ref_prefix == "inbox:processed":
                etype = str(record.get("entity_type", "")).strip()
                page_rel = f"wiki/{etype}/{path.stem}.md" if etype else ""
                if page_rel and (root / page_rel).is_file():
                    ref = page_rel
            out.append(
                {
                    "ref": ref,
                    "title": str(record.get("title", "")),
                    "entity_type": str(record.get("entity_type", "")),
                }
            )
    return out


def sync_page_status(wiki_path: Path, rec) -> Path | None:
    """Patch a plan page's frontmatter to match a registry record.

    The page is found by its `plan_id` frontmatter (organize writes it when
    filing the plan capture). Writes status (with lazy expiry applied),
    plan_id, session, expires_at — and superseded_by/interrupt_reason when
    set. Returns the page path, or None when the plan has no filed page.
    """
    page = _page_for_plan(wiki_path, rec.plan_id)
    if page is None:
        return None
    try:
        text = page.read_text(encoding="utf-8", errors="strict")
    except OSError:
        return None
    extra = {
        "plan_id": rec.plan_id,
        "session": rec.session,
        "expires_at": rec.expires_at,
    }
    if rec.superseded_by:
        extra["superseded_by"] = rec.superseded_by
    if rec.interrupt_reason and rec.status == INTERRUPTED:
        extra["interrupt_reason"] = rec.interrupt_reason
    page.write_text(
        _apply_status(text, status=rec.effective_status(), extra=extra),
        encoding="utf-8",
    )
    return page


def takeover(wiki_path: Path) -> list[dict]:
    """Plans a new session can pick up: active/interrupted/expired with open
    tasks.

    Registry plans (serial ids) come first, then legacy page-only plans.
    Registry entries carry {page, plan_id, status, session, expires_at,
    title, interrupt_reason, open_tasks}; open tasks come from the filed
    page body when there is one, else from the plan's own inbox capture.
    Legacy entries keep {page, status, interrupt_reason, open_tasks}, with
    plan_id/session/expires_at promoted from the frontmatter when present.
    Completed and archived plans are omitted.
    """
    out: list[dict] = []
    now_alive = (ACTIVE, INTERRUPTED, EXPIRED)
    reg = PlanRegistry(wiki_path)
    linked_pages: set[str] = set()
    for rec in reg.all():
        status = rec.effective_status()
        if status not in now_alive:
            continue
        entry = {
            "page": "",
            "plan_id": rec.plan_id,
            "status": status,
            "session": rec.session,
            "expires_at": rec.expires_at,
            "title": rec.title,
            "interrupt_reason": rec.interrupt_reason,
            "open_tasks": [],
        }
        page = _page_for_plan(wiki_path, rec.plan_id)
        if page is not None:
            entry["page"] = page.name
            linked_pages.add(page.name)
            entry["open_tasks"] = open_tasks(
                page.read_text(encoding="utf-8", errors="ignore")
            )
        if not entry["open_tasks"]:
            entry["open_tasks"] = _inbox_plan_tasks(wiki_path, rec.capture_id)
        out.append(entry)
    for p in plan_category_pages(wiki_path):
        if p.name in linked_pages:
            continue
        try:
            fields, _, body = parse_frontmatter(
                p.read_text(encoding="utf-8", errors="ignore")
            )
        except (OSError, ValueError):
            continue
        status = plan_fields_status(fields)
        if status not in now_alive:
            continue
        out.append(
            {
                "page": p.name,
                "plan_id": str(fields.get("plan_id", "")) or "",
                "status": status,
                "session": str(fields.get("session", "")) or "",
                "expires_at": str(fields.get("expires_at", "")) or "",
                "title": str(fields.get("title", "")) or "",
                "interrupt_reason": fields.get("interrupt_reason", ""),
                "open_tasks": open_tasks(body),
            }
        )
    return out
