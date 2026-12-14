"""Closed capture vocabulary: enforcement at the write boundary."""

import errno
import json
import os
import shutil
from pathlib import Path

import pytest

from haikei_wiki.vocabulary import (
    Vocabulary,
    VocabularyViolation,
    load_vocabulary,
    seed_config_dir,
)

STARTER = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"


def test_starter_vocabulary_loads():
    vocab = load_vocabulary(STARTER)
    assert {
        "source",
        "claim",
        "entity",
        "contradiction",
        "decision",
    } <= vocab.entity_types
    assert {
        "derived_from",
        "contradicts",
        "supports",
        "about",
        "relates_to",
    } <= vocab.link_predicates


def test_unknown_entity_type_rejected_with_constraint_named():
    vocab = load_vocabulary(STARTER)
    with pytest.raises(VocabularyViolation) as exc:
        vocab.check_capture("bogus", [])
    msg = str(exc.value)
    assert "entity_type 'bogus'" in msg
    assert "constraint" in msg
    assert "entity_type must be one of the loaded capture vocabulary types" in msg


def test_unknown_link_predicate_rejected_with_constraint_named():
    vocab = load_vocabulary(STARTER)
    with pytest.raises(VocabularyViolation) as exc:
        vocab.check_capture(
            "claim", [{"predicate": "sw:hasPrerequisite", "target": "x"}]
        )
    msg = str(exc.value)
    assert "link predicate 'sw:hasPrerequisite'" in msg
    assert (
        "link predicate must be one of the loaded capture vocabulary predicates" in msg
    )


def test_education_tbox_terms_are_not_in_the_capture_vocabulary():
    vocab = load_vocabulary(STARTER)
    for term in ("sw:Beginner", "sw:WebDevelopment", "sw:hasLesson"):
        assert term not in vocab.entity_types
        assert term not in vocab.link_predicates


def test_missing_entity_type_rejected_no_default_coercion():
    vocab = load_vocabulary(STARTER)
    with pytest.raises(VocabularyViolation) as exc:
        vocab.check_capture("", [])
    assert "no default is applied" in str(exc.value)


def test_link_without_target_rejected():
    vocab = load_vocabulary(STARTER)
    with pytest.raises(VocabularyViolation):
        vocab.check_capture("claim", [{"predicate": "about", "target": ""}])


def test_valid_capture_passes():
    vocab = load_vocabulary(STARTER)
    vocab.check_capture(
        "claim",
        [{"predicate": "derived_from", "target": "imported/whitepaper"}],
    )


def test_coordination_entity_types_are_in_vocabulary():
    vocab = load_vocabulary(STARTER)
    assert {
        "blocker",
        "handoff",
        "ack",
        "release",
        "contract_change",
    } <= vocab.entity_types


def test_coordination_link_predicates_are_in_vocabulary():
    vocab = load_vocabulary(STARTER)
    assert {"answers", "acknowledges", "blocks"} <= vocab.link_predicates


def test_coordination_capture_chain_passes():
    """A request -> decision -> ack chain using the new predicates/types."""
    vocab = load_vocabulary(STARTER)
    vocab.check_capture("handoff", [{"predicate": "acknowledges", "target": "req-1"}])
    vocab.check_capture("decision", [{"predicate": "answers", "target": "handoff-1"}])
    vocab.check_capture("ack", [{"predicate": "acknowledges", "target": "decision-1"}])
    vocab.check_capture("blocker", [{"predicate": "blocks", "target": "task-9"}])


def test_new_types_accepted_at_capture_write_boundary(tmp_path):
    """Each new coordination type actually lands in the inbox via CaptureInbox."""
    from haikei_wiki.capture import Capture, CaptureInbox

    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    inbox = CaptureInbox(wiki)
    vocab = load_vocabulary(STARTER)

    for entity_type in ("blocker", "handoff", "ack", "release", "contract_change"):
        inbox.write(
            Capture(title=f"t-{entity_type}", entity_type=entity_type, content="c"),
            vocab,
        )

    landed = {json.loads(p.read_text())["entity_type"] for p in inbox.pending()}
    assert {
        "blocker",
        "handoff",
        "ack",
        "release",
        "contract_change",
    } <= landed


