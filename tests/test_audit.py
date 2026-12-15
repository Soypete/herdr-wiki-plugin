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
    should produce a dead_citation finding instead of crashing with KeyError."""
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
        f.check == "dead_citation" and "unknown repo" in f.evidence
        for f in report.findings
    )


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


# --- PR-state batching: one gh call per repo, disk cache, graceful gh ---


# A fake `gh` binary: answers `pr view` from a states file, answers
# `api graphql` alias queries from the same file, and logs every invocation
# (one JSON argv per line) so tests can count calls. GH_FAKE_GRAPHQL_FAIL=1
# simulates a gh without graphql (or unauthenticated); GH_FAKE_SKIP_GRAPHQL
# is a comma-separated list of "repo#num" keys the batch must not answer,
# exercising the per-PR fallback path.
_FAKE_GH = r'''#!/usr/bin/env python3
import json, os, re, sys

args = sys.argv[1:]
log = os.environ["GH_FAKE_LOG"]
with open(os.environ["GH_FAKE_STATES"]) as sf:
    states = json.load(sf)
with open(log, "a") as f:
    f.write(json.dumps(args) + "\n")

def emit(obj):
    json.dump(obj, sys.stdout)
    sys.exit(0)

if args[:2] == ["pr", "view"]:
    number = args[2]
    repo = args[args.index("--repo") + 1]
    st = states.get(f"{repo}#{number}")
    if st is None:
        print(f"PR #{number} not found in {repo}", file=sys.stderr)
        sys.exit(1)
    emit({"state": st})

if args[:2] == ["api", "graphql"]:
    if os.environ.get("GH_FAKE_GRAPHQL_FAIL"):
        print("graphql unavailable", file=sys.stderr)
        sys.exit(1)
    q = args[args.index("-f") + 1].split("=", 1)[1]
    m = re.search(r'repository\(owner:"([^"]+)",name:"([^"]+)"\)', q)
    if not m:
        print("bad query", file=sys.stderr)
        sys.exit(1)
    owner, name = m.group(1), m.group(2)
    skip = set(filter(None, os.environ.get("GH_FAKE_SKIP_GRAPHQL", "").split(",")))
    out = {}
    for alias, num in re.findall(r'(\w+): pullRequest\(number: (\d+)\)', q):
        key = f"{owner}/{name}#{num}"
        st = states.get(key)
        out[alias] = {"state": st} if (st and key not in skip) else None
    payload = {"data": {"repository": out}}
    if any(v is None for v in out.values()):
        # real gh exits 1 on GraphQL errors (a nonexistent PR number) but
        # still prints the data JSON - mirror that
        payload["errors"] = [{"type": "NOT_FOUND", "message": "not found"}]
        json.dump(payload, sys.stdout)
        sys.exit(1)
    emit(payload)

sys.exit(1)
'''


class _PerPrResolver:
    """The OLD resolver behavior: one 'gh pr view' per PR (with the same
    in-memory cache the old GithubResolver kept), no batching, no disk.

    Used to prove the batched path produces identical findings.
    """

    def __init__(self, states):
        self._states = states
        self._cache = {}
        self.lookups = []  # gh calls the old path would have made

    def pr_state(self, repo, number):
        key = (repo, number)
        if key in self._cache:
            return self._cache[key]
        self.lookups.append(key)
        state = self._states.get(f"{repo}#{number}")
        self._cache[key] = state
        return state


def _fake_gh_env(tmp_path, monkeypatch, states, **extra):
    bin_dir = tmp_path / "fakegh-bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "gh"
    script.write_text(_FAKE_GH)
    script.chmod(0o755)
    states_file = tmp_path / "fake-gh-states.json"
    states_file.write_text(json.dumps(states))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("GH_FAKE_LOG", str(tmp_path / "fake-gh-calls.log"))
    monkeypatch.setenv("GH_FAKE_STATES", str(states_file))
    for k, v in extra.items():
        monkeypatch.setenv(k, v)
    return tmp_path / "fake-gh-calls.log", states_file


def _read_gh_calls(log: Path):
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


_STATES = {
    "HaikeiLabs/kei#101": "MERGED",
    "HaikeiLabs/kei#102": "OPEN",
    "HaikeiLabs/kei#103": "MERGED",
    "HaikeiLabs/kei#999": None,  # not found -> per-PR fallback, still None
    "HaikeiLabs/Agentware#55": "CLOSED",
    "HaikeiLabs/Agentware#56": "OPEN",
    "Soypete/herdr-wiki-plugin#52": "MERGED",
    "HaikeiLabs/kei#201": "MERGED",  # "Blocks PR 201" in a blocker page
}


def _pr_fixture(tmp_path: Path) -> Path:
    wiki = tmp_path / "wik"
    wd = wiki / "wiki"
    wd.mkdir(parents=True)
    _make_page(
        wd / "handoff" / "pr-kei.md",
        "pr kei",
        "kei PR #101 is open and must merge before the release. "
        "kei PR #102 is pending review. kei PR #103 was left open. "
        "kei PR #999 is open too (no such PR).",
        category="handoff",
    )
    _make_page(
        wd / "handoff" / "pr-agentware.md",
        "pr agentware",
        "Agentware PR #55 is open, Agentware PR #56 is pending.",
        category="handoff",
    )
    _make_page(
        wd / "handoff" / "pr-explicit.md",
        "pr explicit",
        "See Soypete/herdr-wiki-plugin#52 - still open, waiting on review.",
        category="handoff",
    )
    _make_page(
        wd / "blocker" / "blocks-pr.md",
        "blocks pr",
        "This blocker blocks PR 201 in kei until the schema lands.",
        category="blocker",
    )
    return wiki


def test_pr_state_batch_is_per_repo_not_per_pr(tmp_path, monkeypatch):
    log, _ = _fake_gh_env(tmp_path, monkeypatch, _STATES)
    resolver = _audit_resolver_with_cache(tmp_path, "gh")
    run_audit(_pr_fixture(tmp_path), stale_days=7, extra_repo_dirs=[], gh=resolver)
    calls = _read_gh_calls(log)
    graphql = [c for c in calls if c[:2] == ["api", "graphql"]]
    views = [c for c in calls if c[:2] == ["pr", "view"]]
    # one graphql query per repo (numbers chunked at 100; this fixture is
    # smaller): kei, Agentware, and the explicit Soypete/herdr-wiki-plugin
    assert len(graphql) == 3, calls
    assert any('name:"kei"' in " ".join(c) for c in graphql)
    assert any('name:"Agentware"' in " ".join(c) for c in graphql)
    # per-PR fallback ONLY for the number the batch did not answer (#999);
    # the explicit Soypete/herdr-wiki-plugin#52 repo is answered by its batch
    assert len(views) == 1 and views[0][2] == "999", calls


def test_pr_state_findings_identical_to_per_pr_path(tmp_path, monkeypatch):
    wiki = _pr_fixture(tmp_path)
    _fake_gh_env(tmp_path, monkeypatch, _STATES)
    old = _PerPrResolver(_STATES)
    new = _audit_resolver_with_cache(tmp_path, "gh")
    before = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=old).to_dict()
    after = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=new).to_dict()
    assert before == after
    merged = [f for f in after["findings"] if f["check"] == "merged_pr"]
    # kei page (#101,#103) + agentware page (#55) + explicit page (#52) + the
    # blocker page itself asserts PR 201 open via "until" (same as the old path)
    assert len(merged) == 4
    resolved = [f for f in after["findings"] if f["check"] == "resolved_blocker"]
    assert len(resolved) == 1 and "PR 201" in resolved[0]["evidence"]


def test_pr_state_batch_failure_falls_back_per_pr(tmp_path, monkeypatch):
    """A gh without graphql (unauthenticated/old) behaves exactly like the
    sequential per-PR path: every number falls back to 'gh pr view'."""
    wiki = _pr_fixture(tmp_path)
    log, _ = _fake_gh_env(tmp_path, monkeypatch, _STATES, GH_FAKE_GRAPHQL_FAIL="1")
    old = _PerPrResolver(_STATES)
    new = _audit_resolver_with_cache(tmp_path, "gh")
    before = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=old).to_dict()
    after = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=new).to_dict()
    assert before == after
    calls = _read_gh_calls(log)
    # every number falls back to a per-PR view, exactly as the sequential path
    assert len([c for c in calls if c[:2] == ["pr", "view"]]) == len(old.lookups)


def test_pr_state_batch_skips_numbers_outside_its_answer(tmp_path, monkeypatch):
    log, _ = _fake_gh_env(
        tmp_path, monkeypatch, _STATES, GH_FAKE_SKIP_GRAPHQL="HaikeiLabs/kei#101"
    )
    resolver = _audit_resolver_with_cache(tmp_path, "gh")
    run_audit(_pr_fixture(tmp_path), stale_days=7, extra_repo_dirs=[], gh=resolver)
    calls = _read_gh_calls(log)
    views = [c for c in calls if c[:2] == ["pr", "view"]]
    # #101 omitted from the batch -> exactly one per-PR fallback for it
    # (plus #999, which no batch ever answers)
    assert sorted(c[2] for c in views) == ["101", "999"], calls


def test_pr_state_disk_cache_skips_gh_on_second_run(tmp_path, monkeypatch):
    log, states_file = _fake_gh_env(tmp_path, monkeypatch, _STATES)
    cache = tmp_path / "cache" / "audit-pr-state.json"
    wiki = _pr_fixture(tmp_path)
    first = _audit_resolver_with_cache(tmp_path, "gh", cache)
    run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=first)
    # wipe the fake gh's knowledge: every lookup would fail now
    states_file.write_text(json.dumps({}))
    log.unlink()
    second = _audit_resolver_with_cache(tmp_path, "gh", cache)
    again = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=second)
    calls = _read_gh_calls(log)
    # MERGED/CLOSED come from the disk cache: no graphql for the fully cached
    # repo (herdr-wiki-plugin) and no per-PR fallback for any of them. OPEN
    # numbers are never cached, so they are re-fetched (and, with the fake
    # states wiped, fall back to a failing pr view).
    graphql_repos = {
        c[-1].split("name:", 1)[1].split(")")[0].strip('"')
        for c in calls
        if c[:2] == ["api", "graphql"]
    }
    assert graphql_repos == {"kei", "Agentware"}, calls
    view_numbers = sorted(c[2] for c in calls if c[:2] == ["pr", "view"])
    # 102/56 are OPEN (never cached, re-fetched, then fall back with the wiped
    # states); 999 exists in no batch, so it falls back every run
    assert view_numbers == ["102", "56", "999"], calls
    cold = _PerPrResolver(_STATES)
    baseline = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=cold).to_dict()
    assert again.to_dict() == baseline
    cached = json.loads(cache.read_text())
    assert cached["HaikeiLabs/kei#101"] == "MERGED"
    assert cached["HaikeiLabs/Agentware#55"] == "CLOSED"


def test_pr_state_disk_cache_never_stores_open(tmp_path, monkeypatch):
    _fake_gh_env(tmp_path, monkeypatch, _STATES)
    cache = tmp_path / "cache" / "audit-pr-state.json"
    resolver = _audit_resolver_with_cache(tmp_path, "gh", cache)
    run_audit(_pr_fixture(tmp_path), stale_days=7, extra_repo_dirs=[], gh=resolver)
    cached = json.loads(cache.read_text())
    assert all(v in ("MERGED", "CLOSED") for v in cached.values())
    assert "HaikeiLabs/kei#102" not in cached  # OPEN is never cached
    assert "HaikeiLabs/Agentware#56" not in cached


def test_pr_state_missing_gh_still_works(tmp_path):
    """No gh binary (or unauthenticated): no PR findings, no crash - the
    check degrades, exactly as the sequential path did."""
    wiki = _pr_fixture(tmp_path)
    resolver = _audit_resolver_with_cache(tmp_path, "gh-not-on-path-xyz")
    report = run_audit(wiki, stale_days=7, extra_repo_dirs=[], gh=resolver)
    assert not [f for f in report.findings if f.check == "merged_pr"]
    assert not [f for f in report.findings if f.check == "resolved_blocker"]


def _audit_resolver_with_cache(tmp_path, gh_bin, cache=None):
    from haikei_wiki.audit import GithubResolver

    if cache is None:
        cache = tmp_path / "cache" / "audit-pr-state.json"
    return GithubResolver(gh_bin=gh_bin, cache_path=cache)


def test_branch_set_is_cached_per_run(tmp_path, monkeypatch):
    """git for-each-ref/worktree list run once per repo per run, not once
    per page (1,000+ pages used to mean 2,000+ git subprocesses)."""
    import haikei_wiki.audit as audit

    repo_root = _git_repo(tmp_path, "kei", files={"README.md": "x\n"})
    wiki = tmp_path / "wik"
    wd = wiki / "wiki"
    wd.mkdir(parents=True)
    for i in range(3):
        _make_page(
            wd / "handoff" / f"branch-page-{i}.md",
            f"branch page {i}",
            "Branch feat/some-thing is where this work lives, in kei.",
            category="handoff",
        )
    calls = []
    real = audit._branch_set

    def counting(root):
        calls.append(root)
        return real(root)

    monkeypatch.setattr(audit, "_branch_set", counting)
    run_audit(wiki, stale_days=7, repos={"kei": repo_root}, extra_repo_dirs=[])
    assert len(calls) == 1, calls


# --- filename index for citation resolution (replaces per-call rglob) ---


def test_dead_citation_filename_index_walks_once_per_repo_per_run(tmp_path, monkeypatch):
    """The filename index is built lazily once per repo per run: two repos
    are walked exactly twice no matter how many pages cite files in them
    (the old path re-walked each repo for every unresolved citation)."""
    import haikei_wiki.audit as audit

    repo_a = _git_repo(tmp_path, "repo-a", files={"src/a.py": "x = 1\n"})
    repo_b = _git_repo(tmp_path, "repo-b", files={"src/b.py": "x = 2\n"})
    wiki = tmp_path / "wik"
    wd = wiki / "wiki"
    for i in range(3):
        _make_page(
            wd / "decision" / f"cites-{i}.md",
            f"cites {i}",
            f"See src/missing_{i}.py:1 in kei repo and bare util.py:2 in pedro-tag repo.",
            category="decision",
        )
    walks = []
    real_walk = os.walk

    def counting_walk(top, *args, **kwargs):
        walks.append(top)
        return real_walk(top, *args, **kwargs)

    monkeypatch.setattr(audit.os, "walk", counting_walk)
    run_audit(
        wiki,
        stale_days=7,
        extra_repo_dirs=[],
        repos={"kei": repo_a, "pedro-tag": repo_b},
    )
    # one os.walk per repo, not one per page or per citation
    assert sorted(str(p) for p in walks) == sorted([str(repo_a), str(repo_b)]), walks


def test_dead_citation_index_matches_rglob_on_noise_fixture(tmp_path):
    """Resolved results with the filename index are identical to the old
    per-call rglob path on a fixture with noise dirs (node_modules,
    __pycache__, build) holding decoy files."""
    import haikei_wiki.audit as audit

    root = tmp_path / "repos"
    repo_x = _git_repo(
        root,
        "repo-x",
        files={
            "config.py": "x = 1\n",
            "note.md": "a file\n",
            "src/util.py": "x = 2\n",
            "lib/util.py": "x = 3\n",
            "cmd/api/migrations/002_init.sql": "CREATE TABLE t();\n",
            "migrations/002_init.sql": "CREATE TABLE t();\n",
            "cmd/api/003_unique.sql": "CREATE TABLE u();\n",
            "node_modules/util.py": "decoy\n",
            "node_modules/config.py": "decoy\n",
            "node_modules/deep/config.py": "decoy\n",
            "__pycache__/util.py": "decoy\n",
            "build/only_in_build.py": "decoy\n",
        },
    )
    # a directory whose name collides with a file elsewhere in the repo:
    # rglob matches directories too, so the index must index them as well
    (repo_x / "sub").mkdir()
    (repo_x / "sub" / "note.md").mkdir()
    repo_y = _git_repo(
        root, "repo-y", files={"config.py": "y = 1\n", "src/util.py": "y = 2\n"}
    )
    repos = {"kei": repo_x, "pedro-tag": repo_y}

    cases = [
        # (page text, cite_path)
        ("only kei here", "config.py"),  # noise decoys filtered -> 1 real hit
        ("kei and pedro-tag both", "config.py"),  # 2 real hits -> ambiguous
        ("pedro-tag only", "config.py"),  # narrowed by repo token
        ("no repo named", "util.py"),  # ambiguous -> None
        ("kei here", "util.py"),  # token matches both hits -> still ambiguous
        ("kei here", "only_in_build.py"),  # only inside a noise dir -> missing
        ("kei here", "note.md"),  # file + directory with the same name
        ("kei here", "migrations/002_init.sql"),  # 2 suffix hits -> ambiguous
        ("kei here", "api/003_unique.sql"),  # unique suffix hit
        ("kei here", "src/util.py"),  # exact hit at the repo root
        ("kei here", "nope/missing.sql"),  # no hits -> trust the single repo
        ("kei here", ".git/config"),  # .git is noise for both paths
    ]
    for text, cite in cases:
        old = audit._resolve_file(repos, cite, text)
        new = audit._resolve_file(repos, cite, text, file_index={})
        assert old == new, (text, cite, old, new)

    # the index is also consulted once per repo, not rebuilt per citation
    walks = []
    real_walk = os.walk

    def counting_walk(top, *args, **kwargs):
        walks.append(top)
        return real_walk(top, *args, **kwargs)

    index = {}
    import haikei_wiki.audit as audit_mod

    orig_walk = audit_mod.os.walk
    audit_mod.os.walk = counting_walk
    try:
        for text, cite in cases:
            audit_mod._resolve_file(repos, cite, text, file_index=index)
    finally:
        audit_mod.os.walk = orig_walk
    assert sorted(str(p) for p in walks) == sorted([str(repo_x), str(repo_y)]), walks
