"""`wiki vocab diff|export` and the append-only `wiki migrate vocabulary`."""

import json
from pathlib import Path

from haikei_wiki import cli
from haikei_wiki.vocabulary import STARTER_TBOX, export_ttl, load_vocabulary

OLD_TBOX = """# my customised vocabulary
[entity_types]
claim = "A claim."
decision = "A decision."
plan = "A plan."
handoff = "A handoff."
ack = "An ack."
blocker = "A blocker."
release = "A release."
contract_change = "A contract change."
source = "A source."
entity = "An entity."
contradiction = "A contradiction."
runbook = "My own custom type."

[link_predicates]
about = "About."
relates_to = "Related."
derived_from = "Derived."
contradicts = "Contradicts."
supports = "Supports."
answers = "Answers."
acknowledges = "Acks."
blocks = "Blocks."
"""


def _install(tmp_path, monkeypatch, text=OLD_TBOX) -> Path:
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(text)
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return cfg / "tbox.toml"


def test_vocab_diff_json(tmp_path, monkeypatch, capsys):
    _install(tmp_path, monkeypatch)
    assert cli.main(["vocab", "diff", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["missing_predicates"] == ["part_of", "supersedes"]
    assert d["extra_types"] == ["runbook"]
    assert "acknowledges" in d["missing_axioms"]
    assert d["missing_classes"] == ["coordination", "knowledge"]


def test_vocab_export_ttl_starter_matches_committed(capsys):
    assert cli.main(["vocab", "export", "--ttl", "--starter"]) == 0
    assert capsys.readouterr().out == (STARTER_TBOX.parent / "capture_tbox.ttl").read_text()


def test_vocab_export_ttl_live(tmp_path, monkeypatch, capsys):
    _install(tmp_path, monkeypatch)
    assert cli.main(["vocab", "export", "--ttl"]) == 0
    out = capsys.readouterr().out
    assert "hw:Runbook a owl:Class" in out


def test_migrate_vocabulary_is_opt_in(tmp_path, monkeypatch, capsys):
    tbox = _install(tmp_path, monkeypatch)
    assert cli.main(["migrate", "vocabulary"]) == 0
    assert tbox.read_text() == OLD_TBOX
    out = capsys.readouterr().out
    assert "supersedes" in out and "--yes" in out


def test_migrate_vocabulary_appends_and_keeps_custom_terms(tmp_path, monkeypatch):
    tbox = _install(tmp_path, monkeypatch)
    assert cli.main(["migrate", "vocabulary", "--yes"]) == 0
    text = tbox.read_text()
    assert text.startswith(OLD_TBOX.splitlines()[0])  # nothing rewritten
    assert 'runbook = "My own custom type."' in text
    assert 'about = "About."' in text  # user's descriptions kept
    vocab = load_vocabulary(tbox)
    starter = load_vocabulary(STARTER_TBOX)
    assert starter.link_predicates <= vocab.link_predicates
    assert set(starter.axioms) <= set(vocab.axioms)
    assert vocab.classes == starter.classes
    # idempotent
    assert cli.main(["migrate", "vocabulary", "--yes"]) == 0
    assert tbox.read_text() == text


def test_migrate_vocabulary_skips_axioms_the_user_already_has(tmp_path, monkeypatch):
    custom = OLD_TBOX + '\n[predicate_axioms.blocks]\ninverse = "holds_up"\n'
    tbox = _install(tmp_path, monkeypatch, custom)
    assert cli.main(["migrate", "vocabulary", "--yes"]) == 0
    vocab = load_vocabulary(tbox)
    assert vocab.inverse_of("blocks") == "holds_up"


def test_plan_vocabulary_alias_still_works(tmp_path, monkeypatch):
    text = "\n".join(ln for ln in OLD_TBOX.splitlines() if not ln.startswith("plan ="))
    tbox = _install(tmp_path, monkeypatch, text)
    assert cli.main(["migrate", "plan-vocabulary", "--yes"]) == 0
    assert "plan" in load_vocabulary(tbox).entity_types
