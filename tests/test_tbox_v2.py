"""T-box v2 (PR 7): rich entity-type definitions, backlog groundwork in the
vocabulary, skos export, skill-md generator, and the part_of-never-fatal
capture rule for vocabularies that predate the predicate.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import haikei_wiki.cli as cli
from haikei_wiki.capture import Capture, CaptureInbox
from haikei_wiki.context import Provenance
from haikei_wiki import organizer
from haikei_wiki.vocabulary import (
    STARTER_TBOX,
    TTL_NAMESPACE,
    export_skill_md,
    export_ttl,
    load_vocabulary,
)

ROOT = Path(__file__).resolve().parent.parent
STARTER = STARTER_TBOX


def _isolate(tmp_path: Path, monkeypatch) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return wiki


def _vocab_without_part_of(tmp_path: Path) -> Path:
    """A tbox.toml copy with the part_of predicate (and its axioms) removed —
    what a pre-T-box-v2 install looks like."""
    cfg = tmp_path / "legacy-cfg"
    cfg.mkdir()
    lines = []
    in_part_of_axiom = False
    for line in STARTER.read_text().splitlines():
        if line.startswith("[predicate_axioms.part_of]"):
            in_part_of_axiom = True
            continue
        if in_part_of_axiom:
            if line.startswith("["):
                in_part_of_axiom = False
            else:
                continue
        if line.startswith("part_of = "):
            continue
        lines.append(line)
    (cfg / "tbox.toml").write_text("\n".join(lines) + "\n")
    return cfg


# --- rich entity-type definitions ---------------------------------------------


def test_starter_has_backlog_with_rich_fields():
    vocab = load_vocabulary(STARTER_TBOX)
    assert "backlog" in vocab.entity_types
    td = vocab.type_defs["backlog"]
    assert td.description
    assert td.definition
    assert td.use_when
    assert td.not_when
    assert td.examples


def test_string_form_stays_valid(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(
        "[entity_types]\n"
        'thing = "A thing."\n'
        "[link_predicates]\n"
        'relates_to = "Related."\n'
    )
    vocab = load_vocabulary(cfg / "tbox.toml")
    assert vocab.entity_types == frozenset({"thing"})
    td = vocab.type_defs["thing"]
    assert td.description == "A thing."
    assert td.definition == ""
    assert td.examples == ()


def test_mixed_string_and_table_forms(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(
        "[entity_types]\n"
        'old = "The old string form."\n'
        "[entity_types.new]\n"
        'description = "New table form."\n'
        'definition = "What it is."\n'
        "[link_predicates]\n"
        'relates_to = "Related."\n'
    )
    vocab = load_vocabulary(cfg / "tbox.toml")
    assert vocab.type_defs["old"].description == "The old string form."
    assert vocab.type_defs["new"].definition == "What it is."


def test_unknown_type_table_key_rejected(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(
        "[entity_types]\n"
        'thing = { description = "x", definiton = "typo" }\n'
        "[link_predicates]\n"
        'relates_to = "Related."\n'
    )
    with pytest.raises(ValueError, match="definiton"):
        load_vocabulary(cfg / "tbox.toml")


def test_descriptions_backcompat_from_table_form(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(
        "[entity_types]\n"
        'thing = { description = "From the table." }\n'
        "[link_predicates]\n"
        'relates_to = "Related."\n'
    )
    vocab = load_vocabulary(cfg / "tbox.toml")
    assert vocab.descriptions["thing"] == "From the table."


# --- TTL export: skos annotations ---------------------------------------------


def test_ttl_exports_skos_annotations():
    ttl = export_ttl(load_vocabulary(STARTER_TBOX))
    assert "@prefix skos: <http://www.w3.org/2004/02/skos/core#> ." in ttl
    # backlog carries a definition -> skos:definition
    block = ttl.split("hw:Backlog a owl:Class")[1].split("\nhw:")[0]
    assert "skos:definition" in block
    assert "skos:scopeNote" in block
    assert "skos:example" in block


def test_ttl_namespace_unchanged():
    assert TTL_NAMESPACE == "https://soypete.github.io/herdr-wiki-plugin/ns/capture#"


# --- part_of is never fatal -----------------------------------------------------


def _capture_with_part_of(tmp_path: Path, cfg: Path, monkeypatch) -> Path:
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    wiki = tmp_path / "wiki"
    inbox = CaptureInbox(wiki)
    capture = Capture(
        title="A capture",
        entity_type="handoff",
        content="body text",
        links=[{"predicate": "part_of", "target": "P-0001"}],
        provenance=Provenance(),
    )
    return inbox.write(capture, load_vocabulary(cfg / "tbox.toml"))


def test_part_of_unknown_predicate_capture_succeeds(tmp_path, monkeypatch, capsys):
    cfg = _vocab_without_part_of(tmp_path)
    path = _capture_with_part_of(tmp_path, cfg, monkeypatch)
    assert path.exists()
    record = json.loads(path.read_text())
    # the link is KEPT, not dropped: the graph reads it from the page body
    assert record["links"] == [{"predicate": "part_of", "target": "P-0001"}]
    err = capsys.readouterr().err
    assert "wiki migrate vocabulary" in err


def test_part_of_known_predicate_no_hint(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    _capture_with_part_of(tmp_path, cfg, monkeypatch)
    assert "wiki migrate vocabulary" not in capsys.readouterr().err


def test_other_unknown_predicates_still_rejected(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    inbox = CaptureInbox(tmp_path / "wiki")
    capture = Capture(
        title="A capture",
        entity_type="handoff",
        content="body",
        links=[{"predicate": "flurb", "target": "x"}],
        provenance=Provenance(),
    )
    from haikei_wiki.vocabulary import VocabularyViolation

    with pytest.raises(VocabularyViolation, match="flurb"):
        inbox.write(capture, load_vocabulary(cfg / "tbox.toml"))


def test_organize_keeps_part_of_link_when_unknown(tmp_path, monkeypatch, capsys):
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = _vocab_without_part_of(tmp_path)
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    inbox = CaptureInbox(wiki)
    inbox.write(
        Capture(
            title="Handoff to the graph",
            entity_type="handoff",
            content="body",
            links=[{"predicate": "part_of", "target": "P-0001"}],
            provenance=Provenance(),
        ),
        load_vocabulary(cfg / "tbox.toml"),
    )
    result = organizer.organize(wiki_path=wiki)
    assert len(result.organized) == 1
    assert not result.rejected
    page = wiki / "wiki" / "handoff" / "handoff-to-the-graph.md"
    assert page.exists()
    assert "part_of: [[P-0001]]" in page.read_text()


# --- skill-md generator ---------------------------------------------------------


def test_skill_md_deterministic_and_complete():
    out1 = export_skill_md(load_vocabulary(STARTER_TBOX))
    out2 = export_skill_md(load_vocabulary(STARTER_TBOX))
    assert out1 == out2
    for t in sorted(load_vocabulary(STARTER_TBOX).entity_types):
        assert f"## {t}" in out1
    assert "not when" in out1.lower()
    assert "answers" in out1  # predicates documented


def test_vocab_export_skill_md_cli(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    rc = cli.main(["vocab", "export", "--skill-md"])
    assert rc == 0
    out = capsys.readouterr().out
    assert out == export_skill_md(load_vocabulary(cfg / "tbox.toml"))


def test_skill_md_drift_against_committed_guide():
    """The skills worker commits the generated classification guide. Skipped
    until that file exists; once it does, the file must match the generator
    byte-for-byte (plan-core owns the generator, PR 7)."""
    path = ROOT / "skills" / "claude" / "wiki" / "references" / "classification.md"
    if not path.exists():
        pytest.skip("classification guide not yet committed by the skills worker")
    assert path.read_text() == export_skill_md(load_vocabulary(STARTER_TBOX))
