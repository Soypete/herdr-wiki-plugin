"""Slug aliases (organize v2, PR 8): old-style page names keep resolving.

Since organize names pages by capture id, a page's human slug no longer is
its filename. The alias map (`<wiki>/.aliases.json`) records
`wiki/<category>/<slug>.md -> wiki/<category>/<id>.md` the first time a
capture claims a slug, so references written the old way — wikilinks,
`wiki show <slug>`, graph targets — keep resolving. Rules:

- first come, first served: a slug never re-points at a newer page,
- a slug that is already a real page (a title collision with an older
  capture) never gets an alias — the old page owns its name,
- the map is advisory: resolution only ever follows an alias when no real
  page matches, and only when the target file exists.
"""

import json
from pathlib import Path


def alias_path(wiki: Path) -> Path:
    return wiki / ".aliases.json"


def load_aliases(wiki: Path) -> dict:
    try:
        data = json.loads(alias_path(wiki).read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def slug_rel(category: str, title: str) -> str:
    """The pre-L5 filename a title would have produced, wiki-relative."""
    from .organizer import _safe_title  # function-level: avoids the import cycle

    return f"wiki/{category}/{_safe_title(title)}.md"


def add_alias(wiki: Path, slug_rel: str, page_rel: str) -> bool:
    """Record slug_rel -> page_rel unless the slug is taken.

    A slug that is already a real page (title collision) keeps its owner;
    a slug already aliased keeps its first claim. Returns whether an alias
    was written.
    """
    if not slug_rel or slug_rel == page_rel:
        return False
    if (wiki / slug_rel).is_file():
        return False
    aliases = load_aliases(wiki)
    if aliases.get(slug_rel):
        return False
    aliases[slug_rel] = page_rel
    alias_path(wiki).write_text(
        json.dumps(aliases, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return True


def resolve_alias(wiki: Path, spec: str) -> Path | None:
    """Resolve a page spec through the alias map, or None.

    Only consulted after real-page resolution failed, and only when the
    alias target exists.
    """
    aliases = load_aliases(wiki)
    if not aliases:
        return None
    base = spec.strip()
    if not base or base.endswith("/"):
        return None
    if base.endswith(".md"):
        base = base[:-3]
    if base.startswith("wiki/"):
        base = base[len("wiki/") :]
    for key in (f"wiki/{base}.md", base):
        target = aliases.get(key)
        if target:
            page = wiki / target
            if page.is_file():
                return page
    if "/" in base:
        return None
    # bare slug: a stem match across any category
    for key, target in sorted(aliases.items()):
        if key.endswith(f"/{base}.md") and target:
            page = wiki / target
            if page.is_file():
                return page
    return None
