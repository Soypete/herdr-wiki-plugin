"""Backlog type (PR 7): lifecycle open/picked_up/done/dropped, an optional
`for:` field, organizer stamping, contradiction resolution via an owner
decision's `answers:` link, and the audit checks (stale open backlog, cheap
misclassification advisories, open contradictions).
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import haikei_wiki.cli as cli
from haikei_wiki import organizer
from haikei_wiki.audit import CONF_JUDGMENT, run_audit
from haikei_wiki.backlog import add as backlog_add
from haikei_wiki.capture import Capture, CaptureInbox
from haikei_wiki.context import Provenance
from haikei_wiki.lifecycle import page_status
from haikei_wiki.plan_registry import PlanRegistry
from haikei_wiki.vocabulary import STARTER_TBOX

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
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    return wiki


def _capture(wiki: Path, **kw) -> Path:
    return CaptureInbox(wiki).write(
        Capture(provenance=Provenance(), **kw),
        __import__("haikei_wiki.vocabulary", fromlist=["load_vocabulary"]).load_vocabulary(),
    )


def _filed_page(wiki: Path, title: str) -> Path:
    """The organized page for a record title.

    organize v2 names pages by capture id, so tests resolve the filed page
    through the processed record; the old slug lives on only as an alias.
    """
    for p in sorted((wiki / "inbox" / "processed").glob("*.json")):
        rec = json.loads(p.read_text())
        if str(rec.get("title", "")).startswith(title):
            return wiki / "wiki" / rec["entity_type"] / f"{rec['id']}.md"
    raise AssertionError(f"no processed record titled {title!r}")


# --- backlog add / list / set ---------------------------------------------------


def test_backlog_add_creates_pending_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    rc = cli.main(
        ["backlog", "add", "--title", "wire up the deploy hook",
         "--content", "the hook is unwired", "--for", "P-0001"]
    )
    assert rc == 0
    out = capsys.readouterr().out.strip()
    path = wiki / "inbox" / Path(out).name
    record = json.loads(path.read_text())
    assert record["entity_type"] == "backlog"
    assert record["backlog_status"] == "open"
    assert record["for"] == "P-0001"


def test_backlog_add_requires_title_and_content(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    assert cli.main(["backlog", "add", "--title", "x", "--content", " "]) == 2


def test_backlog_list_shows_pending_and_organized(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    cli.main(["backlog", "add", "--title", "first item", "--content", "c1"])
    cli.main(["backlog", "add", "--title", "second item", "--content", "c2",
              "--for", "P-0002"])
    organizer.organize(wiki_path=wiki)
    cli.main(["backlog", "add", "--title", "third item", "--content", "c3"])
    rc = cli.main(["backlog", "list"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "first item" in out and "second item" in out and "third item" in out
    assert "open" in out
    assert "for=P-0002" in out
    assert "inbox:" in out  # pending item shown as an inbox ref
    assert "wiki/backlog/" in out  # organized item shown as a page ref


def test_backlog_set_pending_record(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    cli.main(["backlog", "add", "--title", "an item", "--content", "c"])
    ref = capsys.readouterr().out.strip()  # inbox path
    rc = cli.main(["backlog", "set", ref, "picked_up"])
    assert rc == 0
    record = json.loads(Path(ref).read_text())
    assert record["backlog_status"] == "picked_up"


def test_backlog_set_organized_page(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    cli.main(["backlog", "add", "--title", "page item", "--content", "c"])
    organizer.organize(wiki_path=wiki)
    page = _filed_page(wiki, "page item")
    assert page.exists()
    rel = page.relative_to(wiki).as_posix()
    assert cli.main(["backlog", "set", rel, "done"]) == 0
    assert page_status(page) == "done"


def test_backlog_set_rejects_unknown_state(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    cli.main(["backlog", "add", "--title", "an item", "--content", "c"])
    ref = capsys.readouterr().out.strip()
    assert cli.main(["backlog", "set", ref, "shipped"]) == 2


def test_backlog_set_rejects_unknown_ref(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    assert cli.main(["backlog", "set", "wiki/backlog/nope.md", "done"]) == 2


def test_backlog_list_json(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    rc = cli.main(["backlog", "add", "--title", "json item", "--content", "c"])
    assert rc == 0, capsys.readouterr().err
    capsys.readouterr()  # drain the add's inbox path line
    assert cli.main(["backlog", "list", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 1
    assert items[0]["status"] == "open"
    assert items[0]["title"] == "json item"


# --- organizer stamping -----------------------------------------------------------


def test_organize_stamps_backlog_status(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(
        wiki,
        title="stamped item",
        entity_type="backlog",
        content="c",
        extra={"backlog_status": "picked_up"},
    )
    organizer.organize(wiki_path=wiki)
    page = _filed_page(wiki, "stamped item")
    assert page_status(page) == "picked_up"


def test_organize_stamps_backlog_default_open(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(wiki, title="default open", entity_type="backlog", content="c")
    organizer.organize(wiki_path=wiki)
    assert page_status(_filed_page(wiki, "default open")) == "open"


def test_organize_carries_for_to_frontmatter(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(
        wiki,
        title="item with for",
        entity_type="backlog",
        content="c",
        extra={"backlog_status": "open", "for": "P-0007"},
    )
    organizer.organize(wiki_path=wiki)
    page = _filed_page(wiki, "item with for")
    fields, _, _ = __import__(
        "haikei_wiki.lifecycle", fromlist=["parse_frontmatter"]
    ).parse_frontmatter(page.read_text())
    assert fields.get("for") == "P-0007"
    assert fields.get("status") == "open"


def test_organize_stamps_contradiction_open(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(
        wiki,
        title="caching fight",
        entity_type="contradiction",
        content="two claims disagree",
        links=[{"predicate": "contradicts", "target": "wiki/claims/old.md"}],
    )
    organizer.organize(wiki_path=wiki)
    page = _filed_page(wiki, "caching fight")
    assert page.exists()
    assert page_status(page) == "open"


def test_answers_link_resolves_contradiction(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(
        wiki, title="caching fight", entity_type="contradiction", content="dispute"
    )
    organizer.organize(wiki_path=wiki)
    page = _filed_page(wiki, "caching fight")
    assert page_status(page) == "open"
    # owner decision: an answers link to the contradiction resolves it
    # (the slug target resolves through the alias map organize v2 keeps)
    _capture(
        wiki,
        title="owner call",
        entity_type="decision",
        content="we keep the cache",
        links=[{"predicate": "answers", "target": "wiki/contradiction/caching-fight.md"}],
    )
    organizer.organize(wiki_path=wiki)
    assert page_status(page) == "resolved"


def test_only_a_decision_resolves_contradiction(tmp_path, monkeypatch):
    """PR 7 review: any record with an answers link used to resolve one -
    the rule is that a DECISION resolves it. An ack or a handoff must not."""
    for non_decision in ("ack", "handoff"):
        base = tmp_path / non_decision
        base.mkdir()
        wiki = _isolate(base, monkeypatch)
        _capture(
            wiki, title="the fight", entity_type="contradiction", content="dispute"
        )
        organizer.organize(wiki_path=wiki)
        page = _filed_page(wiki, "the fight")
        assert page_status(page) == "open"
        _capture(
            wiki,
            title=f"a {non_decision} answering",
            entity_type=non_decision,
            content="receipt",
            links=[{"predicate": "answers", "target": "wiki/contradiction/the-fight.md"}],
        )
        organizer.organize(wiki_path=wiki)
        assert page_status(page) == "open", non_decision


def test_resolve_builds_graph_at_most_once_per_pass(tmp_path, monkeypatch):
    """PR 7 review: _resolve_contradictions used to build the full link graph
    for every record with an answers link - on 4k pages that repeats a full
    build many times per organize. At most once per pass, and only when a
    decision actually carries an answers link."""
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    _capture(wiki, title="fight one", entity_type="contradiction", content="a")
    _capture(wiki, title="fight two", entity_type="contradiction", content="b")
    organizer.organize(wiki_path=wiki)
    for i, fight in enumerate(("fight-one", "fight-two")):
        _capture(
            wiki,
            title=f"ruling {i}",
            entity_type="decision",
            content="settled",
            links=[{"predicate": "answers", "target": f"wiki/contradiction/{fight}.md"}],
        )
    calls = []
    real_build = graph_mod.build_graph

    def counting(*a, **kw):
        calls.append(1)
        return real_build(*a, **kw)

    monkeypatch.setattr(graph_mod, "build_graph", counting)
    organizer.organize(wiki_path=wiki)
    assert len(calls) == 1
    assert page_status(_filed_page(wiki, "fight one")) == "resolved"
    assert page_status(_filed_page(wiki, "fight two")) == "resolved"

    # no decision-with-answers in the pass: the graph is never built
    calls.clear()
    _capture(wiki, title="plain decision", entity_type="decision", content="c")
    organizer.organize(wiki_path=wiki)
    assert calls == []


# --- audit checks -------------------------------------------------------------------


def _backlog_page(wiki: Path, name: str, status: str, created: datetime) -> Path:
    d = wiki / "wiki" / "backlog"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text(
        "---\n"
        f"title: {name[:-3]}\n"
        "category: backlog\n"
        f"created: {created.isoformat()}\n"
        f"status: {status}\n"
        "---\n\nbody\n"
    )
    return p


def test_audit_lists_stale_open_backlog(tmp_path):
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    old = datetime.now(timezone.utc) - timedelta(days=30)
    _backlog_page(wiki, "old-open.md", "open", old)
    _backlog_page(wiki, "old-done.md", "done", old)
    fresh = datetime.now(timezone.utc)
    _backlog_page(wiki, "fresh-open.md", "open", fresh)
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[])
    stale = [f for f in report.findings if f.check == "stale_open_backlog"]
    assert len(stale) == 1
    assert "old-open" in stale[0].page


def test_audit_open_contradictions(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(wiki, title="open fight", entity_type="contradiction", content="a")
    _capture(wiki, title="settled fight", entity_type="contradiction", content="b")
    organizer.organize(wiki_path=wiki)
    _capture(
        wiki,
        title="the ruling",
        entity_type="decision",
        content="c",
        links=[{"predicate": "answers", "target": "wiki/contradiction/settled-fight.md"}],
    )
    organizer.organize(wiki_path=wiki)
    report = run_audit(wiki, extra_repo_dirs=[])
    open_ones = [f for f in report.findings if f.check == "open_contradiction"]
    assert len(open_ones) == 1
    assert "open fight" in open_ones[0].evidence  # title carried for id-named pages
    assert open_ones[0].confidence == CONF_JUDGMENT


def test_audit_misclassification_advisory(tmp_path, monkeypatch):
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    d = wiki / "wiki" / "claim"
    d.mkdir(parents=True)
    (d / "todo-ish.md").write_text(
        "---\ntitle: todo-ish\ncategory: claim\ncreated: 2026-12-01T00:00:00+00:00\n"
        "---\n\nTODO: wire the deploy hook\n"
    )
    report = run_audit(wiki, extra_repo_dirs=[])
    hits = [f for f in report.findings if f.check == "possible_misclassification"]
    assert len(hits) == 1
    assert "backlog" in hits[0].evidence


def test_audit_no_misclassification_for_correct_types(tmp_path, monkeypatch):
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    d = wiki / "wiki" / "claim"
    d.mkdir(parents=True)
    (d / "clean.md").write_text(
        "---\ntitle: clean\ncategory: claim\ncreated: 2026-12-01T00:00:00+00:00\n"
        "---\n\nThe parser is pure.\n"
    )
    report = run_audit(wiki, extra_repo_dirs=[])
    assert not [f for f in report.findings if f.check == "possible_misclassification"]


def test_no_misclassification_for_handoff_mentioning_blocked_by(tmp_path, monkeypatch):
    """PR 7 review: 64 of 66 real hits were handoffs whose body says what
    blocked the work - under the owner's definition a handoff may well say
    that. The handoff->blocker rule is gone."""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    d = wiki / "wiki" / "handoff"
    d.mkdir(parents=True)
    (d / "minutes.md").write_text(
        "---\ntitle: minutes\ncategory: handoff\ncreated: 2026-12-01T00:00:00+00:00\n"
        "---\n\nTask 2 done; task 3 was blocked by the pending credential rotation.\n"
    )
    report = run_audit(wiki, extra_repo_dirs=[])
    assert not [f for f in report.findings if f.check == "possible_misclassification"]


# --- backlog add provenance (parity with capture) -------------------------------


def _backlog_env(tmp_path, monkeypatch, session="v2", pane="w9:p1", workspace="w9"):
    """CLI env for backlog add: a wiki, a config dir, herdr session context."""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    monkeypatch.delenv("WIKI_PLAN", raising=False)
    monkeypatch.delenv("HERDR_PLUGIN_CONTEXT_JSON", raising=False)
    monkeypatch.delenv("HERDR_BIN_PATH", raising=False)  # no agent resolution
    monkeypatch.delenv("HERDR_TAB_ID", raising=False)
    for name, value in (
        ("HERDR_SESSION", session),
        ("HERDR_PANE_ID", pane),
        ("HERDR_WORKSPACE_ID", workspace),
    ):
        if value:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)
    return wiki


def _backlog_records(wiki: Path) -> list[dict]:
    return [
        json.loads(p.read_text())
        for p in sorted((wiki / "inbox").glob("*.json"))
        if json.loads(p.read_text()).get("entity_type") == "backlog"
    ]


def test_backlog_add_accepts_links_and_provenance(tmp_path, monkeypatch):
    """add() passes provenance and links straight into the capture record."""
    wiki = _isolate(tmp_path, monkeypatch)
    # A real plan: part_of targets must resolve (capture-time range check).
    plan_id = PlanRegistry(wiki).start("item plan", session=None, bind=False)[0].plan_id
    path = backlog_add(
        wiki,
        title="item",
        content="c",
        provenance=Provenance(pane="w9:p1", session="v2"),
        links=[{"predicate": "part_of", "target": plan_id}],
    )
    rec = json.loads(path.read_text())
    assert rec["provenance"]["pane"] == "w9:p1"
    assert rec["provenance"]["session"] == "v2"
    assert rec["links"] == [{"predicate": "part_of", "target": plan_id}]


def test_cli_backlog_add_records_provenance(tmp_path, monkeypatch, capsys):
    """backlog add used to write an empty Provenance(); it must match capture."""
    wiki = _backlog_env(tmp_path, monkeypatch)
    assert cli.main(["backlog", "add", "--title", "b1", "--content", "c"]) == 0
    capsys.readouterr()
    (rec,) = _backlog_records(wiki)
    prov = rec["provenance"]
    assert prov["pane"] == "w9:p1"
    assert prov["session"] == "v2"
    assert prov["workspace"] == "w9"


def test_cli_backlog_add_links_part_of_session_plan(tmp_path, monkeypatch, capsys):
    """A session bound to a plan: backlog add links part_of like capture does."""
    wiki = _backlog_env(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "the plan", "--content", "c"]) == 0
    capsys.readouterr()
    assert cli.main(["backlog", "add", "--title", "b1", "--content", "c"]) == 0
    capsys.readouterr()
    (rec,) = _backlog_records(wiki)
    assert {"predicate": "part_of", "target": "P-0001"} in rec["links"]
    assert rec["provenance"]["plan_id"] == "P-0001"


def test_cli_backlog_add_explicit_plan_and_no_plan(tmp_path, monkeypatch, capsys):
    """--plan links explicitly (no session needed); --no-plan suppresses."""
    wiki = _backlog_env(tmp_path, monkeypatch, session=None)
    assert cli.main(["plan", "start", "--title", "the plan", "--content", "c", "--no-bind"]) == 0
    capsys.readouterr()
    assert (
        cli.main(["backlog", "add", "--title", "a", "--content", "c", "--plan", "P-0001"])
        == 0
    )
    assert cli.main(["backlog", "add", "--title", "b", "--content", "c", "--no-plan"]) == 0
    capsys.readouterr()
    a, b = _backlog_records(wiki)
    assert a["title"] == "a"
    assert {"predicate": "part_of", "target": "P-0001"} in a["links"]
    assert a["provenance"]["plan_id"] == "P-0001"
    assert b["title"] == "b"
    assert b["links"] == []
    assert "plan_id" not in b["provenance"]  # as_dict() drops None values


def test_cli_backlog_add_unknown_plan_is_rejected(tmp_path, monkeypatch, capsys):
    """--plan P-0404 names no plan: REJECTED, exit 2, nothing written."""
    wiki = _backlog_env(tmp_path, monkeypatch, session=None)
    rc = cli.main(["backlog", "add", "--title", "x", "--content", "c", "--plan", "P-0404"])
    assert rc == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("REJECTED:")
    assert list((wiki / "inbox").glob("*.json")) == []
