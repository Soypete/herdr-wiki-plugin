"""Graph traversal, search expansion and plan filters (L2).

Node ids are page paths relative to the wiki root (``wiki/decision/x.md``) or
inbox record refs (``inbox:<id>``, ``inbox:processed:<id>``). Edges come from
page wikilinks and capture links and carry predicates; traversal follows the
vocabulary inverses (``part_of`` <-> ``has_part``) so a plan page reaches its
captures and search can expand a hit into its linked neighbourhood.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import haikei_wiki.cli as cli
from haikei_wiki.adapter import LLMWikiAdapter
from haikei_wiki.audit import run_audit
from haikei_wiki.plan_registry import PlanRegistry

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "haikei_wiki" / "starter_tbox.toml"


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


def _capture(wiki, title, etype, content, links=(), plan=None):
    args = ["capture", "--title", title, "--type", etype, "--content", content]
    for link in links:
        args += ["--link", link]
    if plan:
        args += ["--plan", plan]
    assert cli.main(args) == 0


def _record_id(wiki, title):
    for p in sorted((wiki / "inbox").glob("*.json")):
        rec = json.loads(p.read_text())
        if rec["title"] == title or rec["title"].endswith(" " + title):
            return rec["id"]
    raise AssertionError(f"no inbox record titled {title!r}")


def _page_ref(wiki, title_prefix):
    """The wiki-relative path of an organized page by record title.

    organize v2 names pages by capture id, so tests resolve the filed page
    through the processed record (the alias map keeps old slugs working for
    users, not for tests that must be deterministic).
    """
    for p in sorted((wiki / "inbox" / "processed").glob("*.json")):
        rec = json.loads(p.read_text())
        if str(rec.get("title", "")).startswith(title_prefix):
            return f"wiki/{rec['entity_type']}/{rec['id']}.md"
    raise AssertionError(f"no processed record titled {title_prefix!r}")


def _plan_page(wiki):
    return next((wiki / "wiki" / "plan").glob("*.md")).relative_to(wiki).as_posix()


def _page(wiki, cat, slug, body, links=()):
    """Hand-write a wiki page; links are (predicate, target) pairs."""
    p = wiki / "wiki" / cat / f"{slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    text = body
    if links:
        text += "\n\n## Links\n\n" + "\n".join(
            f"- {pred}: [[{target}]]" for pred, target in links
        )
    p.write_text(text)
    return f"wiki/{cat}/{slug}.md"


def _organize(wiki):
    assert cli.main(["organize"]) == 0


# --- organized capture ids resolve to their pages (PR 58 review fix 4) ---------


def test_graph_resolves_organized_inbox_id_to_its_page(tmp_path, monkeypatch):
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    _capture(wiki, "Filing target", "claim", "the body")
    rid = _record_id(wiki, "Filing target")
    _organize(wiki)
    page_ref = _page_ref(wiki, "Filing target")
    _page(wiki, "decision", "hop-b", "# b\n")
    page_file = wiki / page_ref
    page_file.write_text(page_file.read_text() + "\n## Links\n\n- relates_to: [[decision/hop-b]]\n")

    g = graph_mod.build_graph(wiki)
    # the organized id now IS the page: one node, not record + page
    assert graph_mod.resolve_ref(g, f"inbox:{rid}") == page_ref
    assert graph_mod.resolve_ref(g, f"inbox:processed:{rid}") == page_ref
    assert f"inbox:processed:{rid}" not in g.nodes
    hits = graph_mod.bfs(g, f"inbox:{rid}", depth=1)
    assert hits == graph_mod.bfs(g, page_ref, depth=1)
    assert any(h.ref == "wiki/decision/hop-b.md" for h in hits)


def test_graph_keeps_processed_node_when_no_page_exists(tmp_path, monkeypatch):
    """Pre-L5 processed records (filed under slugs or never filed) stay nodes."""
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    processed = wiki / "inbox" / "processed"
    processed.mkdir(parents=True)
    rid = "20261001T144448933485-old9"
    (processed / f"{rid}.json").write_text(json.dumps({
        "id": rid, "title": "old handoff", "entity_type": "handoff",
        "content": "old", "links": [], "created_at": "2026-10-01T14:44:48",
    }))
    g = graph_mod.build_graph(wiki)
    assert graph_mod.resolve_ref(g, f"inbox:{rid}") == f"inbox:processed:{rid}"
    assert f"inbox:processed:{rid}" in g.nodes


# --- pre-L5 pages keep resolvable [[inbox:]] links (PR 58 review fix 5) --------


def test_pre_l5_page_inbox_links_resolve_when_shown_and_walked(
    tmp_path, monkeypatch, capsys
):
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    processed = wiki / "inbox" / "processed"
    processed.mkdir(parents=True)
    rid = "20261001T144448933485-old1"
    (processed / f"{rid}.json").write_text(json.dumps({
        "id": rid, "title": "old decision", "entity_type": "decision",
        "content": "the old decision text", "links": [],
        "created_at": "2026-10-01T14:44:48",
    }))
    # a pre-L5 page: slug filename, [[inbox:<id>]] link left as written
    page = wiki / "wiki" / "decision" / "old-summary.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(
        "---\ntitle: old summary\ncategory: decision\ncreated: 2026-10-01\n---\n\n"
        f"See [[inbox:{rid}|the old decision]].\n"
    )

    # shown: the link stays and the target resolves to the processed record
    rc = cli.main(["show", "decision/old-summary"])
    assert rc == 0
    assert f"[[inbox:{rid}" in capsys.readouterr().out
    rc = cli.main(["show", f"inbox:{rid}"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "the old decision text" in out
    assert f"inbox:processed:{rid}" in out

    # walked: bfs from the page reaches the record node
    g = graph_mod.build_graph(wiki)
    hits = graph_mod.bfs(g, "wiki/decision/old-summary.md", depth=1)
    assert any(h.ref == f"inbox:processed:{rid}" for h in hits)


# --- graph traversal ----------------------------------------------------------


def test_graph_walks_wikilinks_with_depth_and_predicates(tmp_path, monkeypatch):
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    a = _page(wiki, "handoff", "hop-a", "# a\n", links=[("relates_to", "decision/hop-b")])
    _page(wiki, "decision", "hop-b", "# b\n", links=[("answers", "wiki/decision/hop-c.md")])
    _page(wiki, "decision", "hop-c", "# c\n")

    g = graph_mod.build_graph(wiki)
    hits = graph_mod.bfs(g, a, depth=2)
    depth = {h.ref: h.depth for h in hits}
    via = {h.ref: h.via for h in hits}
    assert depth["wiki/decision/hop-b.md"] == 1
    assert via["wiki/decision/hop-b.md"] == "relates_to"
    # second hop honours the target spelling used in the link (full path)
    assert depth["wiki/decision/hop-c.md"] == 2
    assert via["wiki/decision/hop-c.md"] == "answers"


def test_graph_reaches_plan_through_part_of_and_inverse(tmp_path, monkeypatch):
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "tasks", "--no-bind"]) == 0
    _capture(wiki, "cap one", "claim", "one body", links=["part_of:P-0001"])
    _capture(wiki, "cap two", "claim", "two body", links=["part_of:P-0001"])
    _organize(wiki)
    plan_page = _plan_page(wiki)
    cap_one = _page_ref(wiki, "cap one")
    cap_two = _page_ref(wiki, "cap two")

    g = graph_mod.build_graph(wiki)
    # forward: a capture reaches its plan via part_of
    hits = graph_mod.bfs(g, cap_one, depth=1)
    plan_hits = [h for h in hits if h.ref == plan_page]
    assert plan_hits and plan_hits[0].via == "part_of"
    # inverse: the plan page reaches its captures via has_part
    hits = graph_mod.bfs(g, plan_page, depth=1)
    via = {h.ref: h.via for h in hits}
    assert via[cap_one] == "has_part"
    assert via[cap_two] == "has_part"


def test_graph_traverses_inbox_record_links(tmp_path, monkeypatch):
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    _capture(wiki, "the request", "blocker", "please fix zebra")
    req_id = _record_id(wiki, "the request")
    _capture(wiki, "the fix", "handoff", "zebra handled", links=[f"answers:inbox:{req_id}"])

    g = graph_mod.build_graph(wiki)
    hits = graph_mod.bfs(g, f"inbox:{_record_id(wiki, 'the fix')}", depth=1)
    via = {h.ref: h.via for h in hits}
    assert via[f"inbox:{req_id}"] == "answers"


def test_graph_bfs_is_cycle_safe_and_deterministic(tmp_path, monkeypatch):
    from haikei_wiki import graph as graph_mod

    wiki = _isolate(tmp_path, monkeypatch)
    a = _page(wiki, "handoff", "cyc-a", "# a\n", links=[("relates_to", "handoff/cyc-b")])
    b = _page(wiki, "handoff", "cyc-b", "# b\n", links=[("relates_to", "handoff/cyc-a")])
    g = graph_mod.build_graph(wiki)
    hits = graph_mod.bfs(g, a, depth=5)
    assert [h.ref for h in hits] == [b]
    # unknown roots and unresolvable refs are errors, not silent empty walks
    with pytest.raises(graph_mod.GraphError):
        graph_mod.bfs(g, "wiki/handoff/nope.md", depth=1)


# --- explain_path -------------------------------------------------------------


def test_explain_path_counts_real_inbound_hops(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _capture(wiki, "deploy blocker", "blocker", "deploy failing")
    _organize(wiki)
    blocker_page = str(next((wiki / "wiki" / "blocker").glob("*.md")).relative_to(wiki))
    _capture(wiki, "rollback decision", "decision", "we rollback", links=[f"answers:{blocker_page}"])
    _organize(wiki)

    exp = LLMWikiAdapter(wiki).explain_path(blocker_page)
    assert exp.total_hops >= 1
    assert exp.steps, "explain_path must list the inbound steps, not return 0 hops"
    step = exp.steps[0]
    assert step["from"] == _page_ref(wiki, "rollback decision")
    assert step["predicate"] == "answers"
    assert step["to"] == blocker_page


def test_explain_path_zero_hops_when_orphan(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _page(wiki, "notes", "lonely", "# lonely\n")
    exp = LLMWikiAdapter(wiki).explain_path("wiki/notes/lonely.md")
    assert exp.total_hops == 0
    assert exp.steps == []


# --- search expansion and filters ---------------------------------------------


def test_search_expand_adds_linked_neighbours(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "plan body", "--no-bind"]) == 0
    _capture(wiki, "cap one", "claim", "unique zebra body", links=["part_of:P-0001"])
    _organize(wiki)
    plan_page = _plan_page(wiki)
    capsys.readouterr()  # drain capture/organize output

    assert cli.main(["search", "zebra", "--expand", "1", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    rows = out["results"]
    # search rows carry absolute paths; the graph links are wiki-relative
    assert rows and rows[0]["path"].endswith(_page_ref(wiki, "cap one"))
    links = rows[0]["links"]
    assert any(
        l["path"] == plan_page and l["via"] == "part_of"
        for l in links
    )

    assert cli.main(["search", "zebra", "--expand", "1"]) == 0
    text = capsys.readouterr().out
    assert "via part_of" in text
    assert plan_page in text


def test_search_type_and_status_filters(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(
        ["plan", "start", "--title", "ship v2", "--content", "plan body zebra", "--no-bind", "--ttl", "1h"]
    ) == 0
    _capture(wiki, "cap one", "claim", "unique zebra body")
    _organize(wiki)
    plan_page = _plan_page(wiki)

    # active plan: type+status filter selects the plan page only
    capsys.readouterr()
    assert cli.main(["search", "zebra", "--type", "plan", "--status", "active", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert [Path(r["path"]).name for r in rows] == [Path(plan_page).name]

    # backdate the plan, let the organize sweep expire it, re-file status
    reg = PlanRegistry(wiki)
    rec = reg.get("P-0001")
    rec.expires_at = "2020-01-01T00:00:00+00:00"
    reg._write(rec)
    _organize(wiki)

    capsys.readouterr()
    assert cli.main(["search", "zebra", "--type", "plan", "--status", "expired", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert [Path(r["path"]).name for r in rows] == [Path(plan_page).name]
    assert cli.main(["search", "zebra", "--type", "plan", "--status", "active", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["results"] == []


def test_search_plan_filter(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "quartz plan body", "--no-bind"]) == 0
    assert cli.main(["plan", "start", "--title", "other", "--content", "other body", "--no-bind"]) == 0  # P-0002
    _capture(wiki, "in plan", "claim", "zebra in plan", links=["part_of:P-0001"])
    _capture(wiki, "outside plan", "claim", "zebra outside", links=["part_of:P-0002"])
    _organize(wiki)

    capsys.readouterr()
    assert cli.main(["search", "zebra", "--plan", "P-0001", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert [Path(r["path"]).name for r in rows] == [Path(_page_ref(wiki, "in plan")).name]

    # the plan page itself also matches its own plan filter
    capsys.readouterr()
    assert cli.main(["search", "quartz", "--plan", "P-0001", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    p1_page = next(
        p.relative_to(wiki).as_posix()
        for p in sorted((wiki / "wiki" / "plan").glob("*.md"))
        if "plan_id: P-0001" in p.read_text()
    )
    assert [Path(r["path"]).name for r in rows] == [Path(p1_page).name]


# --- graph CLI ----------------------------------------------------------------


def test_cli_graph_command(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    a = _page(wiki, "handoff", "hop-a", "# a\n", links=[("relates_to", "decision/hop-b")])
    _page(wiki, "decision", "hop-b", "# b\n")

    assert cli.main(["graph", a, "--depth", "1", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["root"] == a
    assert [n["ref"] for n in out["nodes"]] == ["wiki/decision/hop-b.md"]
    assert out["nodes"][0]["via"] == "relates_to"
    assert out["nodes"][0]["depth"] == 1

    assert cli.main(["graph", a, "--depth", "1"]) == 0
    text = capsys.readouterr().out
    assert "wiki/decision/hop-b.md" in text and "via relates_to" in text

    # unknown root is a clean error
    assert cli.main(["graph", "wiki/handoff/nope.md"]) == 2


# --- audit checks -------------------------------------------------------------


def test_audit_flags_expired_plans(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(
        ["plan", "start", "--title", "ship v2", "--content", "tasks", "--no-bind", "--ttl", "1h"]
    ) == 0
    reg = PlanRegistry(wiki)
    rec = reg.get("P-0001")
    rec.expires_at = "2020-01-01T00:00:00+00:00"
    reg._write(rec)

    report = run_audit(wiki, repos={}, gh=None)
    assert any(
        f.check == "expired_plans" and "P-0001" in f.page for f in report.findings
    )


def test_audit_flags_handoffs_without_plan(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "tasks", "--no-bind"]) == 0
    _capture(wiki, "loose handoff", "handoff", "take this")
    _capture(wiki, "bound handoff", "handoff", "take that", plan="P-0001")
    _organize(wiki)

    report = run_audit(wiki, repos={}, gh=None)
    loose = [f for f in report.findings if f.check == "handoffs_without_plan"]
    assert len(loose) == 1
    assert "loose" in loose[0].page or "loose" in loose[0].evidence


# --- plan pages: unstamped == active (same rule as wiki plan status) ----------


def test_search_unstamped_plan_page_is_active(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    page = wiki / "wiki" / "plan" / "p-legacy-manual.md"
    page.parent.mkdir(parents=True)
    page.write_text("# legacy plan\n\n- [ ] do the thing\n")

    # unstamped plan page: reported active and matched by --status active
    capsys.readouterr()
    assert cli.main(["search", "legacy", "--type", "plan", "--status", "active", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert [Path(r["path"]).name for r in rows] == ["p-legacy-manual.md"]
    assert rows[0]["status"] == "active"

    # once completed is stamped it no longer matches active, but matches completed
    page.write_text(
        "---\ntitle: legacy plan\ncategory: plan\nstatus: completed\n---\n# legacy plan\n"
    )
    capsys.readouterr()
    assert cli.main(["search", "legacy", "--type", "plan", "--status", "active", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["results"] == []
    assert cli.main(["search", "legacy", "--type", "plan", "--status", "completed", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert [Path(r["path"]).name for r in rows] == ["p-legacy-manual.md"]
    assert rows[0]["status"] == "completed"


def test_search_filters_apply_before_truncation(tmp_path, monkeypatch, capsys):
    """A rare type must survive --type even when ranked below top_k."""
    wiki = _isolate(tmp_path, monkeypatch)
    d = wiki / "wiki" / "claim"
    d.mkdir(parents=True)
    # 60 pages matching the query; the plan page is among them (rank last is
    # not guaranteed, so just ensure it is present in a large candidate set).
    for i in range(60):
        (d / f"bulk-{i:03d}.md").write_text(
            f"---\ntitle: bulk {i}\ncategory: claim\n---\nwombattracker note {i}\n"
        )
    plan_dir = wiki / "wiki" / "plan"
    plan_dir.mkdir()
    (plan_dir / "p-0042-wombat-plan.md").write_text(
        "---\ntitle: wombat plan\ncategory: plan\nplan_id: P-0042\n---\n"
        "wombattracker rollout plan\n"
    )

    capsys.readouterr()
    assert cli.main(["search", "wombattracker", "--type", "plan", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert [Path(r["path"]).name for r in rows] == ["p-0042-wombat-plan.md"]

    # and the unfiltered search still truncates to top_k (default 10), now
    # dominated by bulk pages
    assert cli.main(["search", "wombattracker", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["results"]
    assert len(rows) == 10
