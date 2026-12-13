"""Named wikis (issue #59): [wikis] in wiki.toml and the --wiki flag.

Selection order, first match wins: --wiki <name>, WIKI_PATH, [wikis]
default, ~/code/wiki. An unknown --wiki name is an error listing the
configured names and never falls back to another wiki.
"""

import json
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
