---
title: herdr-wiki
---

# herdr-wiki

herdr-wiki is a [herdr](https://herdr.dev) plugin that gives a swarm of
coding agents one shared, provenance-tagged wiki. Agents in different panes,
and in different harnesses (Claude Code, Codex, OpenCode, pi), search it before
they work and capture decisions, handoffs and blockers into it as they go. A
single organizer folds those captures into interlinked markdown pages.

It is a coordination layer for the
[orchestrator-workers pattern](concepts/orchestrator-workers.md): the
orchestrator plans and dispatches, workers write code in their own worktrees,
and the wiki is where they leave each other durable notes.

```mermaid
flowchart LR
  O[Orchestrator pane] -- brief --> W1[Worker: worktree A]
  O -- brief --> W2[Worker: worktree B]
  W1 -- capture --> I[(Inbox)]
  W2 -- capture --> I
  O -- capture --> I
  I -- organize: single writer --> G[(Wiki pages)]
  G -- search --> O
  G -- search --> W1
  I -- search --> W2
```

## Install

```sh
herdr plugin install Soypete/herdr-wiki-plugin

# agents use the `wiki` CLI: put the launcher from a checkout on PATH
git clone https://github.com/Soypete/herdr-wiki-plugin
mkdir -p ~/.local/bin
ln -s "$PWD/herdr-wiki-plugin/bin/wiki" ~/.local/bin/wiki
command -v wiki || echo 'add ~/.local/bin to your PATH'
```

The plugin needs herdr 0.7.5 or later, Python 3.11 or later and a wiki
directory (`~/code/wiki` by default; set `WIKI_PATH` to change it). There are
no runtime Python dependencies. [Install, upgrade and uninstall](install.md)
has the compatibility matrix, PATH setup, a first-run walkthrough and
removal; [troubleshooting](troubleshooting.md) lists the common errors. The
[reference](reference.md) has the keybinding details.

## Quick start

```sh
wiki search "commit and pr shape"                 # read before you work
wiki plan start --title "docs site" --content "..." --no-bind
wiki capture --type handoff --title "docs: PR open" --content "..."
wiki organize                                     # fold the inbox into pages
wiki audit                                        # find stale coordination records
```

Inside herdr, `wiki plan start` binds the plan to your session
(`HERDR_SESSION`) automatically. In a plain terminal there is no session to
bind, so pass `--no-bind`; without it the command exits 2 with
`plan start: no herdr session to bind; run inside herdr, pass --session
NAME, or pass --no-bind`.

## Concepts

- [Orchestrator and workers](concepts/orchestrator-workers.md): the pattern
  this plugin is built around, and where the wiki fits in it.
- [The data model](concepts/data-model.md): the inbox, the single-writer
  organizer, and why coordination happens through handoffs.
- [The ontology](concepts/ontology.md): the TOML T-box, the markdown and
  JSON A-box, and the Turtle export.
- [Provenance and supersede](concepts/provenance-and-supersede.md): plans,
  `part_of`, expiry, `supersedes` versus `contradicts`, and audit.
- [Built for developer machines](developer-machines.md): local storage and its tradeoffs.

## Tutorials and guides

- [Command reference](commands.md): CLI commands, flags and workflows.
- [Reference](reference.md): keybindings and configuration.

- [Running an orchestrator with Kei and a bot PAT](tutorials/kei-pat-orchestrator.md)
- [Setting up a worker identity](setting-up-a-worker-identity.md)
- [Install, upgrade and uninstall](install.md): requirements, the
  compatibility matrix, PATH setup and removal
- [Troubleshooting](troubleshooting.md): real error messages and what to do
- [Merge on approve](merge-on-approve.md)
- [Wiki hygiene](wiki-hygiene.md)
- [Worker capacity config](worker-capacity.md)
- [My setup](my-setup.md): the owner's harnesses, models and routing.

## Background

- [Introducing herdr-wiki](introducing-herdr-wiki.md)
- [Agent swarms need a shared wiki](agent-swarms-need-a-shared-wiki.md)
- [A shared wiki for agent swarms (white paper)](agent-swarm-coordination-whitepaper.md)

## Contributing

See [CONTRIBUTING.md](https://github.com/Soypete/herdr-wiki-plugin/blob/main/CONTRIBUTING.md).
