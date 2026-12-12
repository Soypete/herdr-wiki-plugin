"""Parse HERDR_PLUGIN_CONTEXT_JSON into provenance fields.

Field names verified against the real context JSON dumped in a live Herdr
pane (see ACCEPTANCE.md, item 3):

    workspace_id, workspace_label, workspace_cwd,
    tab_id, tab_label,
    focused_pane_id, focused_pane_cwd, focused_pane_agent,
    focused_pane_status,
    invocation_source, correlation_id,
    selected_text (only when text is selected),
    clicked_url / link_handler_id (link-handler invocations only)

The context JSON carries no worktree field. Worktree provenance is resolved
by calling `herdr worktree list --workspace <id>` through $HERDR_BIN_PATH
and matching first the entry whose path contains the cwd, then the entry
open in the workspace.

Plugin popups get the context JSON; agents running the CLI instead get
HERDR_WORKSPACE_ID / HERDR_TAB_ID / HERDR_PANE_ID / HERDR_SESSION. When
the context JSON lacks a field, parse_provenance falls back to those env
vars (the JSON wins when both exist) and resolves the agent name from the
pane id through `herdr agent list`. Outside herdr worktrees the worktree
falls back to git (toplevel + branch of the cwd). Every lookup is
best-effort with short timeouts: a capture must never fail or noticeably
slow down because provenance could not be resolved.
"""

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class Provenance:
    agent: Optional[str] = None
    worktree: Optional[str] = None
    worktree_branch: Optional[str] = None
    worktree_repo_root: Optional[str] = None
    workspace: Optional[str] = None
    workspace_label: Optional[str] = None
    workspace_cwd: Optional[str] = None
    tab: Optional[str] = None
    pane: Optional[str] = None
    selected_text: Optional[str] = None
    session: Optional[str] = None
    plan_id: Optional[str] = None
    raw: Optional[dict] = None

    def as_dict(self) -> dict:
        d = {
            "agent": self.agent,
            "worktree": self.worktree,
            "worktree_branch": self.worktree_branch,
            "worktree_repo_root": self.worktree_repo_root,
            "workspace": self.workspace,
            "workspace_label": self.workspace_label,
            "workspace_cwd": self.workspace_cwd,
            "tab": self.tab,
            "pane": self.pane,
            "session": self.session,
            "plan_id": self.plan_id,
        }
        if self.selected_text is not None:
            d["selected_text"] = self.selected_text
        return {k: v for k, v in d.items() if v is not None}


def load_context() -> dict:
    raw = os.environ.get("HERDR_PLUGIN_CONTEXT_JSON", "")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _agent_for_pane(pane: Optional[str]) -> Optional[str]:
    """Resolve the agent name for a pane id via `herdr agent list`.

    Best-effort: returns None on any failure or timeout; falls back to the
    agent kind (pi/claude/codex) when the pane has no name.
    """
    if not pane:
        return None
    try:
        from .herdr import run

        result = run(["agent", "list"], timeout=3.0)
    except Exception:
        return None
    for entry in result.get("agents", []):
        if entry.get("pane_id") != pane:
            continue
        name = str(entry.get("name") or "").strip()
        if name:
            return name
        kind = str(entry.get("agent") or "").strip()
        return kind or None
    return None


def parse_provenance(context: Optional[dict] = None) -> Provenance:
    if context is None:
        context = load_context()

    def s(key: str) -> Optional[str]:
        v = context.get(key)
        return str(v) if v is not None else None

    def either(key: str, env: str) -> Optional[str]:
        """Context JSON wins; the herdr agent env is the fallback."""
        return s(key) or os.environ.get(env) or None

    pane = either("focused_pane_id", "HERDR_PANE_ID")
    return Provenance(
        agent=s("focused_pane_agent") or _agent_for_pane(pane),
        workspace=either("workspace_id", "HERDR_WORKSPACE_ID"),
        workspace_label=s("workspace_label"),
        workspace_cwd=s("workspace_cwd"),
        tab=either("tab_id", "HERDR_TAB_ID"),
        pane=pane,
        selected_text=s("selected_text"),
        session=os.environ.get("HERDR_SESSION") or None,
        raw=context,
    )


def _git_worktree(prov: Provenance, cwd: Path) -> None:
    """Fill worktree/branch from git when no herdr worktree matches (best-effort)."""
    try:
        top = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=2.0,
        )
        if top.returncode != 0:
            return
        toplevel = top.stdout.strip()
        if not toplevel:
            return
        prov.worktree = toplevel
        prov.worktree_repo_root = toplevel
        br = subprocess.run(
            ["git", "-C", str(cwd), "branch", "--show-current"],
            capture_output=True, text=True, timeout=2.0,
        )
        prov.worktree_branch = br.stdout.strip() or None
    except Exception:
        return


def resolve_worktree(prov: Provenance, cwd: Optional[Path] = None) -> Provenance:
    """Fill in worktree provenance.

    Preference order: the herdr worktree holding the cwd (where the capture
    actually happened), then the worktree open in the workspace (the old
    popup behaviour), then git (toplevel + branch of the cwd) for captures
    outside herdr worktrees. Best-effort throughout.
    """
    cwd = Path(cwd) if cwd else Path.cwd()
    worktrees: list = []
    source: dict = {}
    if prov.workspace:
        try:
            from .herdr import run

            result = run(["worktree", "list", "--workspace", prov.workspace], timeout=3.0)
            worktrees = result.get("worktrees", []) or []
            source = result.get("source") or {}
        except Exception:
            worktrees = []

    def adopt(wt: dict) -> None:
        prov.worktree = wt.get("path")
        prov.worktree_branch = wt.get("branch")
        prov.worktree_repo_root = source.get("repo_root")

    for wt in worktrees:
        p = wt.get("path")
        if p and (cwd == Path(p) or cwd.is_relative_to(Path(p))):
            adopt(wt)
            break
    if prov.worktree is None:
        for wt in worktrees:
            if wt.get("open_workspace_id") == prov.workspace:
                adopt(wt)
                break
    if prov.worktree is None:
        _git_worktree(prov, cwd)
    return prov
