"""`wiki show`: full page / inbox record retrieval through the CLI."""

import json
from pathlib import Path

import haikei_wiki.cli as cli

STARTER = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"


def _isolate(tmp_path, monkeypatch) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return wiki


def _make_page(
    wiki: Path, title: str = "draft-adr", body: str = "Body of the draft"
) -> Path:
    page = wiki / "wiki" / "decision" / f"{title}.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(
        f"---\ntitle: Draft ADR\ncategory: decision\ncreated: 2026-10-01T00:00:00\n---\n\n"
        f"{body}\nSee [[other-page]] for background.\n"
    )
    return page


def test_show_full_page_by_path(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _make_page(wiki)
    rc = cli.main(["show", "wiki/decision/draft-adr.md"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "title: Draft ADR" in out
    assert "Body of the draft" in out
    assert "[[other-page]]" in out


def test_show_accepts_shorthand_specs(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _make_page(wiki)
    for spec in ("decision/draft-adr", "draft-adr"):
        rc = cli.main(["show", spec])
        out = capsys.readouterr().out
        assert rc == 0
        assert "Body of the draft" in out


def test_show_json_includes_content_and_links(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _make_page(wiki)
    rc = cli.main(["show", "decision/draft-adr", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["title"] == "Draft ADR"
    assert data["category"] == "decision"
    assert data["created"] == "2026-10-01T00:00:00"
    assert "Body of the draft" in data["content"]
    assert data["links"] == ["other-page"]


def test_show_inbox_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir()
    record = {
        "id": "20261001T144448933485-abcd",
        "title": "handoff note",
        "entity_type": "handoff",
        "content": "full contract text",
        "links": [{"predicate": "relates_to", "target": "decision/api"}],
        "created_at": "2026-10-01T14:44:48",
    }
    (inbox / f"{record['id']}.json").write_text(json.dumps(record))
    rc = cli.main(["show", "inbox:20261001T144448933485-abcd"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "full contract text" in out

    rc = cli.main(["show", "inbox:20261001T144448933485-abcd", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["title"] == "handoff note"
    assert data["links"] == ["relates_to:decision/api"]


def test_show_missing_page_errors(tmp_path, monkeypatch, capsys):
    _isolate(tmp_path, monkeypatch)
    rc = cli.main(["show", "decision/nope"])
    err = capsys.readouterr().err
    assert rc == 2
    assert "no such page" in err


# --- organized capture ids keep resolving (PR 58 review fix 3) -----------------


def _processed_record(wiki: Path, rid: str, title: str = "handoff note") -> dict:
    record = {
        "id": rid,
        "title": title,
        "entity_type": "handoff",
        "content": "full contract text",
        "links": [],
        "created_at": "2026-10-01T14:44:48",
    }
    processed = wiki / "inbox" / "processed"
    processed.mkdir(parents=True, exist_ok=True)
    (processed / f"{rid}.json").write_text(json.dumps(record))
    return record


def _filed_page(wiki: Path, rid: str, body: str = "filed body", status=None) -> Path:
    page = wiki / "wiki" / "handoff" / f"{rid}.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    st = f"\nstatus: {status}" if status else ""
    page.write_text(
        f"---\ntitle: handoff note\ncategory: handoff\ncreated: 2026-10-01"
        f"\ncapture_id: {rid}{st}\n---\n\n{body}\n"
    )
    return page


def test_show_inbox_id_resolves_to_the_filed_page(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    rid = "20261001T144448933485-abcd"
    _filed_page(wiki, rid)
    rc = cli.main(["show", f"inbox:{rid}"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "filed body" in out
    assert "wiki/handoff/" in out  # says where it was found
    rc = cli.main(["show", f"inbox:{rid}", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["path"] == f"wiki/handoff/{rid}.md"


def test_show_inbox_id_falls_back_to_the_processed_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    rid = "20261001T144448933485-abcd"
    _processed_record(wiki, rid)  # filed before L5: no id-named page exists
    rc = cli.main(["show", f"inbox:{rid}"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "full contract text" in out
    rc = cli.main(["show", f"inbox:{rid}", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["path"] == f"inbox:processed:{rid}"


def test_show_inbox_id_still_prefers_the_pending_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    rid = "20261001T144448933485-abcd"
    (wiki / "inbox").mkdir()
    (wiki / "inbox" / f"{rid}.json").write_text(json.dumps({
        "id": rid, "title": "pending note", "entity_type": "handoff",
        "content": "pending text", "links": [],
        "created_at": "2026-10-01T14:44:48",
    }))
    _filed_page(wiki, rid)  # a stale page from an earlier organize
    rc = cli.main(["show", f"inbox:{rid}"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "pending text" in out


def test_show_inbox_id_covers_archived_record_and_superseded_page(
    tmp_path, monkeypatch, capsys
):
    wiki = _isolate(tmp_path, monkeypatch)
    rid = "20261001T144448933485-abcd"
    # archived record
    archived = wiki / "inbox" / "archived"
    archived.mkdir(parents=True)
    (archived / f"{rid}.json").write_text(json.dumps({
        "id": rid, "title": "archived note", "entity_type": "handoff",
        "content": "archived record text", "links": [],
        "created_at": "2026-10-01T14:44:48",
    }))
    rc = cli.main(["show", f"inbox:{rid}"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "archived record text" in out
    assert "archived" in out
    # superseded page
    rid2 = "20261001T144448933485-beef"
    _filed_page(wiki, rid2, body="superseded body", status="superseded")
    rc = cli.main(["show", f"inbox:{rid2}"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "superseded body" in out


def test_show_inbox_id_everywhere_missing_errors(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    rc = cli.main(["show", "inbox:20261001T144448933485-miss"])
    err = capsys.readouterr().err
    assert rc == 2
    assert "no such inbox record" in err or "not found" in err
