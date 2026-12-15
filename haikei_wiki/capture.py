"""Capture inbox: single-writer discipline for concurrent agents.

Multiple agents capture concurrently. Concurrent writes to interlinked
markdown corrupt link structure, so a capture NEVER touches wiki/ pages or
index.md. It only:

1. validates against the closed capture vocabulary (write boundary),
2. atomically creates one inbox file per capture (O_EXCL, unique name),
3. appends one greppable line to log.md with a single O_APPEND write
   (append-only, safe under concurrency; log.md is not the graph).

A separate organizer pass (organizer.py) is the only writer to the graph.
"""

import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .context import Provenance
from .link_targets import check_ranges
from .search_index import index_capture_record
from .vocabulary import Vocabulary, VocabularyViolation


class CaptureError(ValueError):
    pass


class WikiSelectionError(ValueError):
    """An explicit wiki name does not resolve to a configured wiki."""


class WikiRootError(RuntimeError):
    """wiki.toml exists but cannot be loaded, and neither --wiki nor
    WIKI_PATH chose the wiki. A command that needs a wiki must stop here:
    the old silent ~/code/wiki fallback saved captures into the wrong wiki
    and exited 0."""


@dataclass
class Capture:
    title: str
    entity_type: str
    content: str
    links: list[dict] = field(default_factory=list)
    provenance: Provenance = field(default_factory=Provenance)
    id: str = field(
        default_factory=lambda: (
            datetime.now().strftime("%Y%m%dT%H%M%S%f") + "-" + uuid.uuid4().hex[:8]
        )
    )
    created_at: str = field(
        default_factory=lambda: datetime.now().isoformat(timespec="seconds")
    )
    # Extra top-level record fields (e.g. a plan capture's `plan` metadata).
    extra: dict = field(default_factory=dict)

    def to_record(self) -> dict:
        return {
            **self.extra,
            "id": self.id,
            "title": self.title,
            "entity_type": self.entity_type,
            "content": self.content,
            "links": self.links,
            "provenance": self.provenance.as_dict(),
            "created_at": self.created_at,
        }


_selected_wiki: str | None = None


def select_wiki(name: str | None) -> None:
    """Record the process-wide ``--wiki`` choice (highest precedence)."""
    global _selected_wiki
    _selected_wiki = name


def selected_wiki() -> str | None:
    return _selected_wiki


def wiki_root(name: str | None = None) -> Path:
    """The wiki root for this process.

    First match wins: an explicit ``--wiki <name>`` (via ``name`` or
    select_wiki), ``WIKI_PATH``, ``[wikis] default`` in wiki.toml, then
    ``~/code/wiki``. An unknown ``name`` raises WikiSelectionError listing
    the configured names: it never falls back to another wiki. A wiki.toml
    that cannot be loaded raises WikiRootError (path + reason + a WIKI_PATH
    hint) unless WIKI_PATH or an explicit name chose the wiki: never a
    silent fallback to ``~/code/wiki``.
    """
    chosen = name if name is not None else _selected_wiki
    if chosen is not None:
        return _named_wiki(chosen)
    env = os.environ.get("WIKI_PATH")
    if env:
        return Path(env)
    from . import config as config_mod

    try:
        cfg = config_mod.load_config()
    except config_mod.ConfigError as e:
        # ConfigError text already carries the path for syntax errors; prefix
        # the path only when the reason does not name it, so the message
        # prints the config path exactly once.
        reason = str(e)
        path = str(config_mod.config_path())
        if path not in reason:
            reason = f"{path}: {reason}"
        raise WikiRootError(
            f"{reason}; set WIKI_PATH to use a wiki in the meantime"
        ) from e
    if cfg.wikis.default:
        return _named_wiki(cfg.wikis.default, cfg)
    return Path.home() / "code" / "wiki"


def _stop_with_wiki_error(e: Exception, interactive: bool | None) -> None:
    """Print the one-line error and exit 2 for the bin/ entry points.

    A pop-up pane closes as soon as the process exits, so in interactive
    mode keep the message visible until the user presses Enter; no waiting
    when the run is non-interactive or when stdin is not a terminal.
    """
    print(f"wiki: {e}", file=sys.stderr)
    try:
        tty = sys.stdin is not None and sys.stdin.isatty()
    except (ValueError, OSError):
        tty = False
    if interactive is not False and tty:
        print("press Enter to close this pane", file=sys.stderr)
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
    raise SystemExit(2)


