"""Audit: structural audit (orphans, broken links, …) + coordination-graph audit."""

import json
from pathlib import Path

import haikei_wiki.cli as cli

STARTER = Path(__file__).resolve().parent.parent / "haikei_wiki" / "starter_tbox.toml"


def _make_wiki(tmp_path: Path) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    return wiki


def _isolate(tmp_path, monkeypatch) -> Path:
    wiki = _make_wiki(tmp_path)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return wiki


def _wiki_dir(wiki: Path) -> Path:
    d = wiki / "wiki"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --- structural audit ---


def test_structural_audit_empty_wiki_reports_no_issues(tmp_path, monkeypatch, capsys):
    _isolate(tmp_path, monkeypatch)
    rc, out = cli.main(["audit", "--structural"]), capsys.readouterr().out
    assert rc == 0
    assert "no issues found" in out


def test_structural_audit_detects_orphan_page(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    wd = _wiki_dir(wiki)
    (wd / "lonely.md").write_text("# Lonely\n\nNo one links to me.\n")

    rc, out = cli.main(["audit", "--structural"]), capsys.readouterr().out
    assert rc == 0
    assert "orphans" in out
    assert "lonely" in out or "lonely.md" in out


def test_structural_audit_detects_broken_link(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    wd = _wiki_dir(wiki)
    src = wd / "source.md"
    src.write_text("# Source\n\nSee [[nonexistent-target]] for details.\n")

    rc, out = cli.main(["audit", "--structural"]), capsys.readouterr().out
    assert rc == 0
    assert "broken links" in out
    assert "nonexistent-target" in out


def test_structural_audit_detects_unindexed_page(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    wd = _wiki_dir(wiki)
    (wd / "unindexed.md").write_text("# Unindexed\n\nContent.\n")
    (wiki / "index.md").write_text("# Wiki Index\n\n## Categories\n")

    rc, out = cli.main(["audit", "--structural"]), capsys.readouterr().out
    assert rc == 0
    assert "unindexed" in out


def test_structural_audit_detects_empty_page(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    wd = _wiki_dir(wiki)
    (wd / "empty.md").write_text("---\ntitle: empty\n---\n")

    rc, out = cli.main(["audit", "--structural"]), capsys.readouterr().out
    assert rc == 0
    assert "empty/trivial" in out


def test_structural_audit_detects_stale_inbox(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    inbox = wiki / "inbox"
    inbox.mkdir()
    stale = inbox / "stale.json"
    stale.write_text('{"id":"stale","title":"old","entity_type":"claim","content":"x"}')
    old_time = stale.stat().st_mtime - (8 * 86400)
    import os

    os.utime(stale, (old_time, old_time))

    rc, out = cli.main(["audit", "--structural"]), capsys.readouterr().out
    assert rc == 0
    assert "stale inbox" in out
    assert "stale.json" in out


def test_structural_audit_json_output(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    wd = _wiki_dir(wiki)
    (wd / "orphan.md").write_text("# Orphan\n\nContent.\n")

    rc, out = cli.main(["audit", "--structural", "--json"]), capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    assert isinstance(data["orphans"], list)
    assert isinstance(data["total_pages"], int)


def test_structural_audit_does_not_mutate_wiki(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    wd = _wiki_dir(wiki)
    (wd / "page.md").write_text("# Page\n\nContent.\n")
    inbox = wiki / "inbox"
    inbox.mkdir()
    (inbox / "rec.json").write_text(
        '{"id":"rec","title":"t","entity_type":"claim","content":"c"}'
    )

    before_files = set(wiki.rglob("*"))
    before_mtimes = {p: p.stat().st_mtime for p in before_files}

    cli.main(["audit", "--structural"])

    after_files = set(wiki.rglob("*"))
    assert after_files == before_files, "audit created or removed files"
    for p in after_files:
        assert p.stat().st_mtime == before_mtimes[p], f"audit modified {p}"


# --- coordination-graph audit ---


import os
import subprocess
from datetime import datetime, timezone

from haikei_wiki.audit import run_audit

_NOW = datetime(2026, 1, 20, tzinfo=timezone.utc)


def _git_repo(tmp: Path, name: str, files=None, branches=()):
    import os as _os

    root = tmp / name
    root.mkdir(parents=True)
    env = {
        **_os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    for rel, content in (files or {}).items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    subprocess.run(["git", "init"], cwd=root, capture_output=True, env=env)
    subprocess.run(
        ["git", "config", "user.email", "test@test"],
        cwd=root,
        capture_output=True,
        env=env,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=root,
        capture_output=True,
        env=env,
    )
    if files:
        subprocess.run(["git", "add", "."], cwd=root, capture_output=True, env=env)
        subprocess.run(
            ["git", "commit", "-m", "init"],
            cwd=root,
            capture_output=True,
            env=env,
            check=False,
        )
    for branch in branches:
        subprocess.run(
            ["git", "branch", branch], cwd=root, capture_output=True, env=env
        )
    return root


def _make_page(path: Path, title: str, body: str, status: str = "", **kw):
    lines = ["---", f"title: {title}", f"category: {kw.get('category', 'claim')}"]
    if status:
        lines.append(f"status: {status}")
    for k, v in kw.items():
        if k in ("category",):
            continue
        lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("")
    lines.append(body)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def test_run_audit_empty_wiki(tmp_path):
    wiki = tmp_path / "wik"
    wiki.mkdir()
    (wiki / "wiki").mkdir()
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[])
    assert report.pages_scanned == 0
    assert report.findings == []


def test_run_audit_does_not_touch_non_coordination(tmp_path):
    wiki = tmp_path / "wik"
    wiki.mkdir()
    wd = wiki / "wiki"
    wd.mkdir()
    (wd / "imported.md").write_text("---\ntitle: imported\n---\n\ncontent")
    (wd / "notes.md").write_text("---\ntitle: notes\n---\n\ncontent")
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[])
    assert report.pages_scanned == 0


def test_run_audit_no_findings_ok(tmp_path):
    wiki = tmp_path / "wik"
    wiki.mkdir()
    wd = wiki / "wiki"
    wd.mkdir()
    _make_page(wd / "claim" / "ok.md", "ok", "still valid", status="current")
    _make_page(
        wd / "decision" / "dec1.md",
        "dec1",
        "we decided to use X",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[])
    assert report.findings == []


def test_run_audit_claims_older_than_stale_days(tmp_path):
    wiki = tmp_path / "wik"
    wiki.mkdir()
    wd = wiki / "wiki"
    wd.mkdir()
    p = wd / "claim" / "old.md"
    _make_page(p, "old claim", "The API contract is ...")
    created = _NOW.timestamp() - (14 * 86400)
    os.utime(p, (created, created))
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[])
    assert len(report.findings) >= 1
    assert any(f.check == "unresolved_claim" for f in report.findings)


def test_run_audit_recent_claims_not_flaggged(tmp_path):
    wiki = tmp_path / "wik"
    wiki.mkdir()
    wd = wiki / "wiki"
    wd.mkdir()
    p = wd / "claim" / "recent.md"
    _make_page(p, "recent", "just filed")
    now = datetime.now(timezone.utc).timestamp()
    os.utime(p, (now - 2, now - 2))
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[])
    unresolved = [f for f in report.findings if f.check == "unresolved_claim"]
    assert len(unresolved) == 0


# --- citation resolution with unknown / known repo aliases ---


def test_run_audit_unknown_repo_alias_does_not_crash(tmp_path):
    """A page whose text names a repo alias not present in the repos dict
    reports the citation as unresolved (not dead) instead of crashing."""
    wiki = tmp_path / "wik"
    wiki.mkdir()
    wd = wiki / "wiki"
    wd.mkdir()
    _make_page(
        wd / "decision" / "stale.md",
        "stale",
        "See cmd/server/main.go:42 in pedro-tag repo.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, repos={})
    assert len(report.findings) >= 1
    assert any(
        f.check == "unresolved_citation" and "pedro-tag" in f.evidence
        for f in report.findings
    )
    assert not any(f.check == "dead_citation" for f in report.findings)


def test_run_audit_known_repo_no_false_unknown(tmp_path):
    """A page citing a file in a known, present repo should NOT produce an
    unknown-repo finding.  The audit may still flag a dead citation if the
    file is genuinely missing, but the alias itself must be accepted."""
    wiki = tmp_path / "wik"
    wiki.mkdir()
    wd = wiki / "wiki"
    wd.mkdir()
    repo_root = _git_repo(
        tmp_path, "kei", files={"cmd/server/main.go": "package main\nfunc main() {}\n"}
    )
    _make_page(
        wd / "decision" / "ok.md",
        "ok",
        "See cmd/server/main.go:42 in kei repo.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, repos={"kei": repo_root})
    unknown = [f for f in report.findings if "unknown repo" in f.evidence]
    assert len(unknown) == 0


def test_discover_repos_resolves_renamed_alias_directory(tmp_path):
    """A repo checked out under its post-rename directory (Kei-Chat-Harness,
    formerly pedro-tag) must be discovered and registered under the canonical
    token pages use, so citations in those pages still resolve (issue #6)."""
    import haikei_wiki.audit as audit

    root = tmp_path / "repos"
    _git_repo(root, "Kei-Chat-Harness", files={"cmd/server/main.go": "package main\n"})
    repos = audit.discover_repos(extra_dirs=[str(root)])
    assert "pedro-tag" in repos
    assert (repos["pedro-tag"] / "cmd/server/main.go").is_file()


# --- per-page repo resolution (citations and branches checked in the page's own repo) ---


def _no_default_roots(monkeypatch):
    """Keep discovery to the temp dirs a test passes, not the real ~/code."""
    from haikei_wiki import audit

    monkeypatch.setattr(audit, "_DEFAULT_REPO_ROOTS", ())
    monkeypatch.delenv("WIKI_AUDIT_REPOS", raising=False)
    monkeypatch.delenv("WIKI_AUDIT_REPO_DIRS", raising=False)


def _coord_wiki(tmp_path: Path) -> Path:
    wiki = tmp_path / "wik"
    (wiki / "wiki").mkdir(parents=True)
    return wiki


def test_citation_in_page_repo_kei_console_is_not_dead(tmp_path, monkeypatch):
    """A page about kei-console citing a file that exists only in kei-console
    must be checked in kei-console, not in kei."""
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "kei", files={"cmd/server/main.go": "package main\n"})
    _git_repo(
        root,
        "kei-console",
        files={"frontend/src/x.tsx": "\n".join(f"line {i}" for i in range(20))},
    )
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "console.md",
        "console",
        "Kei console fix in HaikeiLabs/kei-console: see frontend/src/x.tsx:10.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    assert [f for f in report.findings if f.check == "dead_citation"] == []


def test_basename_only_citation_is_skipped(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "kei", files={"cmd/server/main.go": "package main\n"})
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "router.md",
        "router",
        "The kei repo routes requests in router.go:12.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    assert [f for f in report.findings if f.check.endswith("_citation")] == []


def test_citation_with_no_local_repo_is_unresolved_not_dead(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    root.mkdir()
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "analytics.md",
        "analytics",
        "In HaikeiLabs/analytics the model lives in src/model.py:5.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    assert [f for f in report.findings if f.check == "dead_citation"] == []
    unresolved = [f for f in report.findings if f.check == "unresolved_citation"]
    assert len(unresolved) == 1
    assert "analytics" in unresolved[0].evidence


def test_citation_missing_from_every_page_repo_is_dead(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "kei-console", files={"frontend/src/x.tsx": "x\n"})
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "gone.md",
        "gone",
        "HaikeiLabs/kei-console: see frontend/src/gone.tsx:3.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    dead = [f for f in report.findings if f.check == "dead_citation"]
    assert len(dead) == 1
    assert "kei-console" in dead[0].evidence
    from haikei_wiki.audit import CONF_LIKELY

    assert dead[0].confidence == CONF_LIKELY


def test_citation_resolved_by_fallback_has_lower_confidence(tmp_path, monkeypatch):
    """A page that only says 'kei' (the fallback token rule) still flags a
    missing file, but at a lower confidence than an explicit repo mention."""
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "kei", files={"cmd/server/main.go": "package main\n"})
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "fallback.md",
        "fallback",
        "The kei handler is in cmd/gone/main.go:3.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    dead = [f for f in report.findings if f.check == "dead_citation"]
    assert len(dead) == 1
    from haikei_wiki.audit import CONF_POSSIBLY

    assert dead[0].confidence == CONF_POSSIBLY


def test_branch_in_page_repo_is_not_dead(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "kei", files={"a.go": "package a\n"})
    _git_repo(root, "kei-console", files={"a.ts": "x\n"}, branches=("feat/console-x",))
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "claim" / "branch.md",
        "branch",
        "Kei work in kei-console on branch feat/console-x.",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    assert [f for f in report.findings if f.check == "dead_branch"] == []


def test_branch_missing_from_page_repo_is_dead(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "kei-console", files={"a.ts": "x\n"})
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "claim" / "branch.md",
        "branch",
        "Work in kei-console on branch feat/never-here.",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    dead = [f for f in report.findings if f.check == "dead_branch"]
    assert len(dead) == 1
    assert "kei-console" in dead[0].evidence


def test_path_starting_with_repo_name_is_tried_inside_that_repo(tmp_path, monkeypatch):
    """`skills/x/SKILL.md` in a page about HaikeiLabs/skills is a path inside
    the skills repo, not a `skills` prefix to strip."""
    _no_default_roots(monkeypatch)
    root = tmp_path / "repos"
    _git_repo(root, "skills", files={"skills/kei-proxy/SKILL.md": "x\n" * 20})
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "skill.md",
        "skill",
        "HaikeiLabs/skills: see skills/kei-proxy/SKILL.md:12.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    assert [f for f in report.findings if f.check.endswith("_citation")] == []


def test_discover_repos_registers_checkout_under_its_remote_name(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    from haikei_wiki import audit

    root = tmp_path / "repos"
    repo = _git_repo(root, "haikei-skills", files={"a.md": "x\n"})
    subprocess.run(
        ["git", "remote", "add", "origin", "git@github.com:HaikeiLabs/skills.git"],
        cwd=repo,
        capture_output=True,
        check=True,
    )
    repos = audit.discover_repos(extra_dirs=[str(root)])
    assert repos["skills"] == repo


def test_local_home_path_is_not_an_owner_repo_mention(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    from haikei_wiki import audit

    repos, _source = audit._page_repos("ran in /Users/soypete/code/haikei/kei", {})
    assert "code" not in repos


def test_missing_citation_found_in_unnamed_repo_needs_judgment(tmp_path, monkeypatch):
    _no_default_roots(monkeypatch)
    from haikei_wiki.audit import CONF_JUDGMENT

    root = tmp_path / "repos"
    _git_repo(root, "kei-console", files={"a.ts": "x\n"})
    _git_repo(root, "kei-cli", files={"cmd/root.go": "package cmd\n"})
    wiki = _coord_wiki(tmp_path)
    _make_page(
        wiki / "wiki" / "decision" / "elsewhere.md",
        "elsewhere",
        "HaikeiLabs/kei-console: see cmd/root.go:3.",
        category="decision",
    )
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[str(root)])
    dead = [f for f in report.findings if f.check == "dead_citation"]
    assert len(dead) == 1
    assert dead[0].confidence == CONF_JUDGMENT
    assert "kei-cli" in dead[0].evidence
