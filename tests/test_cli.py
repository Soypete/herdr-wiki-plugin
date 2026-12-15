"""CLI + opencode skill: the agent-context lookup path (search/capture)."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import haikei_wiki.cli as cli

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "haikei_wiki" / "starter_tbox.toml"


def _make_wiki(tmp_path: Path) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    return wiki


def _isolate(tmp_path: Path, monkeypatch) -> Path:
    wiki = _make_wiki(tmp_path)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return wiki


def test_cli_capture_valid_lands_in_inbox(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    rc = cli.main(
        [
            "capture",
            "--title",
            "agent note",
            "--type",
            "claim",
            "--content",
            "durable finding",
            "--link",
            "derived_from:imported/x",
        ]
    )
    assert rc == 0
    records = list((wiki / "inbox").glob("*.json"))
    assert len(records) == 1
    rec = json.loads(records[0].read_text())
    assert rec["entity_type"] == "claim"
    assert rec["links"] == [{"predicate": "derived_from", "target": "imported/x"}]


def test_cli_inbox_lists_pending_records_newest_first(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir()
    records = [
        {
            "id": "older-1",
            "title": "Older capture",
            "entity_type": "claim",
            "content": "older body",
            "created_at": "2026-11-14T10:00:00",
        },
        {
            "id": "newer-1",
            "title": "Newer capture",
            "entity_type": "decision",
            "content": "newer body",
            "created_at": "2026-11-15T10:00:00",
        },
    ]
    for record in records:
        (inbox / f"{record['id']}.json").write_text(json.dumps(record))
    processed = inbox / "processed"
    processed.mkdir()
    (processed / "settled.json").write_text(json.dumps(records[0]))

    rc = cli.main(["inbox", "--json"])
    data = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert [row["path"] for row in data["results"]] == [
        "inbox:newer-1",
        "inbox:older-1",
    ]
    assert [row["source"] for row in data["results"]] == ["inbox", "inbox"]
    assert data["results"][0]["title"] == "Newer capture"
    assert data["results"][0]["entity_type"] == "decision"
    assert "newer body" in data["results"][0]["snippet"]


def test_cli_inbox_empty_json_has_no_results(tmp_path, monkeypatch, capsys):
    _isolate(tmp_path, monkeypatch)

    rc = cli.main(["inbox", "--json"])
    data = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert data["results"] == []


def test_cli_capture_out_of_vocabulary_rejected(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    rc = cli.main(
        ["capture", "--title", "x", "--type", "sw:Beginner", "--content", "y"]
    )
    assert rc == 2
    assert not (wiki / "inbox").exists() or not list((wiki / "inbox").glob("*.json"))


def test_opencode_skill_present_with_required_frontmatter():
    skill = ROOT / ".opencode" / "skills" / "wiki" / "SKILL.md"
    assert skill.exists(), "opencode skill SKILL.md is missing"
    text = skill.read_text()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, "SKILL.md must start with YAML frontmatter"
    fm = m.group(1)
    assert re.search(r"^name: wiki$", fm, re.M), "frontmatter must set name: wiki"
    assert re.search(r"^description: .+", fm, re.M), "frontmatter must set description"


def test_opencode_config_allows_expected_skills():
    cfg = json.loads((ROOT / "opencode.json").read_text())
    skills = cfg.get("permission", {}).get("skill", {})
    assert skills.get("wiki") == "allow", "permission.skill.wiki must be 'allow'"
    assert skills.get("herdr-orchestrator") == "allow", (
        "permission.skill.herdr-orchestrator must be 'allow'"
    )
    assert skills.get("worker-git-identity") == "allow", (
        "permission.skill.worker-git-identity must be 'allow'"
    )
    # minimal + scoped: no unrelated skill permissions are introduced
    assert set(skills) == {"wiki", "herdr-orchestrator", "worker-git-identity"}


# --- subprocess-level CLI (L2 graph/search surface) --------------------------


def _run_cli(wiki: Path, cfg: Path, *args: str):
    env = dict(os.environ)
    env["WIKI_PATH"] = str(wiki)
    env["HERDR_PLUGIN_CONFIG_DIR"] = str(cfg)
    return subprocess.run(
        [sys.executable, "-m", "haikei_wiki", *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
    )


def test_cli_search_expand_subprocess(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "plan body", "--no-bind"]) == 0
    assert cli.main(
        ["capture", "--title", "cap one", "--type", "claim", "--content", "unique zebra body", "--link", "part_of:P-0001"]
    ) == 0
    assert cli.main(["organize"]) == 0

    # organize v2: the page is id-named; the slug lives in the alias map
    aliases = json.loads((wiki / ".aliases.json").read_text())
    cap_page = aliases["wiki/claim/cap-one.md"]
    plan_page = next((wiki / "wiki" / "plan").glob("*.md")).relative_to(wiki).as_posix()

    cfg = tmp_path / "cfg"
    proc = _run_cli(wiki, cfg, "search", "zebra", "--expand", "1", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    row = next(r for r in payload["results"] if r["path"].endswith(cap_page))
    assert any(
        l["path"] == plan_page and l["via"] == "part_of"
        for l in row["links"]
    )


def test_cli_graph_subprocess(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    page = wiki / "wiki" / "handoff" / "hop-a.md"
    page.parent.mkdir(parents=True)
    page.write_text("# a\n\n## Links\n\n- relates_to: [[decision/hop-b]]\n")
    other = wiki / "wiki" / "decision" / "hop-b.md"
    other.parent.mkdir(parents=True)
    other.write_text("# b\n")

    cfg = tmp_path / "cfg"
    proc = _run_cli(wiki, cfg, "graph", "wiki/handoff/hop-a.md", "--depth", "1", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["root"] == "wiki/handoff/hop-a.md"
    assert payload["nodes"] == [
        {"ref": "wiki/decision/hop-b.md", "title": "b", "depth": 1, "via": "relates_to"}
    ]

    proc = _run_cli(wiki, cfg, "graph", "wiki/handoff/nope.md")
    assert proc.returncode == 2
    assert "unknown graph root" in proc.stderr


def test_cli_search_plan_filter_and_expand_on_inbox_subprocess(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "ship v2", "--content", "plan body", "--no-bind"]) == 0
    assert cli.main(["plan", "start", "--title", "other", "--content", "other body", "--no-bind"]) == 0  # P-0002
    assert cli.main(
        ["capture", "--title", "in plan", "--type", "claim", "--content", "zebra in plan", "--plan", "P-0001"]
    ) == 0
    assert cli.main(
        ["capture", "--title", "outside plan", "--type", "claim", "--content", "zebra outside", "--link", "part_of:P-0002"]
    ) == 0
    # a pending request -> fix pair linked with answers:...
    assert cli.main(
        ["capture", "--title", "the request", "--type", "blocker", "--content", "please handle this"]
    ) == 0
    req_id = ""
    for record_path in sorted((wiki / "inbox").glob("*.json")):
        record = json.loads(record_path.read_text())
        if record["title"] == "the request":
            req_id = record["id"]
    assert req_id
    assert cli.main(
        ["capture", "--title", "the fix", "--type", "handoff", "--content", "handled by me", "--link", f"answers:inbox:{req_id}"]
    ) == 0

    # pending records stay pending: --plan filters them without organize
    cfg = tmp_path / "cfg"
    proc = _run_cli(wiki, cfg, "search", "zebra", "--plan", "P-0001", "--json")
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout)["results"]
    assert [r["source"] for r in rows] == ["inbox"]
    assert rows[0]["path"].startswith("inbox:")

    # expand over pending records: the answering handoff reaches the request
    proc = _run_cli(wiki, cfg, "search", "handled", "--expand", "1", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    linked = [
        r for r in payload["results"]
        if any(l["via"] == "answers" for l in r.get("links", []))
    ]
    assert len(linked) == 1
