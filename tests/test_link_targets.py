"""Capture-time range enforcement: ranged predicates must point in-range.

`part_of` used to accept any target: `range_violation` returned None for
targets that did not resolve to a typed page, so claim capture ids and
handoff page paths slipped through (both seen on the live wiki). Now a link
whose predicate carries a `range` axiom must — at the write boundary —
resolve to a record or page whose entity type is inside the range; a pending
inbox record of the right type counts. Resolution is deliberately targeted
(plan registry, pending/processed records, filed pages, slug aliases), never
a full graph build, and it is generic over every ranged predicate.
"""

import json
from pathlib import Path

import pytest

from haikei_wiki.capture import Capture, CaptureInbox
from haikei_wiki.context import Provenance
from haikei_wiki.link_targets import resolve_target_type
from haikei_wiki.organizer import organize
from haikei_wiki.plan_registry import PlanRegistry
from haikei_wiki.vocabulary import VocabularyViolation, load_vocabulary

STARTER = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"


def make_inbox(tmp_path: Path) -> CaptureInbox:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n\n## Chronological Record\n")
    return CaptureInbox(wiki)


def _write(inbox: CaptureInbox, vocab, title: str, entity_type: str,
           links=None) -> str:
    path = inbox.write(
        Capture(title=title, entity_type=entity_type, content="c",
                links=links or [], provenance=Provenance()),
        vocab,
    )
    return path.stem


# --- resolver ---------------------------------------------------------------


def test_resolve_target_type_forms(tmp_path: Path):
    wiki = tmp_path / "wiki"
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    plan_id = _write(inbox, vocab, "a plan", "plan")
    claim_id = _write(inbox, vocab, "a claim", "claim")

    # pending records (the capture id itself and the inbox: prefix form)
    assert resolve_target_type(wiki, plan_id) == "plan"
    assert resolve_target_type(wiki, f"inbox:{plan_id}") == "plan"
    assert resolve_target_type(wiki, claim_id) == "claim"

    # after organize: processed record and filed page by capture id
    organize(wiki)
    assert resolve_target_type(wiki, plan_id) == "plan"
    assert resolve_target_type(wiki, f"inbox:{plan_id}") == "plan"
    assert resolve_target_type(wiki, f"wiki/plan/{plan_id}.md") == "plan"
    assert resolve_target_type(wiki, f"plan/{plan_id}") == "plan"

    # registered plan id (no capture needed)
    reg = PlanRegistry(wiki)
    rec, _ = reg.start("registered", session=None, bind=False)
    assert resolve_target_type(wiki, rec.plan_id) == "plan"

    # page path by frontmatter category and by directory
    page = wiki / "wiki" / "handoff" / "h1.md"
    page.parent.mkdir(parents=True)
    page.write_text("---\ntitle: H\ncategory: handoff\n---\n\nbody\n")
    assert resolve_target_type(wiki, "wiki/handoff/h1.md") == "handoff"

    # everything else does not resolve
    assert resolve_target_type(wiki, "P-9999") is None
    assert resolve_target_type(wiki, "JIRA-123") is None
    assert resolve_target_type(wiki, "https://example.com/x") is None
    assert resolve_target_type(wiki, "") is None


def test_resolve_target_type_uses_filed_plan_page_when_registry_record_is_gone(tmp_path: Path):
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    page = wiki / "wiki" / "plan" / "20261215T000000000-abcdef01.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "---\ntitle: Old plan\nplan_id: P-0001\ncategory: plan\n---\n\nbody\n"
    )
    assert resolve_target_type(wiki, "P-0001") == "plan"


def test_resolve_target_type_falls_back_to_slug_alias(tmp_path: Path):
    wiki = tmp_path / "wiki"
    make_inbox(tmp_path)
    page = wiki / "wiki" / "handoff" / "20261215T000000000-abcdef01.md"
    page.parent.mkdir(parents=True)
    page.write_text("---\ntitle: Worker stuck\ncategory: handoff\n---\n\nbody\n")
    from haikei_wiki.aliases import add_alias
    add_alias(wiki, "wiki/handoff/worker-stuck.md", "wiki/handoff/20261215T000000000-abcdef01.md")
    assert resolve_target_type(wiki, "wiki/handoff/worker-stuck.md") == "handoff"
    assert resolve_target_type(wiki, "worker-stuck") == "handoff"


# --- write boundary ---------------------------------------------------------


