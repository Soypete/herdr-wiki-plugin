"""Organize v2 (PR 8): id-named pages, aliases, provenance, link rewrite,
supersedes resolution, archive/restore, malformed-record quarantine.

Real-data cases from the owner's review: a title collision, a dead inbox
link, and supersede by id.
"""

import json
import re
from pathlib import Path

import pytest

from haikei_wiki.organizer import organize
from haikei_wiki.vocabulary import load_vocabulary

STARTER = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"


def seed_inbox(wiki: Path, record: dict) -> Path:
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    path = inbox / f"{record['id']}.json"
    path.write_text(json.dumps(record, indent=2))
    return path


def _isolate(tmp_path: Path, monkeypatch) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    import shutil

    shutil.copy(STARTER, cfg / "tbox.toml")
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    return wiki


def _write_page(wiki: Path, title: str, content: str, category: str) -> Path:
    """Hand-write a page the pre-L5 way (slug filename)."""
    slug = "".join(c if c.isalnum() or c in "- " else "_" for c in title)
    slug = slug.lower().replace(" ", "-")
    p = wiki / "wiki" / category / f"{slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"---\ntitle: {title}\ncategory: {category}\ncreated: 2026-12-11\n---\n\n{content}\n"
    )
    return p


def _organize(wiki: Path, tmp_path: Path):
    return organize(
        wiki_path=wiki, vocab=load_vocabulary(STARTER), lock_path=tmp_path / "lock"
    )


def _fields(page: Path) -> dict:
    from haikei_wiki.lifecycle import parse_frontmatter

    fields, _, _ = parse_frontmatter(page.read_text())
    return fields


# --- id-named pages -----------------------------------------------------------


