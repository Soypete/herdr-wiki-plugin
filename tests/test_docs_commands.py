"""Keep the human command reference aligned with the installed parser."""

import argparse
from pathlib import Path

import pytest

from haikei_wiki import cli


class ParserCaptured(Exception):
    pass


def test_command_reference_covers_parser(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("WIKI_PATH", str(tmp_path / "wiki"))
    monkeypatch.setenv("HERDR_PLUGIN_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "state"))
    captured = []

    def capture_parser(parser, *args, **kwargs):
        captured.append(parser)
        raise ParserCaptured

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture_parser)
    with pytest.raises(ParserCaptured):
        cli.main([])
    root = captured[0]
    doc = (Path(__file__).resolve().parents[1] / "docs/commands.md").read_text()
    subparsers = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
    for name, parser in subparsers.choices.items():
        heading = f"### {name}\n"
        assert heading in doc, f"missing command {name}"
        section = doc.split(heading, 1)[1].split("\n### ", 1)[0].split("\n## ", 1)[0]
        for action in parser._actions:
            for option in action.option_strings:
                assert f"`{option}`" in section, f"{name}: missing {option}"
            if not action.option_strings and action.choices:
                for choice in action.choices:
                    assert f"`{choice}`" in section, f"{name}: missing action {choice}"
    assert "`--wiki" in doc