def test_new_predicates_accepted_at_capture_write_boundary(tmp_path):
    from haikei_wiki.capture import Capture, CaptureInbox

    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    inbox = CaptureInbox(wiki)
    vocab = load_vocabulary(STARTER)

    capture = Capture(
        title="request 7 acked",
        entity_type="ack",
        content="ack'd",
        links=[
            {"predicate": "answers", "target": "req-7"},
            {"predicate": "acknowledges", "target": "handoff-7"},
            {"predicate": "blocks", "target": "task-7"},
        ],
    )
    inbox.write(capture, vocab)
    landed = json.loads(inbox.pending()[0].read_text())
    assert landed["entity_type"] == "ack"
    assert landed["links"][0]["predicate"] == "answers"


# --- T-box axioms (domain/range/inverse/classes), drift and TTL export -------

AXIOM_TBOX = """
[entity_types]
ack = "an ack"
handoff = "a handoff"
blocker = "a blocker"
plan = "a plan"

[link_predicates]
acknowledges = "acks the target"
blocks = "blocks the target"
part_of = "member of the target plan"
relates_to = "loose association"

[classes]
coordination = ["ack", "handoff", "blocker", "plan"]

[predicate_axioms.acknowledges]
domain = ["ack"]
range = ["handoff"]
inverse = "acknowledged_by"

[predicate_axioms.part_of]
range = ["plan"]
inverse = "has_part"

[predicate_axioms.relates_to]
symmetric = true
"""


def _axiom_vocab(tmp_path):
    p = tmp_path / "tbox.toml"
    p.write_text(AXIOM_TBOX)
    return load_vocabulary(p)


def test_plain_string_predicates_still_load_without_axioms():
    vocab = load_vocabulary(STARTER)
    # every starter predicate is usable with no axiom table required
    for pred in vocab.link_predicates:
        vocab.check_capture("claim", [{"predicate": pred, "target": "x"}])


def test_domain_is_advisory_not_enforced_at_write(tmp_path):
    """Real captures use predicates across types (9k-record audit), so a
    domain mismatch never rejects a capture; it is reported instead."""
    vocab = _axiom_vocab(tmp_path)
    vocab.check_capture("handoff", [{"predicate": "acknowledges", "target": "h-1"}])
    assert vocab.domain_violation("handoff", "acknowledges")
    assert vocab.domain_violation("ack", "acknowledges") is None
    assert vocab.domain_violation("handoff", "blocks") is None  # no axiom


def test_range_violation_reported(tmp_path):
    vocab = _axiom_vocab(tmp_path)
    assert vocab.range_violation("part_of", "handoff")
    assert vocab.range_violation("part_of", "plan") is None
    assert vocab.range_violation("part_of", None) is None  # unresolved target


def test_inverse_and_symmetric(tmp_path):
    vocab = _axiom_vocab(tmp_path)
    assert vocab.inverse_of("part_of") == "has_part"
    assert vocab.inverse_of("relates_to") == "relates_to"
    assert vocab.inverse_of("blocks") is None


def test_classes_resolve_to_types(tmp_path):
    vocab = _axiom_vocab(tmp_path)
    assert vocab.types_in_class("coordination") == frozenset(
        {"ack", "handoff", "blocker", "plan"}
    )
    with pytest.raises(VocabularyViolation):
        vocab.types_in_class("nope")


def test_axiom_naming_unknown_predicate_or_type_is_a_load_error(tmp_path):
    p = tmp_path / "tbox.toml"
    p.write_text(AXIOM_TBOX + '\n[predicate_axioms.ghost]\ndomain = ["ack"]\n')
    with pytest.raises(ValueError, match="ghost"):
        load_vocabulary(p)
    p.write_text(AXIOM_TBOX.replace('range = ["plan"]', 'range = ["task"]'))
    with pytest.raises(ValueError, match="task"):
        load_vocabulary(p)
    p.write_text(AXIOM_TBOX.replace('"ack", "handoff", "blocker", "plan"]', '"ack", "nope"]'))
    with pytest.raises(ValueError, match="nope"):
        load_vocabulary(p)


def test_starter_has_supersedes_and_part_of_with_axioms():
    vocab = load_vocabulary(STARTER)
    assert {"supersedes", "part_of"} <= vocab.link_predicates
    assert vocab.inverse_of("supersedes") == "superseded_by"
    assert vocab.range_violation("part_of", "plan") is None
    assert vocab.range_violation("part_of", "claim")
    assert {"coordination", "knowledge"} <= set(vocab.classes)
    # every type belongs to exactly one starter class
    seen = [t for c in vocab.classes.values() for t in c]
    assert sorted(seen) == sorted(vocab.entity_types)


def test_vocabulary_diff_reports_drift_both_ways(tmp_path):
    from haikei_wiki.vocabulary import diff_vocabulary

    live = _axiom_vocab(tmp_path)
    starter = load_vocabulary(STARTER)
    d = diff_vocabulary(live, starter)
    assert "supersedes" in d["missing_predicates"]
    assert "claim" in d["missing_types"]
    assert d["extra_types"] == []
    assert d["extra_predicates"] == []


