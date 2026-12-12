"""Cleanup: safe, exact-selection delete, archive and restore.

Safety invariants:
- Requires an exact path or id match — no glob/regex patterns.
- All deletions, archives and restores are logged to log.md.
- `wiki delete` moves inbox records to inbox/deleted/ and really removes
  pages; `wiki archive` (owner command, organize v2) moves a page to
  wiki/.archive/ or a record to inbox/archived/ instead — reversible via
  `wiki restore`. Agents supersede or withdraw instead of deleting.
"""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .search_index import index_removed
from .capture import log_append, wiki_root


class CleanupError(ValueError):
    pass


@dataclass
class DeleteResult:
    deleted_page: Optional[str] = None
    deleted_inbox: Optional[str] = None
    error: Optional[str] = None


@dataclass
class ArchiveResult:
    archived_page: Optional[str] = None
    archived_inbox: Optional[str] = None
    restored: Optional[str] = None
    error: Optional[str] = None


def _page_candidates(wiki: Path, page_spec: str) -> list[Path]:
    """Exact-match candidates for a page spec (no globs, no patterns)."""
    wiki_dir = wiki / "wiki"
    candidates: list[Path] = []
    spec = page_spec.strip()

    # Try as-is
    p = Path(spec)
    if not p.is_absolute():
        p = wiki / p
    if p.exists() and p.suffix == ".md":
        candidates.append(p)

    # Try under wiki/
    p2 = wiki / "wiki" / spec
    if p2.exists() and p2.suffix == ".md":
        candidates.append(p2)
    elif p2.with_suffix(".md").exists():
        candidates.append(p2.with_suffix(".md"))

    # Try as plain name under wiki/
    if "/" not in spec:
        for md in wiki_dir.rglob(f"{spec}.md"):
            candidates.append(md)
        for md in wiki_dir.rglob(spec):
            if md.suffix == ".md":
                candidates.append(md)

    # Deduplicate
    seen = set()
    unique: list[Path] = []
    for c in candidates:
        s = str(c.resolve())
        if s not in seen:
            seen.add(s)
            unique.append(c)
    return unique


def _page_title(target: Path) -> str:
    try:
        content = target.read_text()
    except OSError:
        return target.stem
    m = re.search(r"^title:\s*(.+)$", content, re.M)
    return m.group(1).strip() if m else target.stem


def _remove_index_lines(wiki: Path, target: Path, title: str) -> None:
    """Drop index.md lines referencing a page that left the wiki tree."""
    index_file = wiki / "index.md"
    if not index_file.exists():
        return
    wiki_dir = wiki / "wiki"
    target_rel = target.relative_to(wiki).as_posix()
    idx = index_file.read_text()
    patterns = [
        f"[[{target_rel}",
        f"[[{target.relative_to(wiki_dir).as_posix()}",
        f"[[wiki/{target.relative_to(wiki_dir).as_posix()}",
        f"|{title}]]",
    ]
    new_lines = []
    changed = False
    for line in idx.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("- [[") and any(p in stripped for p in patterns):
            changed = True
            continue
        new_lines.append(line)
    if changed:
        index_file.write_text("".join(new_lines))


def delete_page(wiki_path: Optional[Path] = None, page_spec: str = "") -> DeleteResult:
    """Delete an exact wiki page by path relative to wiki root.

    The page_spec must match an existing wiki page exactly.  Examples::

        wiki/claim/indexed-retrieval-wins.md
        claim/indexed-retrieval-wins.md
    """
    wiki = Path(wiki_path) if wiki_path else wiki_root()
    wiki_dir = wiki / "wiki"

    if not page_spec.strip():
        return DeleteResult(error="page_spec must be non-empty")

    # Resolve the page_spec to an actual file.
    unique = _page_candidates(wiki, page_spec)

    if not unique:
        return DeleteResult(error=f"no wiki page matches {page_spec!r}")

    if len(unique) > 1:
        paths = "\n  ".join(str(u.relative_to(wiki)) for u in unique)
        return DeleteResult(
            error=f"page_spec {page_spec!r} is ambiguous; matches:\n  {paths}"
        )

    target = unique[0]
    target_rel = target.relative_to(wiki).as_posix()
    title = _page_title(target)

    # Remove the file
    os.remove(target)
    index_removed(wiki, target_rel)
    _remove_index_lines(wiki, target, title)

    # Log
    date = datetime.now().strftime("%Y-%m-%d")
    log_append(wiki / "log.md", f"\n## [{date}] delete page | {title} ({target_rel})")

    return DeleteResult(deleted_page=target_rel)


