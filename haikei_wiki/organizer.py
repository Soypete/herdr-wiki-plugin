"""Organizer: the single writer that reconciles the capture inbox into the wiki.

Captures only ever land in <wiki>/inbox/. This pass is the ONLY code that
writes wiki/ pages and index.md (through the existing LLMWikiAdapter). It:

- re-validates every record against the closed capture vocabulary
  (it PROPOSES types from the vocabulary; it never adds new ones),
- writes one page per capture via adapter.write_memory, embedding the
  capture's links as wikilinks in the page content,
- honours lifecycle status on inbox records (superseded/withdrawn, set
  inside the JSON by `wiki supersede`/`withdraw` — never frontmatter):
  the page is filed with that status instead of looking new,
- recovers records a supersede/withdraw already corrupted with markdown
  frontmatter (pre-#13 fix records): strips the frontmatter block, parses
  the JSON, and applies the salvaged status instead of rejecting it,
- appends a greppable 'organize' entry to log.md,
- moves processed records to inbox/processed/ (rejected to inbox/rejected/).

A lock file in the plugin state dir keeps two organizer passes from running
concurrently, so the graph always has exactly one writer.
"""

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path

from .capture import CaptureInbox, log_append, wiki_root
from .adapter import LLMWikiAdapter
from .lifecycle import (
    LIFECYCLE_STATES,
    WITHDRAWN,
    SUPERSEDED,
    _apply_status,
    apply_lifecycle_status,
)
from .plan_registry import PlanRegistry
from .search_index import (
    get_index,
    index_inbox_file,
    index_page_file,
    index_removed,
)
from .vocabulary import Vocabulary, VocabularyViolation


class OrganizerError(RuntimeError):
    pass


def state_dir() -> Path:
    d = os.environ.get("HERDR_PLUGIN_STATE_DIR")
    if d:
        return Path(d)
    return Path.home() / ".local" / "state" / "herdr" / "plugins" / "herdr.wiki"


