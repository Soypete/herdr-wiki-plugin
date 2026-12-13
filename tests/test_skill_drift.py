"""Verify the skill copies are byte-identical across all three harness directories.

skills/claude is the single source; scripts/sync-skills.py generates the
.opencode and Codex plugin copies from it. These tests assert the committed
copies match what the script would produce (via its --check mode), so drift
fails CI instead of being discovered by a reviewer.
"""

import os
import subprocess
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SYNC = os.path.join(REPO_ROOT, "scripts", "sync-skills.py")
SKILLS = ["herdr-orchestrator", "herdr-reviewer", "wiki", "worker-git-identity"]


def test_sync_script_exists():
    assert os.path.isfile(SYNC), "scripts/sync-skills.py is missing"


def test_sync_check_passes_on_committed_copies():
    """--check must exit 0: every committed copy matches the source."""
    result = subprocess.run(
        [sys.executable, SYNC, "--check"],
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


def test_sync_check_detects_drift(tmp_path):
    """--check must exit 1 and name the difference when a copy diverges."""
    # Corrupt a mirror copy in a throwaway repo layout: sync-skills.py resolves
    # paths relative to its own location, so simulate drift by editing the real
    # mirror only if we can restore it — instead, test the check logic against
    # a temp copy of the whole scripts+skills tree is overkill; use the real
    # tree and restore in a finally block.
    victim = os.path.join(REPO_ROOT, ".opencode", "skills", "herdr-reviewer", "SKILL.md")
    assert os.path.isfile(victim)
    backup = victim + ".drift-test-backup"
    os.replace(victim, backup)
    try:
        result = subprocess.run(
            [sys.executable, SYNC, "--check"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 1, "expected --check to fail on a missing mirror file"
        output = result.stdout + result.stderr
        assert "herdr-reviewer" in output, f"difference list should name the skill:\n{output}"
    finally:
        os.replace(backup, victim)


def test_sync_is_idempotent():
    """Running the sync script twice changes nothing (copies already current)."""
    def snapshot():
        state = {}
        for base in (
            os.path.join(REPO_ROOT, ".opencode", "skills"),
            os.path.join(REPO_ROOT, "skills", "codex", "plugins", "herdr-wiki", "skills"),
        ):
            for root, _dirs, files in os.walk(base):
                for f in files:
                    p = os.path.join(root, f)
                    state[os.path.relpath(p, REPO_ROOT)] = os.path.getmtime(p)
        return state

    before = snapshot()
    result = subprocess.run(
        [sys.executable, SYNC], cwd=REPO_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    after = snapshot()
    changed = {k for k in before if before[k] != after.get(k)} | set(after) - set(before)
    assert not changed, f"sync script rewrote current copies: {sorted(changed)}"