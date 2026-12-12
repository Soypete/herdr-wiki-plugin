"""Plan registry: serial plan ids, session bindings, resolution and expiry.

A plan's identity is a serial id (`P-0042`), never the herdr session name:
`herdr session list` exposes no unique id and session names get reused for
new initiatives. A session only *points at* a plan through a binding.

Storage is coordination state, like claims/ - not the wiki graph (organize
stays the single writer of wiki/ pages):

    <wiki>/plans/P-0042.json          one record per plan; created with
                                      O_EXCL, which is what makes the id
                                      allocation safe under concurrency
    <wiki>/plans/sessions/<name>.json the session -> plan binding

Resolution order for a capture (first match wins):

1. an explicit `--plan <id>` (or `--no-plan`)
2. the `WIKI_PLAN` env var (set per pane/workspace with `--env`)
3. the binding for `$HERDR_SESSION`, only while that plan is active
4. none

An explicit or env id that does not exist is a hard error. A binding that
points at a plan which is no longer active (a reused session name) gives a
warning and no link. Expiry is applied lazily on read; `expire_overdue`
persists it (run by organize and the scheduled organizer).
"""

import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

ACTIVE = "active"
COMPLETED = "completed"
INTERRUPTED = "interrupted"
ARCHIVED = "archived"
EXPIRED = "expired"
STATUSES = (ACTIVE, COMPLETED, INTERRUPTED, ARCHIVED, EXPIRED)
# Finishing states release the session binding so its name can be reused.
_RELEASES_BINDING = (COMPLETED, ARCHIVED)

DEFAULT_TTL = "7d"
DEFAULT_SESSION = "default"
PLAN_ID_RE = re.compile(r"^P-\d{4,}$")
_SESSION_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]")


class PlanError(ValueError):
    pass


@dataclass
class PlanRecord:
    plan_id: str
    title: str
    session: str = ""
    status: str = ACTIVE
    created_at: str = ""
    expires_at: str = ""
    capture_id: str = ""
    superseded_by: str = ""
    interrupt_reason: str = ""
    history: list = field(default_factory=list)

    def effective_status(self, now: datetime | None = None) -> str:
        """Status with expiry applied lazily (never written here)."""
        if self.status == ACTIVE and self.expires_at:
            now = now or datetime.now(timezone.utc)
            try:
                if datetime.fromisoformat(self.expires_at) < now:
                    return EXPIRED
            except ValueError:
                pass
        return self.status


@dataclass
class Resolution:
    plan_id: str | None
    source: str  # "flag" | "env" | "session" | "none"
    warning: str | None = None


def is_plan_id(text: str) -> bool:
    return bool(PLAN_ID_RE.match(text or ""))


def parse_duration(spec: str) -> timedelta:
    spec = (spec or "").strip().lower()
    units = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
    if len(spec) >= 2 and spec[-1] in units:
        try:
            return timedelta(**{units[spec[-1]]: float(spec[:-1])})
        except ValueError:
            pass
    raise PlanError(f"bad duration {spec!r} (use 90m, 12h, 7d or 2w)")


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