def test_part_of_must_resolve_to_a_plan(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    claim_id = _write(inbox, vocab, "a claim", "claim")
    before = sorted(p.name for p in inbox.inbox_dir.glob("*.json"))

    with pytest.raises(VocabularyViolation, match="part_of"):
        inbox.write(
            Capture(title="h", entity_type="handoff", content="c",
                    links=[{"predicate": "part_of", "target": claim_id}],
                    provenance=Provenance()),
            vocab,
        )
    # the bad capture was not written
    after = sorted(p.name for p in inbox.inbox_dir.glob("*.json"))
    assert after == before


def test_part_of_rejects_handoff_page_path(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    page = inbox.wiki_path / "wiki" / "handoff" / "h1.md"
    page.parent.mkdir(parents=True)
    page.write_text("---\ntitle: H\ncategory: handoff\n---\n\nbody\n")

    with pytest.raises(VocabularyViolation, match="outside its range"):
        inbox.write(
            Capture(title="p", entity_type="decision", content="c",
                    links=[{"predicate": "part_of",
                            "target": "wiki/handoff/h1.md"}],
                    provenance=Provenance()),
            vocab,
        )


def test_part_of_rejects_unresolvable_target(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    # part_of's namespace is closed: a plan id, a plan page, or the capture
    # id of a plan — anything else (a made-up id, free text) is an error
    with pytest.raises(VocabularyViolation, match="does not resolve"):
        inbox.write(
            Capture(title="p", entity_type="decision", content="c",
                    links=[{"predicate": "part_of", "target": "P-0404"}],
                    provenance=Provenance()),
            vocab,
        )


def test_part_of_accepts_pending_and_filed_plan_targets(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    plan_id = _write(inbox, vocab, "a plan", "plan")

    # the capture id of a pending plan record
    inbox.write(
        Capture(title="h", entity_type="handoff", content="c",
                links=[{"predicate": "part_of", "target": plan_id}],
                provenance=Provenance()),
        vocab,
    )
    organize(inbox.wiki_path)
    # ... and the same id after it is processed and filed
    inbox.write(
        Capture(title="d", entity_type="decision", content="c",
                links=[{"predicate": "part_of", "target": plan_id},
                       {"predicate": "part_of",
                        "target": f"wiki/plan/{plan_id}.md"}],
                provenance=Provenance()),
        vocab,
    )


def test_ranged_predicate_is_generic_over_predicates(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    handoff_id = _write(inbox, vocab, "a handoff", "handoff")
    claim_id = _write(inbox, vocab, "a claim", "claim")

    # acknowledges has range (handoff, decision, contract_change, release, plan, blocker)
    inbox.write(
        Capture(title="ack", entity_type="ack", content="c",
                links=[{"predicate": "acknowledges", "target": handoff_id}],
                provenance=Provenance()),
        vocab,
    )
    with pytest.raises(VocabularyViolation, match="acknowledges"):
        inbox.write(
            Capture(title="ack", entity_type="ack", content="c",
                    links=[{"predicate": "acknowledges", "target": claim_id}],
                    provenance=Provenance()),
            vocab,
        )
    # a target outside the wiki does not resolve: advisory for non-part_of
    # predicates (the audit reports it), so the capture still lands
    inbox.write(
        Capture(title="ack", entity_type="ack", content="c",
                links=[{"predicate": "acknowledges", "target": "JIRA-9"}],
                provenance=Provenance()),
        vocab,
    )


def test_predicates_without_a_range_stay_unchecked(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    vocab = load_vocabulary(STARTER)
    # `about` and `derived_from` have no range axiom: free-form targets stay legal
    inbox.write(
        Capture(title="c", entity_type="claim", content="c",
                links=[{"predicate": "about", "target": "kei-proxy"},
                       {"predicate": "derived_from",
                        "target": "imported/herdr-docs"}],
                provenance=Provenance()),
        vocab,
    )


def test_range_check_skipped_when_vocabulary_lacks_the_predicate(tmp_path: Path):
    inbox = make_inbox(tmp_path)
    # a legacy tbox without part_of: the auto part_of link is kept (PR 7's
    # NEVER_FATAL rule) and the range check must not trip either
    tbox = tmp_path / "tbox.toml"
    tbox.write_text(
        "[entity_types]\n"
        "[entity_types.claim]\n"
        'description = "a claim"\n'
        "[entity_types.handoff]\n"
        'description = "a handoff"\n'
        "[link_predicates]\n"
        "[link_predicates.derived_from]\n"
        'description = "d"\n'
    )
    vocab = load_vocabulary(tbox)
    assert "part_of" not in vocab.link_predicates
    inbox.write(
        Capture(title="h", entity_type="handoff", content="c",
                links=[{"predicate": "part_of", "target": "P-0001"}],
                provenance=Provenance()),
        vocab,
    )
