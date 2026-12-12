"""Archive and restore (organize v2, PR 8): owner-only cleanup commands.

`wiki archive` moves a page to `wiki/.archive/` or an inbox record to
`inbox/archived/` — logged and reversible. `wiki restore` moves an archived
item back to its original location. Unlike `wiki delete` (which really
removes), archive keeps the item out of search/organize without destroying
it; agents supersede/withdraw instead.
"""

import json
from pathlib import Path

import pytest

from haikei_wiki import cli


def _isolate(tmp_path: Path, monkeypatch) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    import shutil

    shutil.copy(
        Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml",
        cfg / "tbox.toml",
    )
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    return wiki


def _write_page(wiki: Path, cat: str, slug: str, body: str = "body") -> Path:
    p = wiki / "wiki" / cat / f"{slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntitle: {slug}\ncategory: {cat}\ncreated: 2026-12-11\n---\n\n{body}\n")
    (wiki / "index.md").write_text(
        (wiki / "index.md").read_text() if (wiki / "index.md").exists()
        else "# Index\n\n## claim\n\n- [[claim/x|x]]\n"
    )
    (wiki / "log.md").write_text("# Wiki Log\n\n## Chronological Record\n")
    return p


def test_archive_page_moves_to_hidden_dir(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "old-note")
    assert cli.main(["archive", "page", "wiki/claim/old-note.md"]) == 0
    assert not (wiki / "wiki" / "claim" / "old-note.md").exists()
    assert (wiki / ".archive" / "claim" / "old-note.md").is_file()
    log = (wiki / "log.md").read_text()
    assert "archive" in log and "old-note" in log


def test_archive_page_removes_index_entries(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "old-note")
    index = wiki / "index.md"
    index.write_text("# Index\n\n## claim\n\n- [[claim/old-note|old-note]]\n")
    assert cli.main(["archive", "page", "claim/old-note"]) == 0
    assert "old-note" not in index.read_text()


def test_archive_page_collides_keep_both(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "old-note")
    dest = wiki / ".archive" / "claim" / "old-note.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("previous archive\n")
    assert cli.main(["archive", "page", "wiki/claim/old-note.md"]) == 0
    assert dest.is_file() and "previous archive" in dest.read_text()
    assert (wiki / ".archive" / "claim" / "1-old-note.md").is_file()


def test_archive_page_ambiguous_spec_fails(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "dup")
    _write_page(wiki, "decision", "dup")
    assert cli.main(["archive", "page", "dup"]) == 1


def test_archive_page_no_match_fails(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["archive", "page", "wiki/claim/nope.md"]) == 1


def test_archive_inbox_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "rec-1.json").write_text(json.dumps({"id": "rec-1", "title": "t"}))
    assert cli.main(["archive", "inbox", "rec-1"]) == 0
    assert not (inbox / "rec-1.json").exists()
    assert (inbox / "archived" / "rec-1.json").is_file()


def test_archive_inbox_no_match_fails(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["archive", "inbox", "nope"]) == 1


def test_restore_page(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "old-note")
    assert cli.main(["archive", "page", "wiki/claim/old-note.md"]) == 0
    assert cli.main(["restore", "claim/old-note"]) == 0
    assert (wiki / "wiki" / "claim" / "old-note.md").is_file()
    assert not (wiki / ".archive" / "claim" / "old-note.md").exists()
    assert "restore" in (wiki / "log.md").read_text()


def test_restore_page_by_id_form(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "rec-9")
    assert cli.main(["archive", "page", "wiki/claim/rec-9.md"]) == 0
    # L5-era spec: the capture id / id-named page keeps resolving
    assert cli.main(["restore", "wiki/claim/rec-9.md"]) == 0
    assert (wiki / "wiki" / "claim" / "rec-9.md").is_file()


def test_restore_inbox_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "rec-1.json").write_text(json.dumps({"id": "rec-1", "title": "t"}))
    assert cli.main(["archive", "inbox", "rec-1"]) == 0
    assert cli.main(["restore", "rec-1"]) == 0
    assert (inbox / "rec-1.json").is_file()
    assert not (inbox / "archived" / "rec-1.json").exists()


def test_restore_no_match_fails(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["restore", "nope"]) == 1


def test_restore_collides_keeps_both(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "old-note")
    assert cli.main(["archive", "page", "wiki/claim/old-note.md"]) == 0
    # a new page now occupies the slug
    _write_page(wiki, "claim", "old-note", "new occupant")
    assert cli.main(["restore", "claim/old-note"]) == 0
    assert "new occupant" in (wiki / "wiki" / "claim" / "old-note.md").read_text()
    assert (wiki / "wiki" / "claim" / "1-old-note.md").is_file()


def test_archived_pages_invisible_to_show_and_graph(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_page(wiki, "claim", "old-note")
    assert cli.main(["archive", "page", "wiki/claim/old-note.md"]) == 0
    from haikei_wiki.show import ShowError, show

    with pytest.raises(ShowError):
        show("claim/old-note", wiki)
    from haikei_wiki.graph import build_graph, resolve_ref

    g = build_graph(wiki)
    assert resolve_ref(g, "wiki/claim/old-note.md") is None
