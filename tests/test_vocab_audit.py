"""`wiki audit --vocabulary`: advisory domain/range/unknown-term report."""

import json

from haikei_wiki import cli
from haikei_wiki.vocab_audit import vocabulary_audit
from haikei_wiki.vocabulary import STARTER_TBOX, load_vocabulary


def _rec(d, rid, etype, title, links):
    (d / f"{rid}.json").write_text(
        json.dumps({"id": rid, "title": title, "entity_type": etype, "content": "c", "links": links})
    )


def _wiki(tmp_path):
    wiki = tmp_path / "wiki"
    (wiki / "inbox" / "processed").mkdir(parents=True)
    inbox, done = wiki / "inbox", wiki / "inbox" / "processed"
    _rec(done, "p1", "plan", "EV plan Wave 1", [])
    _rec(done, "h1", "handoff", "worker done", [{"predicate": "part_of", "target": "inbox:p1"}])
    # range violation: part_of pointing at a handoff (resolved by inbox id)
    _rec(inbox, "h2", "handoff", "bad", [{"predicate": "part_of", "target": "inbox:h1"}])
    # range violation resolved by exact title
    _rec(inbox, "c1", "claim", "c", [{"predicate": "part_of", "target": "worker done"}])
    # domain violation (advisory): a claim using blocks
    _rec(inbox, "c2", "claim", "c2", [{"predicate": "blocks", "target": "HAI-1"}])
    # unresolved external target: never a range violation
    _rec(inbox, "h3", "handoff", "h3", [{"predicate": "part_of", "target": "HAI-1347"}])
    # legacy string link with a predicate no longer in the vocabulary
    _rec(inbox, "h4", "handoff", "h4", ["inbox:abc"])
    return wiki


def test_vocabulary_audit_finds_each_kind(tmp_path):
    report = vocabulary_audit(_wiki(tmp_path), load_vocabulary(STARTER_TBOX))
    kinds = {(f["kind"], f["record"]) for f in report["findings"]}
    assert ("range", "h2") in kinds
    assert ("range", "c1") in kinds
    assert ("domain", "c2") in kinds
    assert ("unknown_predicate", "h4") in kinds
    assert not any(f["record"] in ("h1", "h3", "p1") for f in report["findings"])
    assert report["records_scanned"] == 7
    assert report["links_scanned"] == 6
    assert report["unresolved_targets"] == 2  # HAI-1 and HAI-1347


def test_cli_audit_vocabulary_json(tmp_path, monkeypatch, capsys):
    wiki = _wiki(tmp_path)
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER_TBOX.read_text())
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    assert cli.main(["audit", "--vocabulary", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["range"] == 2
    assert data["advisory"] is True