class PlanRegistry:
    def __init__(self, wiki_path: Path):
        self.wiki_path = Path(wiki_path)
        self.dir = self.wiki_path / "plans"
        self.sessions_dir = self.dir / "sessions"

    # --- storage ------------------------------------------------------------

    def _path(self, plan_id: str) -> Path:
        return self.dir / f"{plan_id}.json"

    def _write(self, rec: PlanRecord) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(self._path(rec.plan_id), asdict(rec))

    def get(self, plan_id: str) -> PlanRecord | None:
        p = self._path(plan_id)
        if not is_plan_id(plan_id) or not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        known = PlanRecord.__dataclass_fields__
        return PlanRecord(**{k: v for k, v in data.items() if k in known})

    def all(self) -> list[PlanRecord]:
        if not self.dir.is_dir():
            return []
        out = []
        for p in sorted(self.dir.glob("P-*.json")):
            rec = self.get(p.stem)
            if rec is not None:
                out.append(rec)
        return out

    def _allocate(self, rec: PlanRecord) -> PlanRecord:
        """Create the record under the next free id (O_EXCL, lock-free)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        existing = [int(p.stem[2:]) for p in self.dir.glob("P-*.json") if is_plan_id(p.stem)]
        n = max(existing, default=0) + 1
        for _ in range(1000):
            rec.plan_id = f"P-{n:04d}"
            try:
                fd = os.open(str(self._path(rec.plan_id)), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                n += 1
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(asdict(rec), indent=2) + "\n")
            return rec
        raise PlanError("could not allocate a plan id")

    # --- bindings -----------------------------------------------------------

    def _binding_path(self, session: str) -> Path:
        return self.sessions_dir / f"{_SESSION_SAFE_RE.sub('_', session)}.json"

    def binding(self, session: str) -> str | None:
        p = self._binding_path(session)
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("plan_id") or None
        except (OSError, ValueError):
            return None

    def bind(self, session: str, plan_id: str, now: datetime | None = None) -> str | None:
        """Point `session` at an active plan. Returns the previous plan id."""
        if not session:
            raise PlanError("no herdr session: run inside herdr or pass --session")
        rec = self._require(plan_id)
        status = rec.effective_status(now)
        if status != ACTIVE:
            raise PlanError(
                f"{plan_id} is {status}; reactivate it first "
                f"(`wiki plan extend {plan_id} --by 3d` or `wiki plan active {plan_id}`)"
            )
        previous = self.binding(session)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(
            self._binding_path(session),
            {"session": session, "plan_id": plan_id, "bound_at": _ts(_now(now))},
        )
        return previous

    def unbind(self, session: str) -> str | None:
        previous = self.binding(session)
        try:
            self._binding_path(session).unlink()
        except FileNotFoundError:
            pass
        return previous

    def _release_bindings_to(self, plan_id: str) -> None:
        if not self.sessions_dir.is_dir():
            return
        for p in self.sessions_dir.glob("*.json"):
            try:
                if json.loads(p.read_text(encoding="utf-8")).get("plan_id") == plan_id:
                    p.unlink()
            except (OSError, ValueError):
                continue

    # --- lifecycle ----------------------------------------------------------

    def _require(self, plan_id: str) -> PlanRecord:
        rec = self.get(plan_id)
        if rec is None:
            raise PlanError(f"no such plan: {plan_id}")
        return rec

    def start(
        self,
        title: str,
        session: str | None,
        ttl: str = DEFAULT_TTL,
        replace: bool = False,
        bind: bool = True,
        now: datetime | None = None,
    ) -> tuple[PlanRecord, str | None]:
        """Create a plan and bind it. Returns (record, replaced plan id)."""
        now = _now(now)
        expires = now + parse_duration(ttl)
        replaced = None
        if bind and session:
            current = self.binding(session)
            cur = self.get(current) if current else None
            if cur is not None and cur.effective_status(now) == ACTIVE:
                if not replace:
                    raise PlanError(
                        f"session {session!r} already has active plan {cur.plan_id} "
                        f"({cur.title}); finish it (`wiki plan complete {cur.plan_id}`) "
                        "or pass --replace to supersede it"
                    )
                replaced = cur.plan_id
        rec = self._allocate(
            PlanRecord(
                plan_id="",
                title=title,
                session=session or "",
                created_at=_ts(now),
                expires_at=_ts(expires),
                history=[{"at": _ts(now), "status": ACTIVE}],
            )
        )
        if replaced:
            old = self._require(replaced)
            old.status = ARCHIVED
            old.superseded_by = rec.plan_id
            old.history.append({"at": _ts(now), "status": ARCHIVED, "superseded_by": rec.plan_id})
            self._write(old)
        if bind and session:
            self.bind(session, rec.plan_id, now=now)
        return rec, replaced

    def set_status(
        self,
        plan_id: str,
        status: str,
        reason: str | None = None,
        now: datetime | None = None,
    ) -> PlanRecord:
        if status not in STATUSES:
            raise PlanError(f"bad plan status {status!r} (one of {', '.join(STATUSES)})")
        if status == INTERRUPTED and not reason:
            raise PlanError("interrupt requires a reason (crash, rate limit, ...)")
        rec = self._require(plan_id)
        rec.status = status
        rec.interrupt_reason = reason or "" if status == INTERRUPTED else rec.interrupt_reason
        entry = {"at": _ts(_now(now)), "status": status}
        if reason:
            entry["reason"] = reason
        rec.history.append(entry)
        self._write(rec)
        if status in _RELEASES_BINDING:
            self._release_bindings_to(plan_id)
        return rec

    def _set_status_only(self, plan_id: str, status: str) -> None:
        """Test hook: change status without releasing bindings."""
        rec = self._require(plan_id)
        rec.status = status
        self._write(rec)

    def extend(self, plan_id: str, by: str, now: datetime | None = None) -> PlanRecord:
        """Push expiry out by `by` from now (or from the current expiry if
        later). An expired plan becomes active again."""
        now = _now(now)
        rec = self._require(plan_id)
        if rec.status in (COMPLETED, ARCHIVED):
            raise PlanError(f"{plan_id} is {rec.status}; start a new plan instead")
        base = now
        try:
            current = datetime.fromisoformat(rec.expires_at) if rec.expires_at else now
            base = max(now, current)
        except ValueError:
            pass
        rec.expires_at = _ts(base + parse_duration(by))
        if rec.status == EXPIRED:
            rec.status = ACTIVE
        rec.history.append({"at": _ts(now), "status": rec.status, "extended_to": rec.expires_at})
        self._write(rec)
        return rec

    def expire_overdue(self, now: datetime | None = None) -> list[str]:
        """Persist expiry for every overdue active plan. Idempotent."""
        now = _now(now)
        expired = []
        for rec in self.all():
            if rec.status == ACTIVE and rec.effective_status(now) == EXPIRED:
                rec.status = EXPIRED
                rec.history.append({"at": _ts(now), "status": EXPIRED})
                self._write(rec)
                expired.append(rec.plan_id)
        return expired

    # --- resolution ---------------------------------------------------------

    def resolve(
        self,
        explicit: str | None = None,
        no_plan: bool = False,
        env: dict | None = None,
        now: datetime | None = None,
    ) -> Resolution:
        env = os.environ if env is None else env
        if no_plan:
            return Resolution(None, "none")
        for source, value in (("flag", explicit), ("env", env.get("WIKI_PLAN"))):
            if value:
                if self.get(value) is None:
                    where = "--plan" if source == "flag" else "WIKI_PLAN"
                    raise PlanError(f"{where}={value}: no such plan (see `wiki plan status`)")
                return Resolution(value, source)
        session = env.get("HERDR_SESSION", "")
        if not session:
            return Resolution(None, "none")
        bound = self.binding(session)
        if not bound:
            hint = None
            if session == DEFAULT_SESSION:
                hint = (
                    "wiki: capturing from the default herdr session with no plan; "
                    "start a herdr session per initiative and run `wiki plan start`"
                )
            return Resolution(None, "none", hint)
        rec = self.get(bound)
        status = rec.effective_status(now) if rec else "missing"
        if status != ACTIVE:
            fix = (
                f"`wiki plan extend {bound} --by 3d`"
                if status == EXPIRED
                else "`wiki plan start` or `wiki plan bind <id>`"
            )
            return Resolution(
                None,
                "none",
                f"wiki: session {session!r} is bound to {bound}, which is {status}; "
                f"not linking this capture. Run {fix}.",
            )
        return Resolution(bound, "session")


def _atomic_write(path: Path, record: dict) -> None:
    tmp = path.with_suffix(f".{os.getpid()}.{id(record)}.tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