def test_ttl_export_is_deterministic_and_covers_axioms():
    from haikei_wiki.vocabulary import export_ttl

    vocab = load_vocabulary(STARTER)
    ttl = export_ttl(vocab)
    assert ttl == export_ttl(load_vocabulary(STARTER))
    assert "@prefix rdfs:" in ttl and "@prefix owl:" in ttl
    assert "hw:Handoff a owl:Class" in ttl
    assert "hw:partOf a owl:ObjectProperty" in ttl
    assert "rdfs:range hw:Plan" in ttl
    assert "owl:inverseOf hw:supersededBy" in ttl
    assert "rdfs:subClassOf hw:Coordination" in ttl


def test_committed_ttl_matches_starter_toml():
    """capture_tbox.ttl is generated; regenerate with `wiki vocab export --ttl`."""
    from haikei_wiki.vocabulary import export_ttl

    committed = STARTER.parent / "capture_tbox.ttl"
    assert committed.read_text() == export_ttl(load_vocabulary(STARTER)), (
        "capture_tbox.ttl drifted from starter_tbox.toml; run "
        "`wiki vocab export --ttl --starter > haikei_wiki/capture_tbox.ttl`"
    )


# --- first-run seeding: atomic publish, no partial reads, no clobbering ---


def _isolate_config(tmp_path: Path, monkeypatch) -> Path:
    cfg = tmp_path / "cfg"
    cfg.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return cfg


def test_seed_publishes_atomically_never_partial_content(tmp_path, monkeypatch):
    """tbox.toml is never visible with partial content while seeding.

    The publish step (os.link) is the only moment tbox.toml can appear, so
    intercept it: by the time it runs, the file must already hold the
    complete starter bytes. A copyfile-style seed (create an empty file,
    then fill it) breaks this - a concurrent capture reads it empty or
    half-written (the CI race on #63).
    """
    cfg = _isolate_config(tmp_path, monkeypatch)
    published = []
    real_link = os.link

    def checked_link(src, dst, *args, **kwargs):
        assert Path(src).read_bytes() == STARTER.read_bytes(), (
            "tbox.toml became visible with partial content"
        )
        published.append(Path(dst))
        return real_link(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "link", checked_link)

    d = seed_config_dir()

    assert published == [d / "tbox.toml"], (
        "tbox.toml was created without the atomic publish step"
    )
    assert (d / "tbox.toml").read_bytes() == STARTER.read_bytes()


def test_seed_keeps_a_tbox_another_process_creates_during_seeding(
    tmp_path, monkeypatch
):
    """A tbox.toml created mid-seeding (between content prep and publish) is
    kept as is: the publish step fails with FileExistsError, the seeder
    never overwrites it and discards its own copy.
    """
    cfg = _isolate_config(tmp_path, monkeypatch)
    theirs = (
        b'[entity_types]\ntheirs = "created by another process mid-seeding"\n\n'
        b'[link_predicates]\nabout = "points at the target"\n'
    )
    real_link = os.link

    def racing_link(src, dst, *args, **kwargs):
        dst = Path(dst)
        if not dst.exists():
            dst.write_bytes(theirs)  # the other process wins the race
        return real_link(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "link", racing_link)

    d = seed_config_dir()

    assert (d / "tbox.toml").read_bytes() == theirs
    assert sorted(p.name for p in d.iterdir()) == ["tbox.toml"], (
        "the losing seed must not leave temp files behind"
    )


def test_seed_never_overwrites_an_existing_tbox(tmp_path, monkeypatch):
    cfg = _isolate_config(tmp_path, monkeypatch)
    custom = '[entity_types]\ncustom = "mine"\n\n[link_predicates]\nabout = "x"\n'
    (cfg / "tbox.toml").write_text(custom)

    seed_config_dir()

    assert (cfg / "tbox.toml").read_text() == custom


# Every errno the no-hardlink fallback must treat as "links unsupported".
# ENOTSUP is spelled out because on macOS os.link on a filesystem without
# hard-link support fails with ENOTSUP (45), a different value from
# EOPNOTSUPP (102); on Linux they are aliases of the same number.
_NO_HARDLINK_TEST_ERRNOS = [
    errno.EPERM,
    errno.ENOTSUP,
    errno.EOPNOTSUPP,
    errno.ENOSYS,
    errno.EXDEV,
    errno.EMLINK,
]