def delete_inbox(
    wiki_path: Optional[Path] = None, inbox_spec: str = ""
) -> DeleteResult:
    """Delete (move to inbox/deleted/) an exact inbox record by id.

    The inbox_spec must match a filename under inbox/ exactly (with or
    without .json suffix).
    """
    wiki = Path(wiki_path) if wiki_path else wiki_root()
    inbox_dir = wiki / "inbox"
    deleted_dir = inbox_dir / "deleted"

    if not inbox_spec.strip():
        return DeleteResult(error="inbox_spec must be non-empty")

    spec = inbox_spec.strip().rstrip(".json")

    # Find exact match
    target = inbox_dir / f"{spec}.json"
    if not target.exists():
        # Check for partial match (warn but don't allow)
        matches = sorted(inbox_dir.glob(f"{spec}*.json"))
        if not matches:
            return DeleteResult(error=f"no inbox record matches {inbox_spec!r}")
        names = "\n  ".join(m.name for m in matches)
        if len(matches) == 1 and matches[0].stem == spec:
            target = matches[0]
        else:
            return DeleteResult(
                error=f"inbox_spec {inbox_spec!r} is not exact; matches:\n  {names}"
            )

    # Read record for logging
    try:
        record = json.loads(target.read_text())
    except (json.JSONDecodeError, OSError):
        record = {}

    record_id = record.get("id", target.stem)
    record_title = record.get("title", target.stem)

    # Move to deleted/
    deleted_dir.mkdir(parents=True, exist_ok=True)
    dest = deleted_dir / target.name
    n = 1
    while dest.exists():
        dest = deleted_dir / f"{n}-{target.name}"
        n += 1
    os.replace(target, dest)
    index_removed(wiki, f"inbox:{record_id}")

    # Log
    date = datetime.now().strftime("%Y-%m-%d")
    log_append(
        wiki / "log.md",
        f"\n## [{date}] delete inbox | {record_title} ({record_id})",
    )

    return DeleteResult(deleted_inbox=record_id)


# ---------------------------------------------------------------------------
# Archive and restore (organize v2, PR 8): owner-only, logged, reversible.
# `wiki delete` really removes; `wiki archive` moves the item out of the
# working tree (wiki/.archive/ for pages, inbox/archived/ for records) so
# search, organize and the graph no longer see it, and `wiki restore` puts
# it back. Agents supersede or withdraw instead of archiving.
# ---------------------------------------------------------------------------


def _move_keep_both(src: Path, dest: Path) -> Path:
    """Move src to dest; when dest exists, keep both via a numeric prefix."""
    n = 1
    while dest.exists():
        dest = dest.with_name(f"{n}-{dest.name}")
        n += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dest)
    return dest


def archive_page(wiki_path: Optional[Path] = None, page_spec: str = "") -> ArchiveResult:
    """Move a wiki page to wiki/.archive/<category>/<name>.md (owner command)."""
    wiki = Path(wiki_path) if wiki_path else wiki_root()
    if not page_spec.strip():
        return ArchiveResult(error="page_spec must be non-empty")

    unique = _page_candidates(wiki, page_spec)
    if not unique:
        return ArchiveResult(error=f"no wiki page matches {page_spec!r}")
    if len(unique) > 1:
        paths = "\n  ".join(str(u.relative_to(wiki)) for u in unique)
        return ArchiveResult(
            error=f"page_spec {page_spec!r} is ambiguous; matches:\n  {paths}"
        )

    target = unique[0]
    target_rel = target.relative_to(wiki).as_posix()
    title = _page_title(target)

    under = target_rel[5:] if target_rel.startswith("wiki/") else target_rel
    dest = _move_keep_both(target, wiki / ".archive" / under)
    index_removed(wiki, target_rel)
    _remove_index_lines(wiki, target, title)

    date = datetime.now().strftime("%Y-%m-%d")
    log_append(
        wiki / "log.md",
        f"\n## [{date}] archive page | {title} ({target_rel} -> "
        f"{dest.relative_to(wiki).as_posix()})",
    )
    return ArchiveResult(archived_page=target_rel)