def wiki_root_or_exit(*, interactive: bool | None = None) -> Path:
    """``wiki_root()`` for the bin/ entry points (actions and pop-up panes).

    On WikiRootError or WikiSelectionError: the same one-line stderr error
    the CLI prints (config path + reason + WIKI_PATH hint), exit 2, no
    traceback, nothing written. ``interactive`` forces the pause behaviour;
    the default leaves it to stdin being a terminal.
    """
    try:
        return wiki_root()
    except (WikiRootError, WikiSelectionError) as e:
        _stop_with_wiki_error(e, interactive)


def _named_wiki(name: str, cfg=None) -> Path:
    from . import config as config_mod

    if cfg is None:
        try:
            cfg = config_mod.load_config()
        except config_mod.ConfigError as e:
            raise WikiSelectionError(f"bad wiki.toml: {e}") from e
    name = str(name)
    if name not in cfg.wikis.roots:
        known = ", ".join(sorted(cfg.wikis.roots)) or "(none configured)"
        raise WikiSelectionError(
            f"unknown wiki {name!r}; configured wikis: {known}"
        )
    return Path(os.path.expanduser(cfg.wikis.roots[name]))


def log_append(log_file: Path, entry: str) -> None:
    """Append one entry to log.md with a single O_APPEND write.

    Matches the existing log.md convention: '## [YYYY-MM-DD] op | details'.
    One write() call per entry keeps concurrent appends from interleaving.
    """
    data = entry.encode("utf-8")
    fd = os.open(str(log_file), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


class CaptureInbox:
    """One file per capture, atomically created, under <wiki>/inbox/."""

    def __init__(self, wiki_path: Path | None = None):
        self.wiki_path = Path(wiki_path) if wiki_path else wiki_root()
        self.inbox_dir = self.wiki_path / "inbox"
        self.log_file = self.wiki_path / "log.md"

    def write(self, capture: Capture, vocab: Vocabulary) -> Path:
        """Validate at the write boundary and land the capture in the inbox.

        Raises VocabularyViolation on any out-of-vocabulary type or
        predicate. Nothing is normalized or coerced.
        """
        vocab.check_capture(capture.entity_type, capture.links)
        # Range axioms are enforced here (the write boundary), not just by
        # the advisory audit: the target of a ranged predicate must resolve
        # to a record or page of a type inside the range (part_of → plan).
        check_ranges(self.wiki_path, capture.links, vocab)
        if vocab.missing_part_of(capture.links):
            # Owner decision (PR 7): part_of is never fatal. One stderr line,
            # the capture still lands.
            print(
                "note: 'part_of' is not in the loaded vocabulary; the link was "
                "kept - run `wiki migrate vocabulary` to add the predicate",
                file=sys.stderr,
            )
        if not capture.title.strip():
            raise CaptureError("capture title must be non-empty")
        if not capture.content.strip():
            raise CaptureError("capture content must be non-empty")

        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        record = capture.to_record()
        payload = (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode(
            "utf-8"
        )

        # Atomic create: O_EXCL with a unique name. Retry on the (practically
        # impossible) collision with a fresh id.
        for _ in range(5):
            path = self.inbox_dir / f"{capture.id}.json"
            try:
                fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                break
            except FileExistsError:
                capture.id = (
                    datetime.now().strftime("%Y%m%dT%H%M%S%f")
                    + "-"
                    + uuid.uuid4().hex[:8]
                )
                record = capture.to_record()
                payload = (
                    json.dumps(record, indent=2, ensure_ascii=False) + "\n"
                ).encode("utf-8")
        else:
            raise CaptureError(
                f"could not allocate a unique inbox name under {self.inbox_dir}"
            )

        try:
            os.write(fd, payload)
        finally:
            os.close(fd)

        date = datetime.now().strftime("%Y-%m-%d")
        log_append(self.log_file, f"\n## [{date}] capture | {capture.title}")
        index_capture_record(self.wiki_path, path)
        return path

    def pending(self) -> list[Path]:
        if not self.inbox_dir.exists():
            return []
        return sorted(p for p in self.inbox_dir.glob("*.json"))