@pytest.mark.parametrize(
    "errno_code",
    _NO_HARDLINK_TEST_ERRNOS,
    ids=lambda e: errno.errorcode.get(e, str(e)),
)
def test_seed_survives_a_filesystem_without_hard_links(tmp_path, monkeypatch, errno_code):
    """No hard links (some network mounts, macOS exFAT): fall back to a
    re-checked os.replace, still without clobbering a tbox.toml that
    exists. Parametrized over every errno the fallback must treat as
    "links unsupported".
    """
    cfg = _isolate_config(tmp_path, monkeypatch)

    def no_hard_links(src, dst, *args, **kwargs):
        raise OSError(errno_code, "hard links not supported here")

    real_replace = os.replace
    replaced = []

    def recording_replace(src, dst, *args, **kwargs):
        replaced.append(Path(dst))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "link", no_hard_links)
    monkeypatch.setattr(os, "replace", recording_replace)

    d = seed_config_dir()

    assert (d / "tbox.toml").read_bytes() == STARTER.read_bytes()
    assert replaced == [d / "tbox.toml"]
    assert sorted(p.name for p in d.iterdir()) == ["tbox.toml"]


def test_no_hardlink_fallback_set_covers_every_tested_errno():
    """The module's fallback set and this test's explicit errno list must
    stay in sync: a code missing from the set raises instead of falling
    back (the macOS ENOTSUP regression this guards against)."""
    from haikei_wiki.vocabulary import _NO_HARDLINK_ERRNOS

    assert _NO_HARDLINK_ERRNOS == frozenset(_NO_HARDLINK_TEST_ERRNOS)


def test_seed_does_not_replace_an_existing_tbox_without_hard_links(
    tmp_path, monkeypatch
):
    """On the no-hardlink fallback the re-check still refuses to overwrite."""
    cfg = _isolate_config(tmp_path, monkeypatch)
    custom = '[entity_types]\ncustom = "mine"\n\n[link_predicates]\nabout = "x"\n'
    (cfg / "tbox.toml").write_text(custom)

    def no_hard_links(src, dst, *args, **kwargs):
        raise OSError(errno.EPERM, "hard links not supported here")

    monkeypatch.setattr(os, "link", no_hard_links)

    seed_config_dir()

    assert (cfg / "tbox.toml").read_text() == custom


def test_seed_removes_the_temp_file_when_publish_fails(tmp_path, monkeypatch):
    """An unexpected publish error is raised (fail loudly) and leaves no
    temp file behind in the config dir."""
    cfg = _isolate_config(tmp_path, monkeypatch)

    def failing_link(src, dst, *args, **kwargs):
        raise OSError(errno.EIO, "boom")

    monkeypatch.setattr(os, "link", failing_link)

    with pytest.raises(OSError):
        seed_config_dir()

    assert sorted(p.name for p in cfg.iterdir()) == []


def test_seed_file_mode_matches_a_normal_copy(tmp_path, monkeypatch):
    """The seeded file's mode is what shutil.copyfile would produce
    (0666 & ~umask) - not 0600, the mode tempfile would give."""
    cfg = _isolate_config(tmp_path, monkeypatch)

    d = seed_config_dir()

    umask = os.umask(0o022)
    os.umask(umask)
    expected = 0o666 & ~umask
    assert (d / "tbox.toml").stat().st_mode & 0o777 == expected


def test_first_run_reader_mid_seed_sees_neither_empty_nor_partial(tmp_path, monkeypatch):
    """Deterministic first-run race: a second capture that loads its
    vocabulary inside the seeder's copy window - the destination exists
    (empty) while the starter content is not there yet - must see either
    no tbox.toml or a complete one, never the empty file copyfile creates
    first (the exact ValueError the CI race produced).
    """
    cfg = _isolate_config(tmp_path, monkeypatch)
    real_copyfile = shutil.copyfile

    def two_step_copyfile(src, dst, **kwargs):
        if Path(dst).name != "tbox.toml":
            return real_copyfile(src, dst, **kwargs)
        # The interleaving the old seed allowed: the destination appears
        # (empty) before its content lands, and another capture loads now.
        # If it sees an empty or partial file, load_vocabulary raises and
        # this test fails with the CI race's exact error.
        with open(dst, "wb"):
            load_vocabulary()  # the other process, mid-seed
        return real_copyfile(src, dst, **kwargs)

    monkeypatch.setattr(shutil, "copyfile", two_step_copyfile)

    seed_config_dir()

    assert (cfg / "tbox.toml").read_bytes() == STARTER.read_bytes()