def archive_inbox(
    wiki_path: Optional[Path] = None, inbox_spec: str = ""
) -> ArchiveResult:
    """Move an inbox record to inbox/archived/<id>.json (owner command)."""
    wiki = Path(wiki_path) if wiki_path else wiki_root()
    inbox_dir = wiki / "inbox"
    archived_dir = inbox_dir / "archived"

    if not inbox_spec.strip():
        return ArchiveResult(error="inbox_spec must be non-empty")

    spec = inbox_spec.strip()
    if spec.endswith(".json"):
        spec = spec[:-5]

    target = inbox_dir / f"{spec}.json"
    if not target.exists():
        matches = sorted(inbox_dir.glob(f"{spec}*.json"))
        if not matches:
            return ArchiveResult(error=f"no inbox record matches {inbox_spec!r}")
        names = "\n  ".join(m.name for m in matches)
        if len(matches) == 1 and matches[0].stem == spec:
            target = matches[0]
        else:
            return ArchiveResult(
                error=f"inbox_spec {inbox_spec!r} is not exact; matches:\n  {names}"
            )

    try:
        record = json.loads(target.read_text())
    except (json.JSONDecodeError, OSError):
        record = {}
    record_id = record.get("id", target.stem)
    record_title = record.get("title", target.stem)

    dest = _move_keep_both(target, archived_dir / target.name)
    index_removed(wiki, f"inbox:{record_id}")

    date = datetime.now().strftime("%Y-%m-%d")
    log_append(
        wiki / "log.md",
        f"\n## [{date}] archive inbox | {record_title} ({record_id} -> "
        f"{dest.relative_to(wiki).as_posix()})",
    )
    return ArchiveResult(archived_inbox=record_id)


def restore(wiki_path: Optional[Path] = None, spec: str = "") -> ArchiveResult:
    """Restore an archived page or inbox record to its original location.

    Specs: an inbox id (restores inbox/archived/<id>.json -> inbox/<id>.json)
    or a page path/stem (restores .archive/<category>/<name>.md ->
    wiki/<category>/<name>.md). A name that is taken on restore is kept via
    a numeric sibling, never overwritten.
    """
    wiki = Path(wiki_path) if wiki_path else wiki_root()
    if not spec.strip():
        return ArchiveResult(error="spec must be non-empty")
    s = spec.strip()
    date = datetime.now().strftime("%Y-%m-%d")

    # inbox record first: `restore rec-1` / `restore inbox:rec-1`
    rid = s
    if rid.startswith("inbox:"):
        rid = rid[len("inbox:"):]
    if rid.endswith(".json"):
        rid = rid[:-5]
    if rid and "/" not in rid:
        archived_dir = wiki / "inbox" / "archived"
        cand = archived_dir / f"{rid}.json"
        if cand.is_file():
            dest = _move_keep_both(cand, wiki / "inbox" / cand.name)
            try:
                from .search_index import get_index, index_inbox_file

                index = get_index(wiki)
                if index is not None:
                    index_inbox_file(index, dest, wiki)
            except Exception:
                pass
            log_append(
                wiki / "log.md",
                f"\n## [{date}] restore inbox | {rid} (-> "
                f"{dest.relative_to(wiki).as_posix()})",
            )
            return ArchiveResult(restored=dest.relative_to(wiki).as_posix())
        # fall through to page restore

    # page: .archive/<category>/<name>.md back to wiki/<category>/<name>.md
    base = s
    if base.endswith(".md"):
        base = base[:-3]
    if base.startswith(".archive/"):
        base = base[len(".archive/") :]
    if base.startswith("wiki/"):
        base = base[len("wiki/") :]
    if base.startswith("inbox:"):
        base = ""  # an inbox spec that matched nothing is an error, not a page
    if base:
        archived_dir = wiki / ".archive"
        cand = archived_dir / f"{base}.md"
        if "/" not in base and not cand.is_file():
            # bare stem: unique match anywhere under .archive
            matches = sorted(archived_dir.rglob(f"{base}.md"))
            if len(matches) > 1:
                paths = "\n  ".join(str(m.relative_to(wiki)) for m in matches)
                return ArchiveResult(
                    error=f"spec {spec!r} is ambiguous; matches:\n  {paths}"
                )
            cand = matches[0] if matches else cand
        if cand.is_file():
            # keep the archived layout: .archive/<category>/<name>.md comes
            # back as wiki/<category>/<name>.md — a bare stem must not drop
            # the category (an id-named page restored to wiki/<id>.md would
            # orphan it from its category)
            under = cand.relative_to(archived_dir).as_posix()
            dest = _move_keep_both(cand, wiki / "wiki" / under)
            try:
                from .search_index import get_index, index_page_file

                index = get_index(wiki)
                if index is not None:
                    index_page_file(index, dest, wiki)
            except Exception:
                pass
            log_append(
                wiki / "log.md",
                f"\n## [{date}] restore page | {dest.relative_to(wiki).as_posix()}",
            )
            return ArchiveResult(restored=dest.relative_to(wiki).as_posix())

    return ArchiveResult(error=f"no archived item matches {spec!r}")
