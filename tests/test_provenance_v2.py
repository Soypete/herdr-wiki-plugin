"""Provenance from herdr env vars (PR 58 review fixes 1+2).

Agents running the CLI never see HERDR_PLUGIN_CONTEXT_JSON — that is only
injected into plugin popups. Agents get HERDR_WORKSPACE_ID, HERDR_TAB_ID,
HERDR_PANE_ID and HERDR_SESSION instead. parse_provenance falls back to
those (context JSON wins when both exist), resolves the agent name from
the pane id through $HERDR_BIN_PATH, and resolve_worktree falls back to
git (toplevel + branch of the cwd) outside herdr worktrees. None of this
may fail or noticeably slow a capture.
"""

import json
import os
import subprocess
from pathlib import Path

from haikei_wiki.context import parse_provenance, resolve_worktree

AGENTS = [
    {"pane_id": "w2:p1", "name": "plan-core", "agent": "pi",
     "agent_status": "working", "workspace_id": "w2", "tab_id": "w2:t1"},
    {"pane_id": "w3:p1", "name": "skills", "agent": "pi",
     "workspace_id": "w3", "tab_id": "w3:t1"},
]


def _stub_herdr(tmp_path: Path) -> Path:
    """A fake $HERDR_BIN_PATH serving canned agent/worktree JSON."""
    wt_plan = tmp_path / "wt" / "plan"
    wt_other = tmp_path / "wt" / "other"
    wt_plan.mkdir(parents=True, exist_ok=True)
    wt_other.mkdir(parents=True, exist_ok=True)
    worktrees = [
        {"path": str(wt_plan), "branch": "feat/plan", "open_workspace_id": "w9"},
        {"path": str(wt_other), "branch": "feat/other", "open_workspace_id": "w2"},
    ]
    (tmp_path / "herdr-stub.json").write_text(
        json.dumps({"agents": AGENTS, "worktrees": worktrees,
                    "source": {"repo_root": str(tmp_path / "repo" / "main")}})
    )
    script = tmp_path / "herdr-stub"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, pathlib, sys\n"
        "spec = json.loads(pathlib.Path(__file__).with_suffix('.json').read_text())\n"
        "args = sys.argv[1:]\n"
        "if args[:1] == ['agent']:\n"
        "    print(json.dumps({'result': {'agents': spec['agents']}}))\n"
        "elif args[:1] == ['worktree']:\n"
        "    print(json.dumps({'result': {'source': spec.get('source', {}), "
        "'worktrees': spec['worktrees']}}))\n"
    )
    script.chmod(0o755)
    return script


def _herdr_env(monkeypatch, tmp_path, **overrides):
    for var in ("HERDR_PLUGIN_CONTEXT_JSON", "HERDR_WORKSPACE_ID",
                "HERDR_TAB_ID", "HERDR_PANE_ID", "HERDR_BIN_PATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HERDR_BIN_PATH", str(_stub_herdr(tmp_path)))
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w2")
    monkeypatch.setenv("HERDR_TAB_ID", "w2:t1")
    monkeypatch.setenv("HERDR_PANE_ID", "w2:p1")
    monkeypatch.setenv("HERDR_SESSION", "upgrades")
    for k, v in overrides.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)


# --- fix 1: env fallbacks (context JSON wins) ---------------------------------


def test_agent_capture_falls_back_to_herdr_env(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path)
    prov = parse_provenance()
    assert prov.agent == "plan-core"
    assert prov.workspace == "w2"
    assert prov.tab == "w2:t1"
    assert prov.pane == "w2:p1"
    assert prov.session == "upgrades"


def test_context_json_wins_over_env(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "HERDR_PLUGIN_CONTEXT_JSON",
        json.dumps({
            "workspace_id": "w9", "tab_id": "w9:t1", "focused_pane_id": "w9:p2",
            "focused_pane_agent": "popup-agent", "workspace_label": "Scratch",
        }),
    )
    prov = parse_provenance()
    assert prov.agent == "popup-agent"
    assert prov.workspace == "w9"
    assert prov.tab == "w9:t1"
    assert prov.pane == "w9:p2"
    assert prov.workspace_label == "Scratch"


def test_agent_lookup_skipped_without_pane_and_never_crashes(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path, HERDR_PANE_ID=None, HERDR_BIN_PATH=None)
    prov = parse_provenance()
    assert prov.agent is None
    assert prov.workspace == "w2"


def test_agent_lookup_survives_a_broken_herdr_bin(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path)
    monkeypatch.setenv("HERDR_BIN_PATH", str(tmp_path / "nonexistent-bin"))
    prov = parse_provenance()
    assert prov.agent is None
    assert prov.workspace == "w2"


