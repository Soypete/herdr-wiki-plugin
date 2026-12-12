"""Optional auto-organize (PR 3): wiki.toml config, threshold-triggered
detached organize after a capture, plan default_ttl from config.

The loader follows workers_config.py: absent file = today's behavior
(no auto-organize, 7d plan TTL). Lock contention is a silent skip - the
detached child runs `wiki organize --daemon`, whose single-writer lock
turns contention into a logged skip (exit 0).
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import haikei_wiki.cli as cli
from haikei_wiki import config as config_mod
from haikei_wiki import organizer
from haikei_wiki.plan_registry import PlanRegistry

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "haikei_wiki" / "starter_tbox.toml"


def _isolate(tmp_path: Path, monkeypatch) -> Path:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    monkeypatch.setenv("WIKI_PATH", str(wiki))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return wiki


def _write_wiki_toml(tmp_path: Path, text: str) -> None:
    (tmp_path / "cfg" / "wiki.toml").write_text(text)


def _pending(wiki: Path) -> int:
    return len(list((wiki / "inbox").glob("*.json")))


# --- config loader ------------------------------------------------------------


def test_config_defaults_when_file_absent(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    cfg = config_mod.load_config()
    assert cfg.source is None
    assert cfg.organize.auto is False
    assert cfg.organize.mode == "on-capture"
    assert cfg.organize.min_pending == 5
    assert cfg.organize.interval == "15m"
    assert cfg.plans.default_ttl == "7d"


def test_config_loads_overrides(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(
        tmp_path,
        '[organize]\nauto = true\nmode = "interval"\nmin_pending = 2\ninterval = "5m"\n\n[plans]\ndefault_ttl = "1d"\n',
    )
    cfg = config_mod.load_config()
    assert cfg.source is not None
    assert cfg.organize.auto is True
    assert cfg.organize.mode == "interval"
    assert cfg.organize.min_pending == 2
    assert cfg.organize.interval == "5m"
    assert cfg.plans.default_ttl == "1d"
    assert config_mod.duration_seconds("5m") == 300
    assert config_mod.duration_seconds("7d") == 7 * 86400
    assert config_mod.duration_seconds("2w") == 14 * 86400


def test_config_rejects_bad_values(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    for bad in (
        '[organize]\nmode = "sometimes"\n',
        "[organize]\nmin_pending = -1\n",
        "[organize]\ninterval = \"soon\"\n",
        "[plans]\ndefault_ttl = \"0d\"\n",
        '[plans]\ndefault_ttl = "45s"\n',
        "not toml at all [[[\n",
    ):
        _write_wiki_toml(tmp_path, bad)
        try:
            config_mod.load_config()
        except config_mod.ConfigError:
            pass
        else:
            raise AssertionError(f"bad config accepted: {bad!r}")


def test_auto_must_be_a_toml_boolean(tmp_path, monkeypatch):
    """auto = \"false\" (a string) used to turn auto-organize ON via bool()."""
    _isolate(tmp_path, monkeypatch)
    for bad in ('[organize]\nauto = "false"\n', "[organize]\nauto = 1\n"):
        _write_wiki_toml(tmp_path, bad)
        try:
            config_mod.load_config()
        except config_mod.ConfigError:
            pass
        else:
            raise AssertionError(f"non-boolean auto accepted: {bad!r}")


def test_duration_uses_the_plan_registry_language(tmp_path, monkeypatch):
    """One parser, one set of units (m/h/d/w): config accepts exactly what
    plan start accepts, so a default_ttl the config loader accepts can
    never be rejected later by plan start with 'bad duration'."""
    _isolate(tmp_path, monkeypatch)
    for good in ("90m", "12h", "7d", "2w"):
        assert config_mod.duration_seconds(good) > 0
    for bad in ("45s", "90", "soon", "", "0d", "-5m"):
        try:
            config_mod.duration_seconds(bad)
        except config_mod.ConfigError:
            pass
        else:
            raise AssertionError(f"bad duration accepted: {bad!r}")


# --- maybe_auto_organize --------------------------------------------------------


def _spawn_recorder():
    calls = []

    def spawn():
        calls.append(True)

    return spawn, calls


