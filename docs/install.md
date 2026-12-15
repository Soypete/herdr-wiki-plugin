---
title: Install, upgrade, uninstall
---

# Install, upgrade, uninstall

Getting the plugin on a machine, keeping it current, and taking it off
again.

## Requirements

| What | Version | Why |
| --- | --- | --- |
| herdr | 0.7.5 or later | plugin actions, capture popups, herdr-side skills |
| Python | 3.11 or later | the `wiki` CLI runs on the interpreter in your PATH |
| A writable wiki directory | `~/code/wiki` by default | pages, pending captures, the search index and the run log live there |

The CLI itself is standard-library Python and runs without herdr (from a
plain shell, a cron job, an agent). herdr is needed for the popups and the
herdr-side skills.

## Declared versus tested compatibility

Declared values come from `herdr-plugin.toml` and `pyproject.toml`. Tested
means the test suite runs there on every pull request (the GitHub Actions
workflows in `.github/workflows/`).

| Component | Declared | Tested |
| --- | --- | --- |
| herdr | 0.7.5 or later (`min_herdr_version`) | not exercised by CI |
| Python | 3.11 or later (`requires-python`) | 3.11, 3.12 and 3.13 on ubuntu-latest; 3.13 on macos-latest |
| Linux | declared (`platforms`) | every pull request and every push to main |
| macOS | declared (`platforms`) | main and weekly |
| Windows | not declared, not tested | — |

## Install

Two parts: the plugin (herdr actions, popups, herdr-side skills) and the
`wiki` launcher (the CLI used by agents and plain shells).

1. Install the plugin:

```sh
herdr plugin install Soypete/herdr-wiki-plugin
herdr plugin list
herdr plugin action list --plugin herdr.wiki
```

2. Put the launcher on PATH. Clone the repository and symlink `bin/wiki`
into `~/.local/bin`:

```sh
git clone https://github.com/Soypete/herdr-wiki-plugin
mkdir -p ~/.local/bin
ln -s "$PWD/herdr-wiki-plugin/bin/wiki" ~/.local/bin/wiki
```

3. Check that the shell finds it:

```sh
command -v wiki
```

If this prints nothing, `~/.local/bin` is not on your PATH. Add it to your
shell profile and open a new shell:

- zsh: `echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc`
- bash: `echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc`
  (on macOS, `~/.bash_profile` if you use login shells)
- fish: `fish_add_path ~/.local/bin`

4. Verify:

```sh
wiki stats
```

## Where your data lives

| Location | Default | Contents |
| --- | --- | --- |
| Wiki root | `~/code/wiki` | `inbox/`, `wiki/`, `.index/`, `organize.log` |
| Config dir | `~/.config/herdr/plugins/herdr.wiki` | `tbox.toml`, `wiki.toml`, `worker-capacity.toml` |
| State dir | `~/.local/state/herdr/plugins/herdr.wiki` | organizer lock, `organize-daemon.log`, `last_search.json` |

`herdr plugin config-dir herdr.wiki` prints the config dir. `WIKI_PATH`,
`HERDR_PLUGIN_CONFIG_DIR` and `HERDR_PLUGIN_STATE_DIR` override the
defaults — see [environment variables](reference.md#environment-variables).

## First run

Commands run from a plain terminal; inside herdr the same commands work and
capture can also use the popup. Expected output below is from a real
fresh-install run.

```sh
$ wiki stats
total_items: 0
size: 0.0 MB

$ wiki capture --title "Retry with backoff" --type decision \
    --content "Retries use exponential backoff with jitter; max 5 attempts."
~/code/wiki/inbox/20261215T120020335592-75f2176d.json

$ wiki inbox
1 pending captures
inbox:20261215T120020335592-75f2176d [decision] Retry with backoff
    [inbox] Retry with backoff Retries use exponential backoff with jitter; max 5 attempts.

$ wiki search "Retry with backoff"
1 results for 'Retry with backoff'
[0.02] [pending] inbox:20261215T120020335592-75f2176d
    [inbox] Retry with backoff Retries use exponential backoff with jitter; max 5 attempts.

$ wiki organize
organized: 1  rejected: 0
  ~/code/wiki/inbox/20261215T120020335592-75f2176d.json -> wiki/decision/20261215T120020335592-75f2176d.md

$ wiki show wiki/decision/retry-with-backoff.md
path: wiki/decision/20261215T120020335592-75f2176d.md
title: Retry with backoff
category: decision
created: 2026-12-15T12:00:22.792051

---
title: Retry with backoff
category: decision
created: 2026-12-15T12:00:22.792051
capture_id: 20261215T120020335592-75f2176d
captured_at: 2026-12-15T12:00:20
agent: docs-gaps
session: upgrades
workspace: wF
worktree: /Users/soypete/.herdr/worktrees/herdr-wiki-plugin/docs-gap-fixes
branch: docs/reader-guides
pane: wF:p1
---
Retries use exponential backoff with jitter; max 5 attempts.

$ wiki stats
total_items: 1
size: 0.0 MB
```

What happened: capture printed the pending record's path in `inbox/`
(capture-ID filenames; pass it to `wiki show`), search found the pending
record, and organize folded it into
`wiki/decision/20261215T120020335592-75f2176d.md`. Pages are filed as
`wiki/<type>/<capture-id>.md`; the slug form
(`wiki/decision/retry-with-backoff.md`) also works with `wiki show`. The
frontmatter carries provenance from the capturing process (agent, session,
worktree, branch, pane); a run from a plain terminal has fewer fields. The
run log is `~/code/wiki/organize.log`.

## Upgrade

- GitHub install: `herdr plugin update herdr.wiki -y` (or
  `herdr plugin update` for every GitHub-installed plugin). Linked
  checkouts update with `git pull` in the checkout.
- The `wiki` launcher is a symlink into your clone of the repository, so
  run `git pull` there too; the symlink needs no change.
- After an upgrade that adds starter vocabulary terms, `wiki vocab diff`
  shows the difference and `wiki migrate vocabulary --yes` opts in — see
  [upgrading the vocabulary](reference.md#upgrading-the-vocabulary).
- Verify with `wiki stats`.

## Uninstall

1. Stop the optional scheduled organizer, if you installed it:

```sh
launchctl unload -w ~/Library/LaunchAgents/com.haikei.wiki-organize.plist
rm ~/Library/LaunchAgents/com.haikei.wiki-organize.plist
rm /tmp/haikei-wiki-organize.out.log /tmp/haikei-wiki-organize.err.log
```

2. Remove the plugin:

```sh
herdr plugin uninstall herdr.wiki    # GitHub install
herdr plugin unlink herdr.wiki       # linked checkout
```

3. Remove the launcher symlink:

```sh
rm ~/.local/bin/wiki
```

4. What stays. The wiki directory (`~/code/wiki`) keeps every page, every
pending capture and the search index — it is plain data and the CLI has no
command that deletes it; move or archive it like any other directory. The
config and state directories in the table above are plain directories too;
whether the uninstall step removes them depends on your herdr version, so
check the paths and delete leftovers by hand.