def test_agent_falls_back_to_kind_when_pane_has_no_name(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path)
    data = json.loads((tmp_path / "herdr-stub.json").read_text())
    data["agents"] = [{"pane_id": "w2:p1", "agent": "codex"}]
    (tmp_path / "herdr-stub.json").write_text(json.dumps(data))
    prov = parse_provenance()
    assert prov.agent == "codex"


# --- fix 1: worktree resolution ------------------------------------------------


def test_resolve_worktree_prefers_the_worktree_holding_the_cwd(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path / "wt" / "plan")  # holds w9's worktree, not w2's
    prov = resolve_worktree(parse_provenance())
    assert prov.worktree == str(tmp_path / "wt" / "plan")
    assert prov.worktree_branch == "feat/plan"
    assert prov.worktree_repo_root == str(tmp_path / "repo" / "main")


def test_resolve_worktree_falls_back_to_the_open_workspace(monkeypatch, tmp_path):
    _herdr_env(monkeypatch, tmp_path)
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    prov = resolve_worktree(parse_provenance())
    assert prov.worktree == str(tmp_path / "wt" / "other")  # open in workspace w2
    assert prov.worktree_branch == "feat/other"


def test_resolve_worktree_git_fallback_outside_herdr(monkeypatch, tmp_path):
    for var in ("HERDR_PLUGIN_CONTEXT_JSON", "HERDR_WORKSPACE_ID",
                "HERDR_TAB_ID", "HERDR_PANE_ID", "HERDR_BIN_PATH"):
        monkeypatch.delenv(var, raising=False)
    repo = tmp_path / "plain-repo"
    repo.mkdir()
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "-q", "-b", "feat/plain"], check=True, env=env
    )
    monkeypatch.chdir(repo)
    prov = resolve_worktree(parse_provenance())
    assert prov.worktree == str(repo)
    assert prov.worktree_branch == "feat/plain"
    assert prov.worktree_repo_root == str(repo)


# --- fix 2: full stamping -------------------------------------------------------


def _seed(wiki: Path, prov: dict) -> None:
    inbox = wiki / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "rec-1.json").write_text(json.dumps({
        "id": "rec-1", "title": "Full provenance", "entity_type": "claim",
        "content": "body", "links": [], "provenance": prov,
        "created_at": "2026-12-11T09:30:00",
    }))


def _organize(tmp_path: Path, monkeypatch) -> Path:
    from haikei_wiki.organizer import organize
    from haikei_wiki.vocabulary import load_vocabulary

    starter = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"
    wiki = tmp_path / "wiki"
    wiki.mkdir(exist_ok=True)
    cfg = tmp_path / "cfg"
    cfg.mkdir(exist_ok=True)
    import shutil

    shutil.copy(starter, cfg / "tbox.toml")
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    organize(wiki_path=wiki, vocab=load_vocabulary(starter), lock_path=tmp_path / "lock")
    return wiki


def test_stamp_covers_plan_workspace_worktree_branch_pane(tmp_path, monkeypatch):
    home = tmp_path / "home"
    wt = home / ".herdr" / "worktrees" / "repo" / "feat-x"
    wt.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    _seed(tmp_path / "wiki", {
        "agent": "plan-core", "session": "upgrades", "plan_id": "P-0001",
        "workspace": "w2", "workspace_label": "Wiki Stack",
        "worktree": str(wt), "worktree_branch": "feat/organize-v2",
        "pane": "w2:p1",
    })
    wiki = _organize(tmp_path, monkeypatch)
    from haikei_wiki.lifecycle import parse_frontmatter

    fields, _, _ = parse_frontmatter((wiki / "wiki" / "claim" / "rec-1.md").read_text())
    assert fields["plan"] == "P-0001"
    assert fields["workspace"] == "Wiki Stack"  # label preferred over id
    assert fields["worktree"] == ".herdr/worktrees/repo/feat-x"  # home-relative
    assert fields["branch"] == "feat/organize-v2"
    assert fields["pane"] == "w2:p1"


def test_stamp_workspace_falls_back_to_id_and_abs_worktree(tmp_path, monkeypatch):
    wt = tmp_path / "elsewhere-wt"
    wt.mkdir()
    _seed(tmp_path / "wiki", {
        "agent": "pi", "session": "upgrades", "workspace": "w5",
        "worktree": str(wt), "worktree_branch": "main",
    })
    wiki = _organize(tmp_path, monkeypatch)
    from haikei_wiki.lifecycle import parse_frontmatter

    fields, _, _ = parse_frontmatter((wiki / "wiki" / "claim" / "rec-1.md").read_text())
    assert fields["workspace"] == "w5"  # no label -> the id
    assert fields["worktree"] == str(wt)  # not under $HOME -> kept as-is
    assert fields["branch"] == "main"
    assert "pane" not in fields
    assert "plan" not in fields
