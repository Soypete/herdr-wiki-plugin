"""Named wikis (issue #59): [wikis] in wiki.toml and the --wiki flag.

Selection order, first match wins: --wiki <name>, WIKI_PATH, [wikis]
default, ~/code/wiki. An unknown --wiki name is an error listing the
configured names and never falls back to another wiki.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import haikei_wiki.cli as cli
from haikei_wiki import config as config_mod
from haikei_wiki import organizer
from haikei_wiki.capture import (
    WikiSelectionError,
    select_wiki,
    wiki_root,
)

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "haikei_wiki" / "starter_tbox.toml"


@pytest.fixture(autouse=True)
def _reset_selection():
    select_wiki(None)
    yield
    select_wiki(None)


def _cfg(tmp_path: Path, monkeypatch, text: str | None) -> Path:
    cfg = tmp_path / "cfg"
    cfg.mkdir(exist_ok=True)
    (cfg / "tbox.toml").write_text(STARTER.read_text())
    if text is not None:
        (cfg / "wiki.toml").write_text(text)
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(cfg))
    return cfg


WIKIS_TOML = (
    '[wikis]\ndefault = "personal"\n\n'
    "[wikis.roots]\n"
    'personal = "~/code/wiki"\n'
    'work = "~/code/work-wiki"\n'
)


# --- resolution order ---------------------------------------------------------


def test_wiki_flag_wins_over_wiki_path(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "from-env"))
    assert wiki_root("work") == Path.home() / "code" / "work-wiki"


def test_wiki_path_wins_over_default(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "from-env"))
    assert wiki_root() == tmp_path / "from-env"


def test_default_wins_over_builtin(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    monkeypatch.delenv("WIKI_PATH", raising=False)
    assert wiki_root() == Path.home() / "code" / "wiki"
    # prove it is the [wikis] default, not the built-in: rename the root
    _cfg(
        tmp_path,
        monkeypatch,
        '[wikis]\ndefault = "work"\n\n[wikis.roots]\nwork = "/tmp/elsewhere"\n',
    )
    assert wiki_root() == Path("/tmp/elsewhere")


def test_builtin_when_no_config_and_no_env(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, None)
    monkeypatch.delenv("WIKI_PATH", raising=False)
    assert wiki_root() == Path.home() / "code" / "wiki"


def test_no_wikis_table_behaves_as_before(tmp_path, monkeypatch):
    """A wiki.toml without [wikis] changes nothing about root selection."""
    _cfg(tmp_path, monkeypatch, "[organize]\nauto = false\n")
    monkeypatch.delenv("WIKI_PATH", raising=False)
    assert wiki_root() == Path.home() / "code" / "wiki"
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "env-wiki"))
    assert wiki_root() == tmp_path / "env-wiki"


def test_expands_user_in_root(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    monkeypatch.delenv("WIKI_PATH", raising=False)
    assert not str(wiki_root("personal")).startswith("~")
    assert wiki_root("personal") == Path.home() / "code" / "wiki"


# --- unknown name -------------------------------------------------------------


def test_unknown_name_errors_and_lists_configured(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    with pytest.raises(WikiSelectionError) as exc:
        wiki_root("nope")
    message = str(exc.value)
    assert "nope" in message
    assert "personal" in message and "work" in message


def test_unknown_name_never_falls_back(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "from-env"))
    with pytest.raises(WikiSelectionError):
        wiki_root("nope")


def test_cli_unknown_wiki_is_exit_2_and_runs_nothing(tmp_path, monkeypatch, capsys):
    _cfg(tmp_path, monkeypatch, WIKIS_TOML)
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "from-env"))
    rc = cli.main(["--wiki", "nope", "inbox"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "unknown wiki" in err
    assert "personal" in err and "work" in err


# --- config validation --------------------------------------------------------


def test_default_must_be_configured(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, '[wikis]\ndefault = "ghost"\n')
    with pytest.raises(config_mod.ConfigError):
        config_mod.load_config()


def test_root_must_be_a_nonempty_string(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, "[wikis.roots]\nwork = 3\n")
    with pytest.raises(config_mod.ConfigError):
        config_mod.load_config()


# --- the --wiki flag on commands ----------------------------------------------


def _wiki_dir(tmp_path: Path, name: str) -> Path:
    wiki = tmp_path / name
    wiki.mkdir()
    (wiki / "log.md").write_text("# Wiki Log\n")
    return wiki


def test_cli_wiki_flag_selects_capture_target(tmp_path, monkeypatch):
    _cfg(
        tmp_path,
        monkeypatch,
        f'[wikis.roots]\npersonal = "{tmp_path / "personal"}"\n'
        f'work = "{tmp_path / "work"}"\n',
    )
    personal = _wiki_dir(tmp_path, "personal")
    work = _wiki_dir(tmp_path, "work")

    assert cli.main(
        ["--wiki", "work", "capture", "--title", "t", "--type", "claim", "--content", "c"]
    ) == 0
    assert list((work / "inbox").glob("*.json"))
    assert not (personal / "inbox").exists()


def test_cli_wiki_flag_after_subcommand(tmp_path, monkeypatch):
    _cfg(
        tmp_path,
        monkeypatch,
        f'[wikis.roots]\nwork = "{tmp_path / "work"}"\n',
    )
    work = _wiki_dir(tmp_path, "work")
    assert cli.main(
        ["capture", "--wiki", "work", "--title", "t", "--type", "claim", "--content", "c"]
    ) == 0
    assert list((work / "inbox").glob("*.json"))


def test_cli_wiki_equals_form(tmp_path, monkeypatch):
    _cfg(
        tmp_path,
        monkeypatch,
        f'[wikis.roots]\nwork = "{tmp_path / "work"}"\n',
    )
    work = _wiki_dir(tmp_path, "work")
    assert cli.main(["--wiki=work", "inbox"]) == 0
    assert (work / "log.md").exists()


def test_cli_wiki_flag_overrides_wiki_path(tmp_path, monkeypatch):
    _cfg(
        tmp_path,
        monkeypatch,
        f'[wikis.roots]\nwork = "{tmp_path / "work"}"\n',
    )
    work = _wiki_dir(tmp_path, "work")
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "env-wiki"))
    assert cli.main(
        ["--wiki", "work", "capture", "--title", "t", "--type", "claim", "--content", "c"]
    ) == 0
    assert list((work / "inbox").glob("*.json"))


# --- two wikis do not share state or block each other --------------------------


def test_organize_lock_is_per_wiki(tmp_path, monkeypatch):
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    a = tmp_path / "a"
    b = tmp_path / "b"
    assert organizer.organize_lock_path(a) != organizer.organize_lock_path(b)
    # same wiki keeps the same lock path
    assert organizer.organize_lock_path(a) == organizer.organize_lock_path(a)


def test_two_wikis_organize_independently(tmp_path, monkeypatch):
    """A held lock for wiki A does not stop wiki B from organizing."""
    from haikei_wiki.organizer import organize
    from haikei_wiki.vocabulary import load_vocabulary

    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    wikis = []
    for name in ("a", "b"):
        wiki = _wiki_dir(tmp_path, name)
        inbox = wiki / "inbox"
        inbox.mkdir()
        (inbox / "rec.json").write_text(
            json.dumps(
                {
                    "id": "rec",
                    "title": name,
                    "entity_type": "claim",
                    "content": f"body {name}",
                    "links": [],
                    "created_at": "2026-10-01T14:44:48",
                }
            )
        )
        wikis.append(wiki)
    a, b = wikis
    # hold A's lock
    lock_a = organizer.organize_lock_path(a)
    lock_a.parent.mkdir(parents=True, exist_ok=True)
    lock_a.write_text("pid=1 ts=held\n")

    with pytest.raises(organizer.OrganizerError):
        organize(wiki_path=a, vocab=load_vocabulary(STARTER))
    result = organize(wiki_path=b, vocab=load_vocabulary(STARTER))
    assert len(result.organized) == 1
    assert not list((b / "inbox").glob("*.json"))


# --- broken wiki.toml: stop, never fall back (follow-up to #60) -----------------

# A typo: [wikis.roots is missing its closing bracket (the #60 follow-up repro:
# default = "work" plus a typo must never capture into ~/code/wiki).
BROKEN_TOML = '[wikis]\ndefault = "work"\n\n[wikis.roots\nwork = "/tmp/nowhere"\n'
# A semantic break with a deterministic reason: default names nothing configured.
SEMANTIC_BROKEN_TOML = '[wikis]\ndefault = "ghost"\n'


def _home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    return home


def _broken_env(tmp_path, monkeypatch, text: str):
    """Broken wiki.toml + temp HOME + no WIKI_PATH: the old fallback would be
    <home>/code/wiki."""
    cfg = _cfg(tmp_path, monkeypatch, text)
    home = _home(tmp_path, monkeypatch)
    monkeypatch.delenv("WIKI_PATH", raising=False)
    return cfg, home


def _one_error_line(err: str) -> str:
    assert err.endswith("\n") and err.count("\n") == 1, f"not one line: {err!r}"
    assert "Traceback" not in err
    return err.rstrip("\n")


def _capture_argv():
    return ["capture", "--title", "t", "--type", "claim", "--content", "c"]


def test_broken_config_stops_capture_and_writes_nothing(tmp_path, monkeypatch, capsys):
    cfg, home = _broken_env(tmp_path, monkeypatch, BROKEN_TOML)
    assert cli.main(_capture_argv()) == 2
    out, err = capsys.readouterr()
    assert out == ""
    line = _one_error_line(err)
    assert str(cfg / "wiki.toml") in line
    assert "WIKI_PATH" in line
    assert not (home / "code" / "wiki").exists()


def test_broken_config_message_names_path_and_reason(tmp_path, monkeypatch, capsys):
    cfg, _home_dir = _broken_env(tmp_path, monkeypatch, SEMANTIC_BROKEN_TOML)
    assert cli.main(["inbox"]) == 2
    line = _one_error_line(capsys.readouterr().err)
    assert str(cfg / "wiki.toml") in line
    assert "ghost" in line


@pytest.mark.parametrize(
    "argv",
    [
        ["inbox"],
        ["claims"],
        ["search", "anything"],
        ["stats"],
        ["organize"],
        ["show", "decision/foo"],
        ["plan", "status"],
    ],
)
def test_broken_config_stops_every_wiki_command(tmp_path, monkeypatch, capsys, argv):
    cfg, home = _broken_env(tmp_path, monkeypatch, BROKEN_TOML)
    assert cli.main(argv) == 2
    line = _one_error_line(capsys.readouterr().err)
    assert str(cfg / "wiki.toml") in line
    assert not (home / "code" / "wiki").exists()


def test_broken_config_wiki_path_still_works(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, BROKEN_TOML)
    env_wiki = _wiki_dir(tmp_path, "env-wiki")
    monkeypatch.setenv("WIKI_PATH", str(env_wiki))
    assert cli.main(_capture_argv()) == 0
    assert list((env_wiki / "inbox").glob("*.json"))


def test_broken_config_wiki_flag_still_errors(tmp_path, monkeypatch, capsys):
    _cfg(tmp_path, monkeypatch, BROKEN_TOML)
    assert cli.main(["--wiki", "work", "inbox"]) == 2
    assert "bad wiki.toml" in capsys.readouterr().err


def test_broken_config_wiki_free_commands_still_work(tmp_path, monkeypatch, capsys):
    _cfg(tmp_path, monkeypatch, BROKEN_TOML)
    _home(tmp_path, monkeypatch)
    assert cli.main(["vocab", "diff"]) == 0
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    assert "usage" in capsys.readouterr().out


def test_no_wiki_toml_capture_unchanged(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    _cfg(tmp_path, monkeypatch, None)
    monkeypatch.delenv("WIKI_PATH", raising=False)
    assert cli.main(_capture_argv()) == 0
    assert list((home / "code" / "wiki" / "inbox").glob("*.json"))


def test_valid_config_without_wikis_table_capture_unchanged(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    _cfg(tmp_path, monkeypatch, "[organize]\nauto = false\n")
    monkeypatch.delenv("WIKI_PATH", raising=False)
    assert cli.main(_capture_argv()) == 0
    assert list((home / "code" / "wiki" / "inbox").glob("*.json"))


# --- the daemon and the detached organize log it, never a fallback wiki ---------


def test_daemon_logs_broken_config_and_never_falls_back(tmp_path, monkeypatch, capsys):
    cfg, home = _broken_env(tmp_path, monkeypatch, BROKEN_TOML)
    state = tmp_path / "state"
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(state))
    assert cli.main(["organize", "--daemon"]) == 2
    line = _one_error_line(capsys.readouterr().err)
    assert str(cfg / "wiki.toml") in line
    log = state / "organize-daemon.log"
    assert log.exists()
    assert str(cfg / "wiki.toml") in log.read_text()
    assert not (home / "code" / "wiki").exists()


def test_daemon_with_wiki_path_still_runs(tmp_path, monkeypatch, capsys):
    _cfg(tmp_path, monkeypatch, BROKEN_TOML)
    env_wiki = _wiki_dir(tmp_path, "env-wiki")
    monkeypatch.setenv("WIKI_PATH", str(env_wiki))
    assert cli.main(["organize", "--daemon"]) == 0
    assert "ignoring bad wiki.toml" in capsys.readouterr().err


def test_daemon_run_once_logs_broken_config(tmp_path, monkeypatch, capsys):
    from haikei_wiki.daemon import log_file_path, run_once

    cfg, home = _broken_env(tmp_path, monkeypatch, BROKEN_TOML)
    assert run_once() == 1
    assert str(cfg / "wiki.toml") in log_file_path().read_text()
    assert "organize failed" in capsys.readouterr().err
    assert not (home / "code" / "wiki").exists()


def _spawn_recorder():
    calls = []

    def spawn():
        calls.append(True)

    return spawn, calls


def test_auto_organize_never_spawns_on_broken_config(tmp_path, monkeypatch, capsys):
    wiki = _wiki_dir(tmp_path, "env-wiki")
    _cfg(
        tmp_path,
        monkeypatch,
        '[organize]\nauto = true\nmin_pending = 1\n\n[wikis.roots\nbroken\n',
    )
    (wiki / "inbox").mkdir()
    (wiki / "inbox" / "rec.json").write_text(
        json.dumps(
            {
                "id": "rec",
                "title": "t",
                "entity_type": "claim",
                "content": "c",
                "links": [],
                "created_at": "2026-10-01T14:44:48",
            }
        )
    )
    spawn, calls = _spawn_recorder()
    organizer.maybe_auto_organize(wiki, spawn=spawn)
    assert calls == []
    assert "ignoring bad wiki.toml" in capsys.readouterr().err


def test_detached_child_gets_explicit_wiki_path_never_fallback(tmp_path, monkeypatch):
    """The spawned pass runs with WIKI_PATH pinned to the chosen wiki: even a
    child that cannot read its own config can never organize a fallback wiki."""
    import subprocess as subprocess_mod

    _cfg(
        tmp_path,
        monkeypatch,
        f'[wikis]\ndefault = "work"\n\n[wikis.roots]\nwork = "{tmp_path / "work"}"\n',
    )
    work = _wiki_dir(tmp_path, "work")
    monkeypatch.delenv("WIKI_PATH", raising=False)

    captured = {}

    class _FakePopen:
        def __init__(self, cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs["env"]

    monkeypatch.setattr(subprocess_mod, "Popen", _FakePopen)
    organizer._spawn_detached_organize()
    assert captured["env"]["WIKI_PATH"] == str(work.resolve())
    assert "organize" in captured["cmd"] and "--daemon" in captured["cmd"]


# --- the error prints the config path exactly once ---------------------------


def test_broken_config_message_prints_the_path_once(tmp_path, monkeypatch, capsys):
    """Syntax errors already carry the path inside the ConfigError text; the
    wrapper must not prefix it a second time."""
    cfg, _home_dir = _broken_env(tmp_path, monkeypatch, BROKEN_TOML)
    assert cli.main(_capture_argv()) == 2
    line = _one_error_line(capsys.readouterr().err)
    assert line.count(str(cfg / "wiki.toml")) == 1


def test_broken_config_semantic_reason_names_the_path_once(tmp_path, monkeypatch, capsys):
    cfg, _home_dir = _broken_env(tmp_path, monkeypatch, SEMANTIC_BROKEN_TOML)
    assert cli.main(["inbox"]) == 2
    line = _one_error_line(capsys.readouterr().err)
    assert line.count(str(cfg / "wiki.toml")) == 1


# --- bin/ entry points: same one-line error, exit 2, nothing written ----------


def _run_bin(tmp_path, monkeypatch, script, *args, stdin="", extra_env=None):
    """Run a bin/ entry point as a subprocess against a broken wiki.toml.

    Inherited HERDR_* and WIKI_* env is stripped so the subprocess sees only
    what the test sets; it never touches the live wiki. stdin is a pipe
    (never a tty), so an interactive pause would hang the test.
    """
    cfg, home = _broken_env(tmp_path, monkeypatch, BROKEN_TOML)
    state = tmp_path / "state"
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(state))
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("HERDR_", "WIKI_"))
    }
    env["HOME"] = str(home)
    env["HERDR_PLUGIN_CONFIG_DIR"] = str(cfg)
    env["HERDR_PLUGIN_STATE_DIR"] = str(state)
    env.update(extra_env or {})
    proc = subprocess.run(
        [sys.executable, str(ROOT / "bin" / script), *args],
        capture_output=True,
        text=True,
        env=env,
        input=stdin,
        timeout=60,
    )
    return proc, cfg, home, state


def test_bin_organize_reports_broken_config(tmp_path, monkeypatch):
    proc, cfg, home, state = _run_bin(tmp_path, monkeypatch, "wiki_organize.py")
    assert proc.returncode == 2
    line = _one_error_line(proc.stderr)
    assert str(cfg / "wiki.toml") in line
    assert "WIKI_PATH" in line
    assert proc.stdout == ""
    assert not (home / "code" / "wiki").exists()


def test_bin_search_ui_reports_broken_config_noninteractive(tmp_path, monkeypatch):
    proc, cfg, home, state = _run_bin(
        tmp_path,
        monkeypatch,
        "wiki_search_ui.py",
        extra_env={"WIKI_SEARCH_QUERY": "anything"},
    )
    assert proc.returncode == 2
    line = _one_error_line(proc.stderr)
    assert str(cfg / "wiki.toml") in line
    assert proc.stdout == ""
    assert not (state / "last_search.json").exists()
    assert not (home / "code" / "wiki").exists()


def test_bin_search_ui_interactive_reports_broken_config_before_loop(tmp_path, monkeypatch):
    proc, cfg, home, state = _run_bin(tmp_path, monkeypatch, "wiki_search_ui.py")
    assert proc.returncode == 2
    line = _one_error_line(proc.stderr)
    assert str(cfg / "wiki.toml") in line
    assert proc.stdout == ""
    assert not (home / "code" / "wiki").exists()


def test_bin_capture_ui_reports_broken_config_before_first_prompt(tmp_path, monkeypatch):
    """The popup used to ask for type, title and content first, so the typed
    note was lost when wiki_root() finally failed. The check comes first."""
    proc, cfg, home, state = _run_bin(tmp_path, monkeypatch, "wiki_capture_ui.py")
    assert proc.returncode == 2
    line = _one_error_line(proc.stderr)
    assert str(cfg / "wiki.toml") in line
    assert proc.stdout == ""
    assert "title>" not in proc.stdout
    assert not (home / "code" / "wiki").exists()


def test_bin_capture_ui_noninteractive_reports_broken_config(tmp_path, monkeypatch):
    proc, cfg, home, state = _run_bin(
        tmp_path,
        monkeypatch,
        "wiki_capture_ui.py",
        extra_env={
            "WIKI_CAPTURE_TITLE": "t",
            "WIKI_CAPTURE_TYPE": "claim",
            "WIKI_CAPTURE_CONTENT": "c",
        },
    )
    assert proc.returncode == 2
    line = _one_error_line(proc.stderr)
    assert str(cfg / "wiki.toml") in line
    assert proc.stdout == ""
    assert not (home / "code" / "wiki").exists()


def test_bin_capture_reports_broken_config(tmp_path, monkeypatch):
    proc, cfg, home, state = _run_bin(
        tmp_path,
        monkeypatch,
        "wiki_capture.py",
        "--title",
        "t",
        "--type",
        "claim",
        "--content",
        "c",
    )
    assert proc.returncode == 2
    line = _one_error_line(proc.stderr)
    assert str(cfg / "wiki.toml") in line
    assert proc.stdout == ""
    assert not (home / "code" / "wiki").exists()


def test_bin_search_never_needs_the_wiki(tmp_path, monkeypatch):
    """bin/wiki_search.py only opens the popup pane: it must exit 0 with a
    broken config (the popup itself reports the error). A fake herdr binary
    keeps the test away from the live session."""
    fake = tmp_path / "fake-herdr"
    fake.write_text("#!/bin/sh\nprintf '{}\\n'\n")
    fake.chmod(0o755)
    proc, cfg, home, state = _run_bin(
        tmp_path, monkeypatch, "wiki_search.py", extra_env={"HERDR_BIN_PATH": str(fake)}
    )
    assert proc.returncode == 0
    assert not (home / "code" / "wiki").exists()


def test_bin_context_dump_never_needs_the_wiki(tmp_path, monkeypatch):
    proc, cfg, home, state = _run_bin(tmp_path, monkeypatch, "wiki_context_dump.py")
    assert proc.returncode == 0
    assert f"HERDR_PLUGIN_CONFIG_DIR={cfg}" in proc.stdout
    assert not (home / "code" / "wiki").exists()


# --- wiki_root_or_exit: the shared bin/ helper --------------------------------


class _NotTTY:
    def isatty(self):
        return False


class _TTY:
    def isatty(self):
        return True


def _patch_failing_wiki_root(monkeypatch, capture_mod, message="bad wiki.toml: boom"):
    def _raise(*args, **kwargs):
        raise capture_mod.WikiRootError(message)

    monkeypatch.setattr(capture_mod, "wiki_root", _raise)


def _patch_wait_recorder(monkeypatch):
    waited = []

    def _fake_input(*args, **kwargs):
        waited.append(True)
        return ""

    monkeypatch.setattr("builtins.input", _fake_input)
    return waited


def test_wiki_root_or_exit_exits_2_one_line_no_wait_when_not_tty(
    tmp_path, monkeypatch, capsys
):
    from haikei_wiki import capture as capture_mod

    _patch_failing_wiki_root(monkeypatch, capture_mod)
    monkeypatch.setattr(sys, "stdin", _NotTTY())
    waited = _patch_wait_recorder(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        capture_mod.wiki_root_or_exit()
    assert exc.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    line = _one_error_line(err)
    assert line == "wiki: bad wiki.toml: boom"
    assert waited == []


def test_wiki_root_or_exit_waits_for_enter_when_interactive(tmp_path, monkeypatch, capsys):
    """Pop-up panes close as soon as the process exits: with a tty stdin the
    error stays visible until the user presses Enter."""
    from haikei_wiki import capture as capture_mod

    _patch_failing_wiki_root(monkeypatch, capture_mod)
    monkeypatch.setattr(sys, "stdin", _TTY())
    waited = _patch_wait_recorder(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        capture_mod.wiki_root_or_exit()
    assert exc.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    lines = err.splitlines()
    assert lines[0] == "wiki: bad wiki.toml: boom"
    assert "Enter" in err
    assert waited == [True]


def test_wiki_root_or_exit_no_wait_when_noninteractive_flag(tmp_path, monkeypatch, capsys):
    """Env-driven (non-interactive) runs never wait, even with a tty stdin."""
    from haikei_wiki import capture as capture_mod

    _patch_failing_wiki_root(monkeypatch, capture_mod)
    monkeypatch.setattr(sys, "stdin", _TTY())
    waited = _patch_wait_recorder(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        capture_mod.wiki_root_or_exit(interactive=False)
    assert exc.value.code == 2
    line = _one_error_line(capsys.readouterr().err)
    assert line == "wiki: bad wiki.toml: boom"
    assert waited == []


def test_wiki_root_or_exit_handles_selection_error_too(tmp_path, monkeypatch, capsys):
    from haikei_wiki import capture as capture_mod

    def _raise(*args, **kwargs):
        raise capture_mod.WikiSelectionError("unknown wiki 'ghost'")

    monkeypatch.setattr(capture_mod, "wiki_root", _raise)
    monkeypatch.setattr(sys, "stdin", _NotTTY())
    waited = _patch_wait_recorder(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        capture_mod.wiki_root_or_exit()
    assert exc.value.code == 2
    line = _one_error_line(capsys.readouterr().err)
    assert line == "wiki: unknown wiki 'ghost'"
    assert waited == []
