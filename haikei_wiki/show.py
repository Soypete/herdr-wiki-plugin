"""`wiki show` — print a full page or inbox record.

Agents get whole pages through the CLI so they never have to read wiki files
with a file tool (which triggers external-directory permission prompts for
opencode workers in scratch worktrees).

Accepts:
- what `wiki search` prints (an absolute or wiki-relative page path,
  with or without the `.md` suffix, e.g. `wiki/decision/foo.md`,
  `decision/foo` or `wiki/decision/foo`)
- bare page-name shorthands (`foo`)
- inbox record ids (`inbox:<id>`, with or without `.json`)
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .capture import wiki_root
from .lifecycle import parse_frontmatter

_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
_LINK_BULLET_RE = re.compile(r"^-\s*(.+)$", re.M)


def _page_links(body: str) -> list[str]:
    """Wikilink targets, plus string links from the Links section.

    A string link is a `- predicate: target` bullet whose target is not a
    wikilink (a capture with malformed links); it is rendered as written so
    the reader can see what was captured.
    """
    links = _WIKILINK_RE.findall(body)
    seen = set(links)
    m = re.search(r"^##\s*Links\s*$", body, re.M)
    if m:
        section = body[m.end() :]
        nxt = re.search(r"^##\s", section, re.M)
        if nxt:
            section = section[: nxt.start()]
        for bullet in _LINK_BULLET_RE.findall(section):
            part = bullet.strip()
            if part and not _WIKILINK_RE.search(part) and part not in seen:
                links.append(part)
                seen.add(part)
    return links


class ShowError(ValueError):
    """The requested page or inbox record could not be resolved or read."""


@dataclass
class ShownPage:
    path: str
    title: str
    category: str
    created: str
    content: str
    links: list[str]

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "title": self.title,
            "category": self.category,
            "created": self.created,
            "content": self.content,
            "links": self.links,
        }


def resolve_page(spec: str, wiki_path: Path | None = None) -> Path:
    """Resolve a page spec to an existing wiki page file."""
    root = Path(wiki_path) if wiki_path else wiki_root()
    spec = spec.strip()
    if not spec:
        raise ShowError("empty page spec")

    candidates = []
    p = Path(spec)
    if p.is_absolute():
        candidates.append(p)
        if p.suffix != ".md":
            candidates.append(p.with_suffix(".md"))
    else:
        rel = spec[5:] if spec.startswith("wiki/") else spec
        # strip a redundant inner "wiki/" like "wiki/wiki/decision/foo.md"
        if rel.startswith("wiki/"):
            rel = rel[5:]
        base = rel[:-3] if rel.endswith(".md") else rel
        # "decision/foo" or "decision/foo/foo.md"
        candidates.append(root / "wiki" / f"{base}.md")
        candidates.append(root / f"{base}.md")
        # page name alone: look in every category
        if "/" not in base:
            if (root / "wiki").exists():
                candidates.extend((root / "wiki").glob(f"*/{base}.md"))

    for cand in candidates:
        if cand.is_file():
            return cand
    from .aliases import resolve_alias

    alias = resolve_alias(root, spec)
    if alias is not None:
        return alias
    raise ShowError(f"no such page: {spec}")


def _capture_page(root: Path, rid: str) -> Path | None:
    """A filed page whose capture_id is `rid`, by filename (no graph build)."""
    for base in (root / "wiki", root / ".archive"):
        if base.is_dir():
            for cand in sorted(base.glob(f"*/{rid}.md")):
                if cand.is_file():
                    return cand
    return None


def resolve_inbox(spec: str, wiki_path: Path | None = None) -> tuple[str, Path]:
    """Resolve an `inbox:<id>` spec to ``(location, path)``.

    Handoffs, PRs and prompts keep referring to records as `inbox:<id>`
    long after organize files them, so resolution goes: the pending
    record; the filed page carrying that capture_id (by filename, no
    graph build — covers superseded pages too); the processed record
    (everything filed before organize v2); the archived record; the
    archived page. Raises ShowError when nothing matches.
    """
    root = Path(wiki_path) if wiki_path else wiki_root()
    rid = spec[len("inbox:") :].strip() if spec.startswith("inbox:") else spec.strip()
    if rid.startswith("inbox/"):
        rid = rid[6:]
    rid = rid[:-5] if rid.endswith(".json") else rid
    if not rid:
        raise ShowError("empty inbox spec")
    pending = root / "inbox" / f"{rid}.json"
    if pending.is_file():
        return ("inbox", pending)
    page = _capture_page(root, rid)
    if page is not None:
        return ("page", page)
    processed = root / "inbox" / "processed" / f"{rid}.json"
    if processed.is_file():
        return ("processed", processed)
    archived = root / "inbox" / "archived" / f"{rid}.json"
    if archived.is_file():
        return ("archived-record", archived)
    raise ShowError(
        f"no such inbox record: inbox:{rid} (not pending, not filed with "
        "that capture id, not in inbox/processed/ or inbox/archived/)"
    )


def _show_page(page: Path, root: Path) -> ShownPage:
    try:
        text = page.read_text()
    except OSError as e:
        raise ShowError(f"unreadable page {page}: {e}") from e
    fields, _, body = parse_frontmatter(text)
    rel = page.relative_to(root).as_posix() if page.is_relative_to(root) else str(page)
    return ShownPage(
        path=rel,
        title=str(fields.get("title", page.stem)),
        category=str(
            fields.get("category", page.parent.name if page.parent != root else "")
        ),
        created=str(fields.get("created", "")),
        content=text,
        links=_page_links(body),
    )


def _show_record(record_path: Path, ref: str) -> ShownPage:
    try:
        record = json.loads(record_path.read_text())
    except (json.JSONDecodeError, OSError) as e:
        raise ShowError(f"unreadable inbox record {record_path.name}: {e}") from e
    links = []
    for l in record.get("links", []):
        if isinstance(l, dict):
            links.append(f"{l.get('predicate', '')}:{l.get('target', '')}")
        else:
            # a malformed string link (no predicate); show it as-is so the
            # agent can see what was captured instead of crashing on it
            links.append(str(l))
    return ShownPage(
        path=ref,
        title=str(record.get("title", "")),
        category=str(record.get("entity_type", "inbox")),
        created=str(record.get("created_at", "")),
        content=str(record.get("content", "")),
        links=links,
    )


def show_inbox(spec: str, wiki_path: Path | None = None) -> ShownPage:
    root = Path(wiki_path) if wiki_path else wiki_root()
    location, found = resolve_inbox(spec, root)
    if location in ("page", "archived-page"):
        return _show_page(found, root)
    if location == "processed":
        rid = found.stem
        return _show_record(found, f"inbox:processed:{rid}")
    if location == "archived-record":
        rid = found.stem
        return _show_record(found, f"inbox:archived:{rid}")
    return _show_record(found, f"inbox:{found.stem}")


def show(spec: str, wiki_path: Path | None = None) -> ShownPage:
    """Print-ready view of a page or inbox record (full content, no truncation)."""
    root = Path(wiki_path) if wiki_path else wiki_root()
    spec = spec.strip()
    if spec.startswith("inbox:") or not spec:
        return show_inbox(spec, root)
    page = resolve_page(spec, root)
    return _show_page(page, root)
