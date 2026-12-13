"""Verify the skill copies are byte-identical across all three harness directories.

skills/claude is the single source; scripts/sync-skills.py generates the
.opencode and Codex plugin copies from it. These tests assert the committed
copies match what the script would produce (via its --check mode), so drift
fails CI instead of being discovered by a reviewer.

No test may write to the repo: the destructive cases run against a throwaway
copy of scripts/, skills/ and .opencode/skills/ in tmp_path. sync-skills.py
resolves every path from its own location, so the copy just works.
"""

import os
import shutil
import subprocess
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SYNC_SRC = os.path.join(REPO_ROOT, "scripts", "sync-skills.py")
SKILLS = ["herdr-orchestrator", "herdr-reviewer", "wiki", "worker-git-identity"]


def _make_repo_copy(tmp_path):
    """Copy scripts/, skills/ and .opencode/skills/ into tmp_path; return root."""
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    shutil.copy2(SYNC_SRC, root / "scripts" / "sync-skills.py")
    shutil.copytree(os.path.join(REPO_ROOT, "skills"), root / "skills")
    shutil.copytree(os.path.join(REPO_ROOT, ".opencode", "skills"),
                    root / ".opencode" / "skills")
    return str(root)


def test_sync_script_exists():
    assert os.path.isfile(SYNC_SRC), "scripts/sync-skills.py is missing"


def test_sync_check_passes_on_committed_copies():
    """--check must exit 0: every committed copy matches the source."""
    result = subprocess.run(
        [sys.executable, SYNC_SRC, "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        "scripts/sync-skills.py --check reports drift between skills/claude "
        "and the mirror copies. Run scripts/sync-skills.py and commit.\n"
        + result.stdout
        + result.stderr
    )


def test_all_four_skills_present_in_every_copy():
    """Each of the four skills exists as a directory in all three harness dirs."""
    harness_dirs = [
        os.path.join(REPO_ROOT, "skills", "claude"),
        os.path.join(REPO_ROOT, ".opencode", "skills"),
        os.path.join(REPO_ROOT, "skills", "codex", "plugins", "herdr-wiki", "skills"),
    ]
    for skill in SKILLS:
        for d in harness_dirs:
            assert os.path.isdir(os.path.join(d, skill)), (
                f"{skill} missing from {os.path.relpath(d, REPO_ROOT)}"
            )


def test_sync_check_detects_missing_mirror_file(tmp_path):
    """--check exits 1 and names the file when a mirror copy loses one."""
    root = _make_repo_copy(tmp_path)
    victim = os.path.join(root, ".opencode", "skills", "herdr-reviewer", "SKILL.md")
    os.remove(victim)
    result = subprocess.run(
        [sys.executable, os.path.join(root, "scripts", "sync-skills.py"), "--check"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, "expected --check to fail on a missing mirror file"
    output = result.stdout + result.stderr
    assert "herdr-reviewer" in output and "SKILL.md" in output, (
        f"difference list should name the skill and file:\n{output}"
    )


def test_sync_check_detects_content_drift(tmp_path):
    """--check exits 1 when a mirror file's content diverges from the source."""
    root = _make_repo_copy(tmp_path)
    victim = os.path.join(root, ".opencode", "skills", "herdr-reviewer", "SKILL.md")
    with open(victim, "a") as f:
        f.write("\nhand-edited drift\n")
    result = subprocess.run(
        [sys.executable, os.path.join(root, "scripts", "sync-skills.py"), "--check"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert "herdr-reviewer" in output and "SKILL.md" in output


def test_sync_check_flags_orphan_mirror_skill(tmp_path):
    """A skill folder in a mirror that the source no longer has: --check exits 1."""
    root = _make_repo_copy(tmp_path)
    orphan = os.path.join(root, ".opencode", "skills", "ghost-skill")
    os.makedirs(orphan)
    with open(os.path.join(orphan, "SKILL.md"), "w") as f:
        f.write("# ghost\n")
    result = subprocess.run(
        [sys.executable, os.path.join(root, "scripts", "sync-skills.py"), "--check"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, "expected --check to fail on an orphan mirror skill"
    output = result.stdout + result.stderr
    assert "ghost-skill" in output, f"difference list should name the orphan:\n{output}"


def test_sync_warns_and_fails_on_orphan_mirror_skill(tmp_path):
    """Sync mode never deletes an orphan folder; it warns, names it, exits 1."""
    root = _make_repo_copy(tmp_path)
    orphan = os.path.join(root, ".opencode", "skills", "ghost-skill")
    os.makedirs(orphan)
    with open(os.path.join(orphan, "SKILL.md"), "w") as f:
        f.write("# ghost\n")
    result = subprocess.run(
        [sys.executable, os.path.join(root, "scripts", "sync-skills.py")],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, "expected sync to exit 1 on an orphan mirror skill"
    output = result.stdout + result.stderr
    assert "ghost-skill" in output, f"warning should name the orphan:\n{output}"
    assert os.path.isdir(orphan), "sync must not delete the orphan folder itself"


def test_sync_is_idempotent(tmp_path):
    """Running the sync script twice changes nothing (copies already current)."""
    root = _make_repo_copy(tmp_path)

    def snapshot():
        state = {}
        for base in (
            os.path.join(root, ".opencode", "skills"),
            os.path.join(root, "skills", "codex", "plugins", "herdr-wiki", "skills"),
        ):
            for dirpath, _dirs, files in os.walk(base):
                for f in files:
                    p = os.path.join(dirpath, f)
                    state[os.path.relpath(p, root)] = os.path.getmtime(p)
        return state

    before = snapshot()
    result = subprocess.run(
        [sys.executable, os.path.join(root, "scripts", "sync-skills.py")],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    after = snapshot()
    changed = {k for k in before if before[k] != after.get(k)} | (set(after) - set(before))
    assert not changed, f"sync script rewrote current copies: {sorted(changed)}"


def test_sync_regenerates_a_stale_copy(tmp_path):
    """Sync mode repairs a drifted mirror copy from the source."""
    root = _make_repo_copy(tmp_path)
    victim = os.path.join(root, ".opencode", "skills", "herdr-reviewer", "SKILL.md")
    with open(victim, "a") as f:
        f.write("\nhand-edited drift\n")
    result = subprocess.run(
        [sys.executable, os.path.join(root, "scripts", "sync-skills.py")],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    with open(victim) as f:
        assert not f.read().endswith("hand-edited drift\n"), "drift should be repaired"