class _Lock:
    def __init__(self, path: Path, stale_after: float = 300.0):
        self.path = path
        self.stale_after = stale_after
        self.acquired = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(
                    str(self.path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644
                )
                os.write(fd, f"pid={os.getpid()} ts={time.time()}\n".encode())
                os.close(fd)
                self.acquired = True
                return
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    break
                if age < self.stale_after:
                    raise OrganizerError(
                        f"another organizer holds {self.path} (age {age:.0f}s); "
                        "the graph allows exactly one writer"
                    )
                # Stale lock: remove and retry once.
                self.path.unlink(missing_ok=True)
        raise OrganizerError(f"could not acquire organizer lock {self.path}")

    def release(self) -> None:
        if self.acquired:
            self.path.unlink(missing_ok=True)
            self.acquired = False


@dataclass
class OrganizeResult:
    organized: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    skipped: list = field(default_factory=list)


def _safe_title(title: str) -> str:
    safe = "".join(c if c.isalnum() or c in "- " else "_" for c in title)
    return safe.lower().replace(" ", "-")


def maybe_auto_organize(wiki_path: Path | None = None, spawn=None) -> None:
    """Optionally kick a detached organize pass after a capture (wiki.toml).

    on-capture mode: when pending records reach `[organize] min_pending`,
    spawn `wiki organize --daemon` detached - the daemon runner holds the
    single-writer lock and turns a lock collision into a logged skip, so
    overlapping captures never double-organize. interval mode: captures do
    nothing here; the scheduler drives the cadence (see config.py). Never
    fails the capture that triggered it: a broken wiki.toml prints one
    stderr line and a failed spawn is swallowed - but neither is silent
    about *why* (the child's output goes to the daemon log).
    """
    import sys

    from . import config as config_mod

    wiki = Path(wiki_path) if wiki_path else wiki_root()
    try:
        cfg = config_mod.load_config()
    except config_mod.ConfigError as e:
        print(f"auto-organize: ignoring bad wiki.toml ({e})", file=sys.stderr)
        return
    org = cfg.organize
    if not org.auto or org.mode != "on-capture":
        return
    pending = len(CaptureInbox(wiki).pending())
    if pending < org.min_pending:
        return
    if spawn is None:
        spawn = partial(_spawn_detached_organize, wiki)
    try:
        spawn()
    except Exception:  # noqa: BLE001 - auto-organize is best-effort
        pass


def _spawn_detached_organize(wiki_path: Path | None = None) -> None:
    """Start one `wiki organize --daemon` pass, fully detached.

    The child must work from any cwd: bin/wiki only puts the repo root on
    sys.path in its own process, so the child would fail to import
    haikei_wiki (and DEVNULL hid the traceback). Fixes:

    - the repo root goes on PYTHONPATH for the child,
    - the wiki path is resolved to an absolute WIKI_PATH, so a relative
      WIKI_PATH in the parent survives the child's inherited cwd (the
      child's cwd is never changed),
    - child stdout/stderr append to the daemon log in state_dir() instead
      of DEVNULL, so a failing detached pass leaves a trace.
    """
    import subprocess
    import sys

    from .daemon import log_file_path

    root = Path(__file__).resolve().parent.parent
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(root) + (os.pathsep + existing if existing else "")
    wiki = Path(wiki_path) if wiki_path else wiki_root()
    env["WIKI_PATH"] = str(wiki.resolve())
    log = log_file_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as out:
        subprocess.Popen(
            [sys.executable, "-m", "haikei_wiki", "organize", "--daemon"],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
            start_new_session=True,
            env=env,
        )


def organize(
    wiki_path: Path | None = None,
    vocab: Vocabulary | None = None,
    lock_path: Path | None = None,
) -> OrganizeResult:
    from .vocabulary import load_vocabulary

    if vocab is None:
        vocab = load_vocabulary()

    inbox = CaptureInbox(wiki_path)
    lock = _Lock(lock_path or (state_dir() / "organize.lock"))
    lock.acquire()
    try:
        return _organize_locked(inbox, vocab)
    finally:
        lock.release()


def _organize_locked(inbox: CaptureInbox, vocab: Vocabulary) -> OrganizeResult:
    adapter = LLMWikiAdapter(inbox.wiki_path)
    result = OrganizeResult()
    processed_dir = inbox.inbox_dir / "processed"
    rejected_dir = inbox.inbox_dir / "rejected"

    # index hook: anything moved out of the pending inbox leaves the index
    index = get_index(inbox.wiki_path)

    # plan expiry sweep: overdue active plans become expired in the registry
    # and their filed pages are synced below (plan provenance, PR 1)
    registry = PlanRegistry(inbox.wiki_path)
    registry.expire_overdue()

    # answers links from DECISION records only; resolved after the loop so a
    # pass builds the link graph at most once (PR 7 review)
    decision_answers: list[dict] = []

    for path in inbox.pending():
        record, note = _load_record(path)
        if record is None:
            result.rejected.append((str(path), note))
            _move(path, rejected_dir, path.name)
            continue

        try:
            vocab.check_capture(record.get("entity_type", ""), record.get("links", []))
        except VocabularyViolation as e:
            result.rejected.append((str(path), str(e)))
            _move(path, rejected_dir, path.name)
            if index is not None:
                index.remove(f"inbox:{path.stem}")
            continue

        title = record["title"]
        entity_type = record["entity_type"]
        content = record["content"]
        links = record.get("links", [])

        page_content = content
        if links:
            link_lines = "\n".join(
                f"- {l['predicate']}: [[{l['target']}]]" for l in links
            )
            page_content = f"{content}\n\n## Links\n\n{link_lines}\n"

        page_path = adapter.write_memory(
            page_content, {"title": title, "category": entity_type}
        )
        rel = Path(page_path).relative_to(inbox.wiki_path).as_posix()
        page_file = inbox.wiki_path / rel
        # lifecycle status travels with the record: a superseded/withdrawn
        # inbox record is filed with that status, never as new (issue #13)
        status = str(record.get("status", ""))
        if status in LIFECYCLE_STATES:
            apply_lifecycle_status(
                page_file,
                status=status,
                superseded_by=str(record.get("superseded_by", "")) or None,
                reason=str(record.get("reason", "")) or None,
            )
            log_note = f" ({status})"
        else:
            log_note = ""
        # plan provenance: a plan capture files its registry identity onto the
        # page (plan_id/session/expires_at/status) so supersede and audit can
        # find it without the registry (plan provenance, PR 1)
        plan_meta = record.get("plan") or {}
        if entity_type == "plan" and plan_meta.get("plan_id"):
            _file_plan_frontmatter(page_file, registry, plan_meta)
        # domain lifecycles (PR 7): backlog items carry their state in
        # `backlog_status`; contradictions are open until an owner decision
        # answers them
        domain_status = _domain_status(entity_type, record)
        if domain_status:
            extra = None
            if entity_type == "backlog" and str(record.get("for", "")).strip():
                extra = {"for": str(record["for"]).strip()}
            apply_lifecycle_status(page_file, status=domain_status, extra=extra)
            log_note += f" ({domain_status})"
        # only a DECISION resolves a contradiction (PR 7 review); collect the
        # answers links and resolve after the loop - one graph build per pass
        if entity_type == "decision" and any(
            isinstance(link, dict) and link.get("predicate") == "answers"
            for link in links
        ):
            decision_answers.extend(links)
        date = datetime.now().strftime("%Y-%m-%d")
        log_append(inbox.log_file, f"\n## [{date}] organize | {title} -> {rel}{log_note}")
        _move(path, processed_dir, path.name)
        if index is not None:
            index.remove(f"inbox:{path.stem}")
            index_page_file(index, page_file, inbox.wiki_path)
        result.organized.append((str(path), rel))

    # plan page sync: every registry plan's filed page mirrors the record
    # (status incl. the expiry sweep above, session, expiry) — idempotent
    if decision_answers:
        _resolve_contradictions(inbox.wiki_path, decision_answers)
    for rec in registry.all():
        try:
            from . import plans as plans_mod

            plans_mod.sync_page_status(inbox.wiki_path, rec)
        except OSError:
            continue
    return result


def _domain_status(entity_type: str, record: dict) -> str | None:
    """Domain lifecycle status stamped onto a filed page (PR 7).

    Backlog items carry their state in `backlog_status` (default open);
    contradictions are open until an owner decision answers them. Returns
    None for types with no domain lifecycle.
    """
    from .backlog import BACKLOG_STATES, DEFAULT_STATE

    if entity_type == "backlog":
        state = str(record.get("backlog_status", "") or DEFAULT_STATE).strip()
        return state if state in BACKLOG_STATES else DEFAULT_STATE
    if entity_type == "contradiction":
        return "open"
    return None


def _resolve_contradictions(wiki_path: Path, links: list[dict]) -> None:
    """An owner DECISION that `answers` a contradiction resolves it (PR 7).

    Called at most once per organize pass, with every answers link the pass's
    decisions carried, so the link graph is built at most once (4k-page wikis
    cannot afford a rebuild per record). Only decisions reach here: an ack or
    a handoff answering something is not a settlement. The audit also
    resolves lazily at read time, so a page filed before its answering
    decision still reports correctly.
    """
    from .graph import build_graph, resolve_ref
    from .lifecycle import apply_lifecycle_status, page_status

    g = build_graph(wiki_path)
    for link in links or []:
        if not isinstance(link, dict) or link.get("predicate") != "answers":
            continue
        ref = resolve_ref(g, str(link.get("target", "")))
        if not ref or not ref.startswith("wiki/contradiction/"):
            continue
        page = g.root / ref
        if not page.is_file() or page_status(page) == "resolved":
            continue
        apply_lifecycle_status(page, status="resolved")
        log_append(
            g.root / "log.md",
            f"\n## [{datetime.now().strftime('%Y-%m-%d')}] organize | "
            f"contradiction {ref} -> resolved (answers link)",
        )


def _file_plan_frontmatter(page_file: Path, registry: PlanRegistry, plan_meta: dict) -> None:
    """Write plan provenance frontmatter onto a freshly filed plan page.

    The registry record is authoritative when it exists (its effective
    status already includes lazy expiry); otherwise fall back to the
    capture's `plan` metadata with status active.
    """
    rec = registry.get(str(plan_meta.get("plan_id", "")))
    if rec is not None:
        status, session, expires = (
            rec.effective_status(),
            rec.session,
            rec.expires_at,
        )
    else:
        status = ACTIVE
        session = str(plan_meta.get("session", ""))
        expires = str(plan_meta.get("expires_at", ""))
    text = page_file.read_text(encoding="utf-8")
    page_file.write_text(
        _apply_status(
            text,
            status=status,
            extra={
                "plan_id": str(plan_meta.get("plan_id", "")),
                "session": session,
                "expires_at": expires,
            },
        ),
        encoding="utf-8",
    )


_FM_PATCH_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


def _load_record(path: Path) -> tuple[dict | None, str]:
    """Read an inbox record, recovering a #13-corrupted one when possible.

    Returns (record, note); note is "" normally or "recovered". record is
    None only when neither plain JSON nor the recoverable form parses.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError) as e:
        return None, f"unreadable record: {e}"
    try:
        return json.loads(text), ""
    except json.JSONDecodeError:
        pass
    # recovery pass: a pre-issue-13 supersede/withdraw wrote markdown
    # frontmatter into this *.json. Strip it, parse the JSON, apply the
    # frontmatter status fields.
    m = _FM_PATCH_RE.match(text)
    if not m:
        return None, "unreadable record: invalid JSON"
    try:
        record = json.loads(text[m.end() :])
    except json.JSONDecodeError:
        return None, "unreadable record: invalid JSON under frontmatter"
    keys: dict = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        if k.strip():
            keys[k.strip()] = v.strip().strip('"')
    if keys.get("status"):
        record["status"] = keys["status"]
    if keys.get("superseded_by"):
        record["superseded_by"] = keys["superseded_by"]
    if keys.get("reason"):
        record["reason"] = keys["reason"]
    return record, "recovered"


def _move(src: Path, dest_dir: Path, name: str) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    n = 1
    while dest.exists():
        dest = dest_dir / f"{n}-{name}"
        n += 1
    os.replace(src, dest)
