"""Plan CLI and organize integration: capture part_of, lifecycle verbs, sync."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from haikei_wiki import cli
from haikei_wiki.plan_registry import PlanRegistry

STARTER = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"


# --- CLI --------------------------------------------------------------------


def _cli_env(tmp_path, monkeypatch, session="v2"):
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
    if session:
        monkeypatch.setenv("HERDR_SESSION", session)
    else:
        monkeypatch.delenv("HERDR_SESSION", raising=False)
    return wiki


def _records(wiki):
    return [json.loads(p.read_text()) for p in sorted((wiki / "inbox").glob("*.json"))]


def test_cli_plan_start_captures_plan_and_capture_links_part_of(tmp_path, monkeypatch, capsys):
    wiki = _cli_env(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "- [ ] a\n- [ ] b"]) == 0
    assert "P-0001" in capsys.readouterr().out
    plan_rec = _records(wiki)[0]
    assert plan_rec["entity_type"] == "plan"
    assert plan_rec["title"] == "P-0001 ship v2"
    assert plan_rec["plan"]["plan_id"] == "P-0001"
    assert plan_rec["provenance"]["session"] == "v2"

    assert cli.main(["capture", "--title", "h", "--type", "handoff", "--content", "c"]) == 0
    rec = [r for r in _records(wiki) if r["entity_type"] == "handoff"][0]
    assert {"predicate": "part_of", "target": "P-0001"} in rec["links"]
    assert rec["provenance"]["plan_id"] == "P-0001"
    assert rec["provenance"]["session"] == "v2"


def test_cli_capture_no_plan_and_explicit_plan(tmp_path, monkeypatch):
    wiki = _cli_env(tmp_path, monkeypatch)
    cli.main(["plan", "start", "--title", "a", "--content", "x"])
    cli.main(["capture", "--title", "n", "--type", "claim", "--content", "c", "--no-plan"])
    rec = [r for r in _records(wiki) if r["title"] == "n"][0]
    assert rec["links"] == []
    assert cli.main(["capture", "--title", "m", "--type", "claim", "--content", "c", "--plan", "P-0404"]) == 2


def test_cli_capture_does_not_duplicate_an_explicit_part_of(tmp_path, monkeypatch):
    wiki = _cli_env(tmp_path, monkeypatch)
    cli.main(["plan", "start", "--title", "a", "--content", "x"])
    cli.main(["capture", "--title", "n", "--type", "claim", "--content", "c", "--link", "part_of:P-0001"])
    rec = [r for r in _records(wiki) if r["title"] == "n"][0]
    assert rec["links"].count({"predicate": "part_of", "target": "P-0001"}) == 1


def test_cli_capture_skips_link_when_vocab_lacks_part_of(tmp_path, monkeypatch, capsys):
    wiki = _cli_env(tmp_path, monkeypatch)
    cfg = Path(str(tmp_path / "cfg" / "tbox.toml"))
    cfg.write_text(
        "\n".join(
            ln for ln in STARTER.read_text().splitlines()
            if not ln.startswith("part_of =") and "predicate_axioms.part_of" not in ln
            and not ln.startswith('range = ["plan"]') and not ln.startswith('inverse = "has_part"')
        )
    )
    cli.main(["plan", "start", "--title", "a", "--content", "x"])
    capsys.readouterr()
    assert cli.main(["capture", "--title", "n", "--type", "claim", "--content", "c"]) == 0
    rec = [r for r in _records(wiki) if r["title"] == "n"][0]
    assert rec["links"] == []
    assert rec["provenance"]["plan_id"] == "P-0001"
    assert "migrate vocabulary" in capsys.readouterr().err


def test_cli_plan_start_replace_adds_supersedes_link(tmp_path, monkeypatch):
    wiki = _cli_env(tmp_path, monkeypatch)
    cli.main(["plan", "start", "--title", "a", "--content", "x"])
    assert cli.main(["plan", "start", "--title", "b", "--content", "y"]) == 2
    assert cli.main(["plan", "start", "--title", "b", "--content", "y", "--replace"]) == 0
    rec = [r for r in _records(wiki) if r["title"] == "P-0002 b"][0]
    assert {"predicate": "supersedes", "target": "P-0001"} in rec["links"]


def test_cli_plan_lifecycle_verbs_accept_plan_ids(tmp_path, monkeypatch, capsys):
    _cli_env(tmp_path, monkeypatch)
    cli.main(["plan", "start", "--title", "a", "--content", "- [ ] open task"])
    capsys.readouterr()
    assert cli.main(["plan", "status"]) == 0
    out = capsys.readouterr().out
    assert "P-0001" in out and "open task" in out and "v2" in out
    assert cli.main(["plan", "complete", "P-0001"]) == 0
    assert cli.main(["plan", "status"]) == 0
    assert "P-0001" not in capsys.readouterr().out


def test_cli_plan_show_lists_part_of_records(tmp_path, monkeypatch, capsys):
    _cli_env(tmp_path, monkeypatch)
    cli.main(["plan", "start", "--title", "a", "--content", "x"])
    cli.main(["capture", "--title", "worker done", "--type", "handoff", "--content", "c"])
    cli.main(["capture", "--title", "stuck", "--type", "blocker", "--content", "c"])
    capsys.readouterr()
    assert cli.main(["plan", "show", "P-0001", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["plan"]["plan_id"] == "P-0001"
    assert sorted(r["title"] for r in data["records"]) == ["stuck", "worker done"]


# --- verbs that need a page ---------------------------------------------


@pytest.mark.parametrize("verb", ["show", "bind", "extend", "active", "complete", "interrupt", "archive"])
def test_cli_plan_verb_without_page_is_a_usage_error(tmp_path, monkeypatch, capsys, verb):
    """plan <verb> without a page is one argparse-style error, exit 2.

    One test per verb that needs a page (bug 2026-12-15: active/complete/
    interrupt/archive crashed with a TypeError traceback, extend/bind printed
    'no such plan: ' with an empty name, show printed 'no such plan: None').
    """
    _cli_env(tmp_path, monkeypatch)
    for page in (None, ""):
        assert cli.main(["plan", verb] + ([page] if page is not None else [])) == 2, verb
        captured = capsys.readouterr()
        assert captured.out == "", (verb, captured.out)
        assert captured.err == f"wiki plan: error: plan {verb} needs a plan page or id\n", (verb, captured.err)


def test_cli_plan_verbs_without_a_page_still_work(tmp_path, monkeypatch, capsys):
    """status and unbind legitimately run without a page; start is covered above."""
    _cli_env(tmp_path, monkeypatch)
    assert cli.main(["plan", "status"]) == 0
    assert "no active, interrupted or expired plans" in capsys.readouterr().out
    assert cli.main(["plan", "unbind"]) == 0
    assert "no binding" in capsys.readouterr().out


def test_cli_plan_start_outside_herdr_needs_session_or_no_bind(tmp_path, monkeypatch):
    _cli_env(tmp_path, monkeypatch, session=None)
    assert cli.main(["plan", "start", "--title", "a", "--content", "x"]) == 2
    assert cli.main(["plan", "start", "--title", "a", "--content", "x", "--session", "manual"]) == 0
    assert cli.main(["plan", "start", "--title", "b", "--content", "x", "--no-bind"]) == 0


def test_organize_files_plan_page_with_id_and_sweeps_expiry(tmp_path, monkeypatch):
    from haikei_wiki.lifecycle import parse_frontmatter
    from haikei_wiki.organizer import organize

    wiki = _cli_env(tmp_path, monkeypatch)
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    cli.main(["plan", "start", "--title", "ship v2", "--content", "- [ ] a", "--ttl", "7d"])
    organize(wiki)
    # organize v2 (PR 8): the filed page is named by the capture id
    plan_pages = list((wiki / "wiki" / "plan").glob("*.md"))
    assert len(plan_pages) == 1
    page = plan_pages[0]
    fields, _, _ = parse_frontmatter(page.read_text())
    assert fields["plan_id"] == "P-0001"
    assert fields["session"] == "v2"
    assert fields["status"] == "active"
    assert fields["expires_at"]
    # an overdue plan is expired by the organize sweep, page frontmatter too
    reg = PlanRegistry(wiki)
    rec = reg.get("P-0001")
    rec.expires_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    reg._write(rec)
    organize(wiki)
    assert reg.get("P-0001").status == "expired"
    assert parse_frontmatter(page.read_text())[0]["status"] == "expired"


# --- part_of range enforcement (CLI) ----------------------------------------


def test_cli_capture_rejects_part_of_pointing_at_a_claim(tmp_path, monkeypatch, capsys):
    """The live bug: part_of accepted a claim capture id and a handoff page."""
    wiki = _cli_env(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "plans", "--content", "x"]) == 0
    assert cli.main(["capture", "--title", "claim a", "--type", "claim",
                     "--content", "c"]) == 0
    capsys.readouterr()  # drain plan start + capture output
    claim_id = sorted(p.stem for p in (wiki / "inbox").glob("*.json")
                      if json.loads(p.read_text())["entity_type"] == "claim")[0]

    rc = cli.main(["capture", "--title", "h", "--type", "handoff", "--content", "c",
                   "--link", "part_of:" + claim_id])
    assert rc == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("REJECTED:")
    assert "part_of" in captured.err
    # no handoff record was written
    types = [json.loads(p.read_text())["entity_type"] for p in (wiki / "inbox").glob("*.json")]
    assert types.count("handoff") == 0


def test_cli_plan_show_lists_filed_page_after_organize(tmp_path, monkeypatch, capsys):
    """Members used to list as inbox:processed:<id> once organized; the filed
    page path is the useful ref. Pending members keep their inbox ref."""
    from haikei_wiki.organizer import organize

    wiki = _cli_env(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "plans", "--content", "x"]) == 0
    assert cli.main(["capture", "--title", "handoff one", "--type", "handoff",
                     "--content", "c"]) == 0
    organize(wiki)
    assert cli.main(["capture", "--title", "handoff two", "--type", "handoff",
                     "--content", "c"]) == 0  # stays pending

    assert cli.main(["plan", "show", "P-0001"]) == 0
    out = capsys.readouterr().out
    assert "inbox:processed:" not in out
    assert "wiki/handoff/" in out
    assert "inbox:" in out  # the pending member keeps its inbox ref

    assert cli.main(["plan", "show", "P-0001", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    pending = [r for r in data["records"] if r["ref"].startswith("inbox:")]
    filed = [r for r in data["records"] if r["ref"].startswith("wiki/handoff/")]
    assert len(pending) == 1 and len(filed) == 1
    stems = {p.stem for p in (wiki / "inbox" / "processed").glob("*.json")}
    assert filed[0]["ref"].removeprefix("wiki/handoff/").removesuffix(".md") in stems


def test_cli_plan_unbind_without_session_is_a_usage_error(tmp_path, monkeypatch, capsys):
    """plan unbind without a session used to print "session '' unbound"."""
    _cli_env(tmp_path, monkeypatch, session=None)
    assert cli.main(["plan", "unbind"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "plan unbind: no herdr session: run inside herdr or pass --session\n"
    # --session still unbinds
    assert cli.main(["plan", "unbind", "--session", "s1"]) == 0
    assert "no binding" in capsys.readouterr().out