def test_page_filename_is_capture_id(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "20261211T120000000000-abcdef01",
            "title": "Indexed retrieval wins",
            "entity_type": "claim",
            "content": "body",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    result = _organize(wiki, tmp_path)
    assert result.rejected == []
    page = wiki / "wiki" / "claim" / "20261211T120000000000-abcdef01.md"
    assert page.is_file()
    assert _fields(page)["title"] == "Indexed retrieval wins"
    assert _fields(page)["category"] == "claim"


def test_old_slug_pages_stay_and_still_resolve(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    # an old-style slug page, written the pre-L5 way
    old = _write_page(wiki, "old story", "body", "claim")
    assert old.is_file()
    # a new capture with a DIFFERENT title files under its id
    seed_inbox(
        wiki,
        {
            "id": "rec-new",
            "title": "new story",
            "entity_type": "claim",
            "content": "body",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    _organize(wiki, tmp_path)
    assert old.is_file()  # untouched
    assert (wiki / "wiki" / "claim" / "rec-new.md").is_file()
    from haikei_wiki.show import show

    assert show("claim/old-story", wiki).path == "wiki/claim/old-story.md"


def test_slug_alias_keeps_old_names_resolving(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-1",
            "title": "Graph search hop",
            "entity_type": "decision",
            "content": "body",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    _organize(wiki, tmp_path)
    page = wiki / "wiki" / "decision" / "rec-1.md"
    assert page.is_file()
    aliases = json.loads((wiki / ".aliases.json").read_text())
    assert aliases["wiki/decision/graph-search-hop.md"] == "wiki/decision/rec-1.md"
    # the slug resolves to the id page through show and the graph
    from haikei_wiki.show import show

    assert show("decision/graph-search-hop", wiki).path == "wiki/decision/rec-1.md"
    assert show("graph-search-hop", wiki).path == "wiki/decision/rec-1.md"
    from haikei_wiki.graph import build_graph, resolve_ref

    g = build_graph(wiki)
    assert resolve_ref(g, "wiki/decision/graph-search-hop.md") == "wiki/decision/rec-1.md"


def test_title_collision_old_slug_page_wins_its_name(tmp_path, monkeypatch):
    """Real-data case: a capture whose title slugifies to an existing page.

    The old page keeps the slug; the new capture files under its id; no
    alias is written for a slug that is already a page.
    """
    wiki = _isolate(tmp_path, monkeypatch)
    from haikei_wiki.adapter import LLMWikiAdapter  # noqa: F401

    slug_page = _write_page(wiki, "release notes", "old body", "handoff")
    seed_inbox(
        wiki,
        {
            "id": "rec-2",
            "title": "Release notes",
            "entity_type": "handoff",
            "content": "new body",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    _organize(wiki, tmp_path)
    assert slug_page.is_file()
    assert "old body" in slug_page.read_text()
    assert (wiki / "wiki" / "handoff" / "rec-2.md").is_file()
    aliases = (
        json.loads((wiki / ".aliases.json").read_text())
        if (wiki / ".aliases.json").exists()
        else {}
    )
    assert "wiki/handoff/release-notes.md" not in aliases
    # the second capture with the same title is a distinct page, searchable
    from haikei_wiki.search_index import score_document  # noqa: F401  (import guard)

    from haikei_wiki.show import show

    assert show("handoff/rec-2", wiki).title == "Release notes"


def test_alias_is_first_come(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-1",
            "title": "Same title",
            "entity_type": "claim",
            "content": "first",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    seed_inbox(
        wiki,
        {
            "id": "rec-2",
            "title": "Same title",
            "entity_type": "claim",
            "content": "second",
            "links": [],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    _organize(wiki, tmp_path)
    aliases = json.loads((wiki / ".aliases.json").read_text())
    assert aliases["wiki/claim/same-title.md"] == "wiki/claim/rec-1.md"
    assert (wiki / "wiki" / "claim" / "rec-1.md").is_file()
    assert (wiki / "wiki" / "claim" / "rec-2.md").is_file()


# --- provenance ---------------------------------------------------------------


def test_provenance_and_captured_at_in_frontmatter(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-1",
            "title": "With provenance",
            "entity_type": "claim",
            "content": "body",
            "links": [],
            "provenance": {"agent": "pi", "session": "upgrades", "workspace": "w"},
            "created_at": "2026-12-11T09:30:00",
        },
    )
    _organize(wiki, tmp_path)
    fields = _fields(wiki / "wiki" / "claim" / "rec-1.md")
    assert fields["capture_id"] == "rec-1"
    assert fields["captured_at"] == "2026-12-11T09:30:00"
    assert fields["agent"] == "pi"
    assert fields["session"] == "upgrades"


def test_provenance_omitted_when_record_has_none(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-1",
            "title": "Bare",
            "entity_type": "claim",
            "content": "body",
            "links": [],
            "created_at": "2026-12-11T09:30:00",
        },
    )
    _organize(wiki, tmp_path)
    fields = _fields(wiki / "wiki" / "claim" / "rec-1.md")
    assert fields["capture_id"] == "rec-1"
    assert fields["captured_at"] == "2026-12-11T09:30:00"
    assert "agent" not in fields
    assert "session" not in fields


# --- inbox: link rewrite ------------------------------------------------------


def _two_records(wiki: Path, links_a, links_b):
    seed_inbox(
        wiki,
        {
            "id": "rec-a",
            "title": "Record A",
            "entity_type": "claim",
            "content": "a",
            "links": links_a,
            "created_at": "2026-12-11T12:00:00",
        },
    )
    seed_inbox(
        wiki,
        {
            "id": "rec-b",
            "title": "Record B",
            "entity_type": "claim",
            "content": "b",
            "links": links_b,
            "created_at": "2026-12-11T12:00:01",
        },
    )


def test_inbox_link_targets_rewritten_both_orders(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _two_records(
        wiki,
        links_a=[{"predicate": "relates_to", "target": "inbox:rec-b"}],
        links_b=[{"predicate": "relates_to", "target": "inbox:rec-a"}],
    )
    _organize(wiki, tmp_path)
    text_a = (wiki / "wiki" / "claim" / "rec-a.md").read_text()
    text_b = (wiki / "wiki" / "claim" / "rec-b.md").read_text()
    assert "[[wiki/claim/rec-b.md]]" in text_a
    assert "[[wiki/claim/rec-a.md]]" in text_b
    assert "inbox:rec-" not in text_a and "inbox:rec-" not in text_b


def test_inbox_link_to_earlier_pass_rewritten(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-a",
            "title": "Record A",
            "entity_type": "claim",
            "content": "a",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    _organize(wiki, tmp_path)
    seed_inbox(
        wiki,
        {
            "id": "rec-b",
            "title": "Record B",
            "entity_type": "claim",
            "content": "b",
            "links": [{"predicate": "relates_to", "target": "inbox:rec-a"}],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    _organize(wiki, tmp_path)
    text_b = (wiki / "wiki" / "claim" / "rec-b.md").read_text()
    assert "[[wiki/claim/rec-a.md]]" in text_b


def test_dead_inbox_link_stays_and_pass_continues(tmp_path, monkeypatch):
    """Real-data case: a link to an inbox id that never files."""
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-b",
            "title": "Record B",
            "entity_type": "claim",
            "content": "b",
            "links": [{"predicate": "relates_to", "target": "inbox:rec-gone"}],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    result = _organize(wiki, tmp_path)
    assert len(result.organized) == 1
    assert result.rejected == []
    text_b = (wiki / "wiki" / "claim" / "rec-b.md").read_text()
    assert "[[inbox:rec-gone]]" in text_b


# --- supersedes ---------------------------------------------------------------


def test_supersedes_by_id_applies_status(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-a",
            "title": "Old way",
            "entity_type": "decision",
            "content": "a",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    _organize(wiki, tmp_path)
    seed_inbox(
        wiki,
        {
            "id": "rec-b",
            "title": "New way",
            "entity_type": "decision",
            "content": "b",
            "links": [{"predicate": "supersedes", "target": "inbox:rec-a"}],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    _organize(wiki, tmp_path)
    fields_a = _fields(wiki / "wiki" / "decision" / "rec-a.md")
    assert fields_a["status"] == "superseded"
    assert fields_a["superseded_by"] == "wiki/decision/rec-b.md"
    fields_b = _fields(wiki / "wiki" / "decision" / "rec-b.md")
    assert fields_b.get("status") != "superseded"


def test_supersedes_by_page_path(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-a",
            "title": "Old way",
            "entity_type": "decision",
            "content": "a",
            "links": [],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    _organize(wiki, tmp_path)
    seed_inbox(
        wiki,
        {
            "id": "rec-b",
            "title": "New way",
            "entity_type": "decision",
            "content": "b",
            "links": [
                {"predicate": "supersedes", "target": "wiki/decision/rec-a.md"}
            ],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    _organize(wiki, tmp_path)
    fields_a = _fields(wiki / "wiki" / "decision" / "rec-a.md")
    assert fields_a["status"] == "superseded"
    assert fields_a["superseded_by"] == "wiki/decision/rec-b.md"


def test_supersedes_pending_target_in_same_pass(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _two_records(
        wiki,
        links_a=[],
        links_b=[{"predicate": "supersedes", "target": "inbox:rec-a"}],
    )
    _organize(wiki, tmp_path)
    fields_a = _fields(wiki / "wiki" / "claim" / "rec-a.md")
    assert fields_a["status"] == "superseded"
    assert fields_a["superseded_by"] == "wiki/claim/rec-b.md"


def test_supersedes_unresolvable_target_logged_not_fatal(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-b",
            "title": "New way",
            "entity_type": "decision",
            "content": "b",
            "links": [{"predicate": "supersedes", "target": "inbox:rec-gone"}],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    result = _organize(wiki, tmp_path)
    assert len(result.organized) == 1
    log = (wiki / "log.md").read_text()
    assert "rec-gone" in log


# --- malformed records --------------------------------------------------------


def test_string_link_record_quarantined_not_fatal(tmp_path, monkeypatch):
    """A record whose links are bare strings is malformed: quarantined to
    inbox/rejected/ with a reason, and the pass continues."""
    wiki = _isolate(tmp_path, monkeypatch)
    seed_inbox(
        wiki,
        {
            "id": "rec-bad",
            "title": "Bad links",
            "entity_type": "claim",
            "content": "b",
            "links": ["relates_to: something"],
            "created_at": "2026-12-11T12:00:00",
        },
    )
    seed_inbox(
        wiki,
        {
            "id": "rec-ok",
            "title": "Good",
            "entity_type": "claim",
            "content": "ok",
            "links": [],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    result = _organize(wiki, tmp_path)
    assert [rel for _p, rel in result.organized] == ["wiki/claim/rec-ok.md"]
    assert len(result.rejected) == 1
    assert (wiki / "inbox" / "rejected" / "rec-bad.json").is_file()
    assert not (wiki / "wiki" / "claim" / "rec-bad.md").exists()


def test_unreadable_json_quarantined(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "broken.json").write_text("{not json")
    seed_inbox(
        wiki,
        {
            "id": "rec-ok",
            "title": "Good",
            "entity_type": "claim",
            "content": "ok",
            "links": [],
            "created_at": "2026-12-11T12:00:01",
        },
    )
    result = _organize(wiki, tmp_path)
    assert len(result.organized) == 1
    assert (wiki / "inbox" / "rejected" / "broken.json").is_file()


# --- show / audit -------------------------------------------------------------


def test_show_renders_string_links(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "rec-str.json").write_text(
        json.dumps(
            {
                "id": "rec-str",
                "title": "String links",
                "entity_type": "claim",
                "content": "body",
                "links": ["relates_to: wiki/claim/other.md"],
                "created_at": "2026-12-11T12:00:00",
            }
        )
    )
    from haikei_wiki.show import show

    page = show("inbox:rec-str", wiki)
    assert page.links == ["relates_to: wiki/claim/other.md"]
    # a filed page whose Links section has a string link renders too
    page_dir = wiki / "wiki" / "claim"
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "with-str-links.md").write_text(
        "---\ntitle: With str\ncategory: claim\ncreated: x\n---\n\n"
        "body\n\n## Links\n\n- relates_to: wiki/claim/other.md\n"
    )
    page = show("claim/with-str-links", wiki)
    assert "relates_to: wiki/claim/other.md" in page.links


def test_audit_finding_malformed_inbox_record(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (wiki / "log.md").write_text("# Wiki Log\n")
    (inbox / "broken.json").write_text("{not json")
    from haikei_wiki.audit import run_audit

    report = run_audit(wiki)
    checks = [f.check for f in report.findings]
    assert "malformed_inbox_record" in checks
    f = next(f for f in report.findings if f.check == "malformed_inbox_record")
    assert f.page == "inbox:broken"
    assert "invalid JSON" in f.evidence or "JSON" in f.evidence
