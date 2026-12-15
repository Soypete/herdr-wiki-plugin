# Contributing

Contributions are welcome. Start with the [documentation](https://soypete.github.io/herdr-wiki-plugin/) and search existing issues before proposing a change. Named wikis have landed; the open multi-wiki follow-ups (choosing a wiki from the herdr session or the repository, search across several roots, claims scoped to the owning wiki, sharing a wiki between machines) are listed under [Multi-wiki](docs/developer-machines.md#multi-wiki).

## Development

Clone the repository, then link the checkout into herdr:

```sh
herdr plugin link /path/to/herdr-wiki-plugin
herdr plugin action list --plugin herdr.wiki
```

Set up a virtual environment with the dev extra, the same install CI uses:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m pytest -q
```

Use test-driven development for behavior changes: write a meaningful failing test, implement the change, and run the relevant tests and the full suite. The runtime uses the Python standard library; the `dev` extra adds pytest.

On every pull request and every push to `main`, CI runs the skill sync check and the full test suite on Linux (Python 3.11, 3.12 and 3.13). The same steps run on macOS (Python 3.13) on every push to `main`, once a week and on demand, but not on pull requests. The skill evals are not part of CI; run them by hand.

## Skills, evals and vocabulary

`skills/claude/` is the single source for every skill. Edit it, then run
`python3 scripts/sync-skills.py` to regenerate the opencode (`.opencode/skills/`)
and Codex plugin (`skills/codex/plugins/herdr-wiki/skills/`) copies, and commit
all copies together — they stay committed because `npx skills add`, opencode
and Codex read them from this repo. Never edit a mirror copy by hand; the
drift tests run `scripts/sync-skills.py --check` and fail CI on any
difference (`python3 scripts/sync-skills.py --check` locally).
Review the agentware `suite.json` cases under `skills/**/evals` when changing
a skill. For manual evaluation instructions see [`evals/README.md`](evals/README.md).

Changes to the closed capture vocabulary are owner decisions. Propose a type or predicate with its purpose and examples for review; do not silently invent or normalize terms.

## Commits and pull requests

Make focused, reviewable commits with clear Conventional Commit subjects, and describe the problem, change and verification in the PR. Open a draft early when the design needs discussion. Workers should claim the files they edit, capture a handoff, and use the [worker identity guide](docs/setting-up-a-worker-identity.md); the owner reviews and approves before the worker merges. See [merge on approve](docs/merge-on-approve.md).
