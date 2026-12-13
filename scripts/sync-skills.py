#!/usr/bin/env python3
"""Sync the mirror skill copies from the single source, skills/claude/.

skills/claude/ is the canonical copy of every skill. The opencode and Codex
plugin copies are generated from it:

    .opencode/skills/<skill>/                        (opencode)
    skills/codex/plugins/herdr-wiki/skills/<skill>/  (Codex plugin)

They stay committed because `npx skills add`, opencode and Codex all read the
skills from this repo — but they are never edited by hand. Edit
skills/claude/, run this script, commit all copies.

Usage:
    python3 scripts/sync-skills.py           # regenerate the mirror copies
    python3 scripts/sync-skills.py --check   # verify only; exit 1 + a list of
                                             # differences if anything drifted

The script is standard-library only and only ever touches files inside the
four skill folders in the two mirror directories. It deletes files in a mirror
skill folder that the source no longer has, so removals propagate.

Exclusions (deliberate, not drift):
  - __pycache__/ and *.pyc are never copied.
"""

import argparse
import filecmp
import os
import shutil
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SOURCE = os.path.join(REPO_ROOT, "skills", "claude")
MIRRORS = [
    os.path.join(REPO_ROOT, ".opencode", "skills"),
    os.path.join(REPO_ROOT, "skills", "codex", "plugins", "herdr-wiki", "skills"),
]

IGNORE_NAMES = {"__pycache__"}
IGNORE_SUFFIXES = (".pyc",)


def source_skills():
    return sorted(
        d for d in os.listdir(SOURCE)
        if os.path.isdir(os.path.join(SOURCE, d)) and not d.startswith(".")
    )


def walk_files(base):
    """Relative paths of every file under base, skipping __pycache__/*.pyc."""
    out = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in IGNORE_NAMES]
        for f in files:
            if f.endswith(IGNORE_SUFFIXES):
                continue
            out.append(os.path.relpath(os.path.join(root, f), base))
    return sorted(out)


def copy_tree(src, dst):
    """Copy src over dst: add/update files, delete stale ones. Returns changed relpaths."""
    changed = []
    src_files = set(walk_files(src))
    dst_files = set(walk_files(dst)) if os.path.isdir(dst) else set()

    # Delete files the source no longer has (only inside this skill folder).
    for rel in sorted(dst_files - src_files):
        os.remove(os.path.join(dst, rel))
        changed.append(f"- {rel}")

    # Copy new/updated files.
    for rel in sorted(src_files):
        s, d = os.path.join(src, rel), os.path.join(dst, rel)
        if not os.path.isfile(d) or not filecmp.cmp(s, d, shallow=False):
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
            changed.append(f"+ {rel}")

    # Prune now-empty directories left behind by deletions.
    for root, dirs, files in os.walk(dst, topdown=False):
        if not dirs and not files and root != dst:
            os.rmdir(root)
    return changed


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="report differences without changing anything; exit 1 if any")
    args = ap.parse_args()

    skills = source_skills()
    problems = []

    for skill in skills:
        src = os.path.join(SOURCE, skill)
        for mirror in MIRRORS:
            dst = os.path.join(mirror, skill)
            rel_mirror = os.path.relpath(mirror, REPO_ROOT)
            if args.check:
                if not os.path.isdir(dst):
                    problems.append(f"{rel_mirror}/{skill}: missing (not synced from source)")
                    continue
                src_files, dst_files = set(walk_files(src)), set(walk_files(dst))
                for rel in sorted(dst_files - src_files):
                    problems.append(f"{rel_mirror}/{skill}/{rel}: extra file not in source")
                for rel in sorted(src_files - dst_files):
                    problems.append(f"{rel_mirror}/{skill}/{rel}: missing (not in mirror)")
                for rel in sorted(src_files & dst_files):
                    s, d = os.path.join(src, rel), os.path.join(dst, rel)
                    if not filecmp.cmp(s, d, shallow=False):
                        problems.append(f"{rel_mirror}/{skill}/{rel}: content differs")
            else:
                changed = copy_tree(src, dst)
                if changed:
                    print(f"synced {rel_mirror}/{skill}:")
                    for c in changed:
                        print(f"  {c}")

    if args.check and problems:
        print("Skill copies have drifted from skills/claude (run scripts/sync-skills.py):",
              file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    if not args.check:
        print("Sync complete: mirror copies match skills/claude.")
    return 0


if __name__ == "__main__":
    sys.exit(main())