def test_auto_flag_off_does_nothing(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nauto = false\nmin_pending = 0\n")
    for i in range(9):
        (wiki / "inbox").mkdir(exist_ok=True)
        (wiki / "inbox" / f"rec-{i}.json").write_text(
            json.dumps({"id": f"rec-{i}", "title": "t", "entity_type": "claim", "content": "c"})
        )
    spawn, calls = _spawn_recorder()
    organizer.maybe_auto_organize(wiki, spawn=spawn)
    assert calls == []


def test_threshold_not_met_does_nothing(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nauto = true\nmin_pending = 5\n")
    for i in range(2):
        (wiki / "inbox").mkdir(exist_ok=True)
        (wiki / "inbox" / f"rec-{i}.json").write_text(
            json.dumps({"id": f"rec-{i}", "title": "t", "entity_type": "claim", "content": "c"})
        )
    spawn, calls = _spawn_recorder()
    organizer.maybe_auto_organize(wiki, spawn=spawn)
    assert calls == []


def test_threshold_met_spawns_detached_run(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nauto = true\nmode = \"on-capture\"\nmin_pending = 2\n")
    for i in range(2):
        (wiki / "inbox").mkdir(exist_ok=True)
        (wiki / "inbox" / f"rec-{i}.json").write_text(
            json.dumps({"id": f"rec-{i}", "title": "t", "entity_type": "claim", "content": "c"})
        )
    spawn, calls = _spawn_recorder()
    organizer.maybe_auto_organize(wiki, spawn=spawn)
    assert calls == [True]


def test_interval_mode_leaves_captures_alone(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(
        tmp_path, "[organize]\nauto = true\nmode = \"interval\"\nmin_pending = 0\n"
    )
    (wiki / "inbox").mkdir()
    (wiki / "inbox" / "rec-0.json").write_text(
        json.dumps({"id": "rec-0", "title": "t", "entity_type": "claim", "content": "c"})
    )
    spawn, calls = _spawn_recorder()
    organizer.maybe_auto_organize(wiki, spawn=spawn)
    assert calls == []


def test_spawn_failure_never_fails_the_capture(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nauto = true\nmin_pending = 0\n")
    (wiki / "inbox").mkdir()
    (wiki / "inbox" / "rec-0.json").write_text(
        json.dumps({"id": "rec-0", "title": "t", "entity_type": "claim", "content": "c"})
    )

    def boom():
        raise OSError("no python, no problem")

    organizer.maybe_auto_organize(wiki, spawn=boom)  # must not raise


def test_capture_triggers_auto_organize_end_to_end(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nauto = true\nmin_pending = 1\n")
    calls = []
    monkeypatch.setattr(organizer, "_spawn_detached_organize", lambda w=None: calls.append(True))
    assert cli.main(["capture", "--title", "t", "--type", "claim", "--content", "c"]) == 0
    assert calls == [True]
    assert _pending(wiki) == 1


def test_capture_without_config_does_not_spawn(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(organizer, "_spawn_detached_organize", lambda w=None: calls.append(True))
    assert cli.main(["capture", "--title", "t", "--type", "claim", "--content", "c"]) == 0
    assert calls == []


# --- the detached pass actually runs (no stubs) -------------------------------


def _wait_for(cond, timeout: float = 25.0, step: float = 0.25) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(step)
    return cond()


def _e2e_env(tmp_path: Path) -> dict:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    (cfg / "wiki.toml").write_text("[organize]\nauto = true\nmin_pending = 1\n")
    env = dict(os.environ)
    env.update(
        {
            "WIKI_PATH": str(wiki),
            "HERDR_PLUGIN_CONFIG_DIR": str(cfg),
            "HERDR_PLUGIN_STATE_DIR": str(tmp_path / "state"),
            # prove the child works without inherited path help: bin/wiki only
            # fixes sys.path in its own process
            "PYTHONPATH": "",
        }
    )
    return env


def _organized(wiki: Path) -> bool:
    pending = list((wiki / "inbox").glob("*.json"))
    pages = list(wiki.rglob("*.md"))
    return not pending and len(pages) > 1  # log.md + at least one organized page


def test_bin_wiki_capture_auto_organizes_from_any_cwd(tmp_path):
    """bin/wiki capture from outside the repo must leave zero pending records.

    Regression: _spawn_detached_organize ran '<python> -m haikei_wiki', but
    bin/wiki only puts the repo root on sys.path in its own process, so the
    child could not import haikei_wiki and its stderr went to DEVNULL -
    captures accumulated and nothing ever organized.
    """
    env = _e2e_env(tmp_path)
    wiki = Path(env["WIKI_PATH"])
    proc = subprocess.run(
        [
            str(ROOT / "bin" / "wiki"),
            "capture",
            "--title",
            "auto e2e",
            "--type",
            "claim",
            "--content",
            "body",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert _wait_for(lambda: _organized(wiki)), (
        f"inbox not drained by the detached pass; stdout={proc.stdout!r}"
    )
    # child output lands in the daemon log, not DEVNULL
    assert (Path(env["HERDR_PLUGIN_STATE_DIR"]) / "organize-daemon.log").exists()


def test_capture_popup_triggers_auto_organize(tmp_path):
    """The herdr capture popup (bin/wiki_capture.py) triggers auto-organize
    too, not just the CLI."""
    env = _e2e_env(tmp_path)
    wiki = Path(env["WIKI_PATH"])
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "bin" / "wiki_capture.py"),
            "--title",
            "popup e2e",
            "--type",
            "claim",
            "--content",
            "body",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "captured:" in proc.stdout
    assert _wait_for(lambda: _organized(wiki)), (
        f"inbox not drained by the detached pass; stdout={proc.stdout!r}"
    )


def test_spawn_wiring_pythonpath_wiki_path_and_daemon_log(tmp_path, monkeypatch):
    """The detached child gets the repo root on PYTHONPATH, an absolute
    resolved WIKI_PATH, and the daemon log (not DEVNULL) for output."""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    state = tmp_path / "state"
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(state))
    captured = {}

    class FakeProc:
        pass

    def fake_popen(cmd, stdin=None, stdout=None, stderr=None, start_new_session=False, env=None):
        captured.update(cmd=cmd, stdin=stdin, stdout=stdout, stderr=stderr, env=env)
        return FakeProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    organizer._spawn_detached_organize(wiki)
    assert captured["cmd"] == [sys.executable, "-m", "haikei_wiki", "organize", "--daemon"]
    assert captured["env"]["PYTHONPATH"].startswith(str(ROOT))
    assert captured["env"]["WIKI_PATH"] == str(wiki.resolve())
    assert Path(captured["stdout"].name) == state / "organize-daemon.log"
    assert "a" in captured["stdout"].mode


def test_bad_wiki_toml_prints_stderr_on_capture(tmp_path, monkeypatch, capsys):
    wiki = _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nauto = oops\n")  # invalid TOML
    calls = []
    monkeypatch.setattr(organizer, "_spawn_detached_organize", lambda w=None: calls.append(True))
    assert cli.main(["capture", "--title", "t", "--type", "claim", "--content", "c"]) == 0
    err = capsys.readouterr().err
    assert "wiki.toml" in err
    assert calls == []


# --- plan default_ttl from config ------------------------------------------------


@pytest.mark.parametrize("ttl", ["90m", "12h", "7d", "2w"])
def test_every_accepted_default_ttl_works_in_plan_start(tmp_path, monkeypatch, ttl):
    """Every default_ttl the config accepts must also be accepted by plan
    start (one duration language end to end)."""
    _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, f'[plans]\ndefault_ttl = "{ttl}"\n')
    assert cli.main(["plan", "start", "--title", f"ttl {ttl}", "--content", "body", "--no-bind"]) == 0


def test_plan_start_without_config_keeps_7d(tmp_path, monkeypatch):
    wiki = _isolate(tmp_path, monkeypatch)
    assert cli.main(["plan", "start", "--title", "std ttl", "--content", "body", "--no-bind"]) == 0
    reg = PlanRegistry(wiki)
    rec = reg.get("P-0001")
    from datetime import datetime, timedelta, timezone

    expires = datetime.fromisoformat(rec.expires_at)
    now = datetime.now(timezone.utc)
    assert now + timedelta(days=6) < expires < now + timedelta(days=8)


# --- [organize] interval drives the daemon runner -------------------------------


def _fake_daemon(monkeypatch):
    import haikei_wiki.daemon as daemon_mod

    calls = []
    monkeypatch.setattr(daemon_mod, "loop", lambda interval_seconds: calls.append(("loop", interval_seconds)) or 0)
    monkeypatch.setattr(daemon_mod, "run_once", lambda: calls.append(("run_once", None)) or 0)
    return calls


def test_daemon_no_flag_loops_at_configured_interval(tmp_path, monkeypatch):
    """mode=interval + `wiki organize --daemon` (no --interval) loops at the
    configured [organize] interval (schedule with KeepAlive, not
    StartInterval)."""
    _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, '[organize]\nmode = "interval"\ninterval = "5m"\n')
    calls = _fake_daemon(monkeypatch)
    assert cli.main(["organize", "--daemon"]) == 0
    assert calls == [("loop", 300)]


def test_daemon_no_flag_stays_one_shot_in_on_capture_mode(tmp_path, monkeypatch):
    """Default (on-capture) mode keeps the launchd one-shot use: no --interval
    means exactly one run_once pass."""
    _isolate(tmp_path, monkeypatch)
    calls = _fake_daemon(monkeypatch)
    assert cli.main(["organize", "--daemon"]) == 0
    assert calls == [("run_once", None)]


def test_daemon_interval_flag_still_wins(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, '[organize]\nmode = "interval"\ninterval = "5m"\n')
    calls = _fake_daemon(monkeypatch)
    assert cli.main(["organize", "--daemon", "--interval", "60"]) == 0
    assert calls == [("loop", 60)]


def test_daemon_bad_config_falls_back_to_one_shot(tmp_path, monkeypatch, capsys):
    _isolate(tmp_path, monkeypatch)
    _write_wiki_toml(tmp_path, "[organize]\nmode = oops\n")
    calls = _fake_daemon(monkeypatch)
    assert cli.main(["organize", "--daemon"]) == 0
    assert calls == [("run_once", None)]
    assert "wiki.toml" in capsys.readouterr().err


# --- tests never touch the real state dir ---------------------------------------


def test_state_dir_is_isolated_to_tmp(tmp_path):
    """The autouse conftest fixture keeps every test off the real state dir.

    daemon.run_once()/organizer.organize() default their lock to
    state_dir()/organize.lock; parallel pytest runs used to contend on the
    machine-wide lock (test_daemon_skips_cleanly_when_lock_held failed
    ~1 run in 2 with 3 parallel runs).
    """
    from haikei_wiki.organizer import state_dir

    assert state_dir() == tmp_path / "plugin-state"
