---
title: Reference
---

# Reference

## Keybindings

| Keys | Action |
| --- | --- |
| `prefix+w` | **Search** — opens an 80%-width popup. Uses the selected text as the query when available, otherwise you type it. |
| `prefix+W` | **Capture** — opens an 80%-width capture popup: shows provenance, pre-fills content from the selection, asks for a title, an entity type from the vocabulary (no default), and optional links. |

`prefix` is `ctrl+b` by default (see your Herdr `[keys]` config).

> Note: the default Herdr `workspace_picker` is also bound to `prefix+w`. If
> the two conflict, rebind one in your Herdr config, e.g.
> `[keys] workspace_picker = "prefix+p"`.

## Actions (CLI)

```
herdr plugin action invoke herdr.wiki.search        # open the search popup
herdr plugin action invoke herdr.wiki.capture       # open the capture popup
herdr plugin action invoke herdr.wiki.organize      # reconcile inbox -> wiki
herdr plugin action invoke herdr.wiki.context-dump  # debug: print plugin env + provenance
```

## Drive a capture from a pane (non-interactive)

The capture popup runs non-interactively when these env vars are set — this
is how captures are scripted from a pane:

```
herdr plugin pane open --plugin herdr.wiki --entrypoint capture \
  --env WIKI_CAPTURE_TITLE="my note" \
  --env WIKI_CAPTURE_TYPE=claim \
  --env WIKI_CAPTURE_CONTENT="the content to capture" \
  --env WIKI_CAPTURE_LINKS="derived_from:imported/some-page"
```

`WIKI_CAPTURE_LINKS` is `predicate:target;predicate:target`.

## The capture → organize flow

1. **Capture** (`prefix+W`) writes one atomic JSON file to `<wiki>/inbox/`
   and one line to `<wiki>/log.md`. It never touches the wiki graph.
2. **Search** (`prefix+w`, `wiki search`) reads both the wiki graph **and**
   the pending inbox, so a capture is visible to other agents immediately —
   pending records are marked `inbox:` in results. `--no-inbox` limits the
   search to settled pages. Search is read-only: it never organizes, moves,
   or mutates inbox records.
3. **Organize** (`herdr plugin action invoke herdr.wiki.organize`) is the
   single writer to the graph: it turns each inbox record into a page under
   `<wiki>/wiki/<type>/`, updates `<wiki>/index.md`, appends to `log.md`, and
   moves the record to `inbox/processed/` (or `inbox/rejected/`).

Run organize whenever you want pending captures folded into the wiki.

## Search from an agent (agent-context lookup)

The `prefix+w` popup is a **human** UI. An agent (opencode, claude, codex, …)
running in a pane searches the wiki by running a command and reading stdout.
Everything delegates to the same `wiki` command, so behavior is identical
everywhere.

**One-time setup** — put the launcher on PATH:

```
ln -s "$(pwd)/bin/wiki" ~/.local/bin/wiki
```

Then the commands are:

```
wiki search <query> [--top-k N] [--no-inbox] [--json] [--expand N] [--status STATUS] [--plan PLAN]
wiki inbox [--json]
wiki stats
wiki capture --title T --type T --content C [--link p:t ...]
wiki organize
wiki audit [--json] [--stale-days N] [--structural] [--vocabulary]
wiki claim --repo <owner/name> --paths <globs> [--branch BRANCH] [--pr PR] [--owner OWNER] [--expires DURATION]
wiki claims [--repo REPO] [--paths GLOBS] [--json]
wiki release <claim-id>
wiki reserve --repo <owner/name> --kind KIND --value VALUE [--owner OWNER]
wiki supersede <page-path> --by <page-path-or-url> [--reason REASON]
wiki withdraw <page-path> --reason REASON
wiki graph <ref> [--depth N] [--json]
wiki backlog add --title T --content C [--for REF]
wiki backlog list [--status STATE] [--json]
wiki backlog set <ref> <state>
wiki plan start --title T --content C [--ttl 7d]
wiki plan bind P-0042 [--session SESSION]
wiki plan extend P-0042 --by 3d
wiki plan show P-0042 [--json]
wiki archive page <path>
wiki archive inbox <id>
wiki restore <path-or-id>
wiki vocab diff [--json]
wiki vocab export --ttl [--starter]
wiki migrate vocabulary [--yes] [--definitions]
wiki delete page <path>
wiki delete inbox <id>
```

`wiki inbox [--json]` lists pending captures, newest first. Search can expand results by link hops, filter lifecycle status, or restrict results to a plan. `wiki graph <ref>` traverses links from a page or `inbox:<id>`. Backlog states are `open`, `picked_up`, `done` and `dropped`. Archive, restore and delete are owner-only; agents supersede or withdraw. For all commands and options, run `wiki --help` or `wiki <command> --help`. Python 3.11 or later is required.

### Per-agent skills

Each agent gets a native skill that runs `wiki <args>`. See
[`skills/README.md`](https://github.com/Soypete/herdr-wiki-plugin/blob/main/skills/README.md) for full install steps.

| Agent | Skill | Install |
| --- | --- | --- |
| opencode | `.opencode/skills/wiki/SKILL.md` | already allowed in this repo's `opencode.json`; copy the skill + `permission.skill.wiki = allow` to other projects |
| Claude Code | `skills/claude/wiki/SKILL.md` | copy to `~/.claude/skills/wiki/` |
| Codex | `skills/codex/` (plugin + marketplace) | `codex plugin marketplace add …/skills/codex && codex plugin add herdr-wiki --marketplace herdr-wiki` |

Any agent can also run the CLI directly (`python3 -m haikei_wiki …`) without
a skill.

### Give the swarm its own git identity

Workers push and open PRs as you by default, which means you can't formally
approve their PRs. [`docs/setting-up-a-worker-identity.md`](setting-up-a-worker-identity.md)
walks through creating a bot account, a scoped token and branch protection,
and the [`worker-git-identity`](https://github.com/Soypete/herdr-wiki-plugin/blob/main/skills/README.md#worker-git-identity) template
skill teaches workers to use it.

All paths share the same code (`haikei_wiki.cli`), the same closed
vocabulary, and the same single-writer inbox — so an agent capture and a
human `prefix+W` capture land identically.

### Teach your agents via `CLAUDE.md` / `AGENTS.md` (no skill needed)

The simplest way to make an agent use the wiki is to put the commands in its
instruction file, which the agent reads at session start:

- **Claude Code** → add the block to your project's `CLAUDE.md`
- **Codex** (and most other agents) → add it to your project's `AGENTS.md`

A ready-to-paste block lives in
[`agent-instructions.md`](https://github.com/Soypete/herdr-wiki-plugin/blob/main/agent-instructions.md). Copy its `## Wiki` section
into `CLAUDE.md` and/or `AGENTS.md`, e.g.:

```markdown
## Wiki (personal knowledge base)

You have a `wiki` command for a personal LLM-Wiki knowledge base.
- Search before answering: `wiki search <query> [--top-k N] [--no-inbox] [--json]`
  (pending inbox captures are included by default, marked `inbox:`).
- Capture a durable finding:
  `wiki capture --title "..." --type claim --content "..."`
- `--type` ∈ {claim, contradiction, decision, entity, source, blocker,
  handoff, ack, release, contract_change, plan, backlog}; link `predicate` ∈ {derived_from,
  contradicts, supports, about, relates_to, answers, acknowledges, blocks,
  supersedes, part_of}.
- Captures land in an inbox; do not edit wiki pages directly. Search never
  changes the inbox — `wiki organize` does, manually or automatically when configured.
```

This needs no skill/plugin mechanism — the agent sees the commands in its
context and runs them. Prefer this if you don't want to set up the per-agent
skills above. (You can use both: the skill for on-demand loading, the
`CLAUDE.md`/`AGENTS.md` block for always-on awareness.)

## Audit: find structural issues

`wiki audit --structural` scans the wiki for orphans (pages with no inbound links), broken
wikilinks, unindexed pages, empty/trivial pages, and stale inbox records. It
is read-only — it never mutates the wiki or inbox.

```
wiki audit --structural
wiki audit --structural --json
wiki audit --structural --stale-days 14
```

## Delete: remove a page or inbox record (exact match only)

`wiki delete` removes an exact wiki page or moves an inbox record out of the active inbox. It is owner-only. Safety:
- Requires an exact path or id — no glob/regex patterns.
- All deletions are logged in `log.md`.
- Inbox records are moved to `inbox/deleted/` (not permanently removed).

```
wiki delete page wiki/claim/indexed-retrieval-wins.md
wiki delete inbox rec-1
```

## Configuration

| Setting | Where | Default |
| --- | --- | --- |
| Wiki root | `--wiki <name>` flag, then `WIKI_PATH` env var, then `[wikis] default`, then `~/code/wiki` | `~/code/wiki` |
| Named wikis | `[wikis]` table in `$HERDR_PLUGIN_CONFIG_DIR/wiki.toml` | none |
| Capture vocabulary | `$HERDR_PLUGIN_CONFIG_DIR/tbox.toml` | seeded from `haikei_wiki/starter_tbox.toml` on first run |

Find your config dir with:

```
herdr plugin config-dir herdr.wiki
```

For migration instructions, see the [README migration guide](https://github.com/Soypete/herdr-wiki-plugin#migrating-from-haikeiwiki).

### Named wikis

One machine can hold more than one wiki, for example one per client or one
for work and one for personal projects. Name them once in `wiki.toml`:

```toml
[wikis]
default = "personal"

[wikis.roots]
personal = "~/code/wiki"
work = "~/code/work-wiki"
```

Then pick one per command with the global `--wiki` flag (it works before or
after the subcommand, for every `wiki` command):

```
wiki --wiki work search "deploy"
wiki --wiki work capture --title "..." --type claim --content "..."
```

The wiki is chosen in this order, first match wins:

1. `--wiki <name>`
2. `WIKI_PATH`
3. `[wikis] default`
4. `~/code/wiki`

An unknown `--wiki` name is an error that lists the configured names; it
never falls back to another wiki. Each wiki keeps its own inbox, index,
claims and organizer lock, so organizing one does not block another. With no
`[wikis]` table everything behaves as before.

A broken `wiki.toml` never sends a command to a fallback wiki: if the file
cannot be loaded and neither `--wiki` nor `WIKI_PATH` chose the wiki, every
command that needs a wiki stops before it reads or writes anything. It
prints one line on stderr with the config path and the reason, hints that
`WIKI_PATH` works in the meantime, and exits 2. `WIKI_PATH` keeps working
with a broken `wiki.toml`, and the scheduled organizer logs the error to its
run log instead of organizing a fallback wiki. The plugin entry points in
`bin/` (the organize and search actions and the capture and search pop-ups)
report the same one-line error and exit 2; a pop-up pane keeps the message
visible until you press Enter, and the capture pop-up checks before its
first prompt so a typed note is never lost. `bin/wiki_search.py` (it only
opens the popup) and `bin/wiki_context_dump.py` never need a wiki and are
unaffected.

### Automatic organization

In `$HERDR_PLUGIN_CONFIG_DIR/wiki.toml`, set:

```toml
[organize]
auto = true
mode = "on-capture"
min_pending = 5
```

In `on-capture` mode a detached pass starts when the pending count reaches the threshold. The default is `auto = false`. In `interval` mode captures do not trigger a pass; run `wiki organize --daemon` under a supervisor, using `[organize] interval` (default `"15m"`) or `--interval SECONDS`.

### The closed capture vocabulary

Entity types and link predicates are enforced at the write boundary from
`tbox.toml`. A capture whose type or predicate is not in the file is
**rejected** with the violated constraint named — nothing is normalized or
coerced to a default. Captures use types from the loaded vocabulary; the organizer files them deterministically.

Starter entity types: `source`, `claim`, `entity`, `contradiction`,
`decision`, `blocker`, `handoff`, `ack`, `release`, `contract_change`, `plan`, `backlog`.
Starter link predicates: `derived_from`, `contradicts`, `supports`, `about`,
`relates_to`, `answers`, `acknowledges`, `blocks`, `supersedes`, `part_of`.

The file is a pure config artifact shaped like a minimal T-box. Optional
`[classes]` and `[predicate_axioms.*]` tables add class groupings and
domain, range and inverse axioms. Domain and range are advisory, and
`wiki audit --vocabulary` reports mismatches. `wiki vocab export --ttl` renders
the vocabulary as RDFS/OWL Turtle; the starter's rendering ships as
`haikei_wiki/capture_tbox.ttl`. To add a type or predicate, edit `tbox.toml`
— that is a human decision. `wiki vocab diff` shows drift from the starter,
and `wiki migrate vocabulary` appends missing starter terms (append-only,
opt-in).

> Note: `vocabulary.py` seeds `$HERDR_PLUGIN_CONFIG_DIR/tbox.toml` from
> `starter_tbox.toml` only on first run and never overwrites an existing file.
> If your live config dir already has a `tbox.toml`, edit that file (not the
> starter) to pick up new types/predicates.

### Upgrading the vocabulary

An existing install keeps its own `tbox.toml`; upgrading does not replace it. Run `wiki vocab diff`, then `wiki migrate vocabulary` to preview missing starter entries, including `backlog`, `part_of` and `supersedes`. Apply the preview with `wiki migrate vocabulary --yes`. The default migration appends missing types, predicates, classes and axioms without rewriting existing entries. To also take starter classification metadata for existing plain-string types, preview `wiki migrate vocabulary --definitions`, then apply with `wiki migrate vocabulary --definitions --yes`; this opt-in can replace their descriptions. A missing installed vocabulary is an error.

## Provenance

Captures include available herdr context, CLI environment, session, plan and worktree details. See [provenance and supersede](concepts/provenance-and-supersede.md#provenance-on-every-capture) for the lookup order and fields.

## Repo layout

```
herdr-plugin.toml        # Herdr manifest (actions, panes, keybindings)
opencode.json            # OpenCode permission (skill.wiki = allow)
agent-instructions.md    # paste-me block for CLAUDE.md / AGENTS.md
bin/                     # thin entrypoints Herdr launches
  wiki                   # agent-facing CLI launcher (symlink onto PATH)
haikei_wiki/             # the logic package (testable)
  __init__.py, __main__.py # package and module entry point
  cli.py                 # wiki command parser and dispatch
  adapter.py             # vendored LLMWikiAdapter storage layer
  aliases.py             # capture ID and legacy slug resolution
  audit.py               # read-only coordination and structural audits
  backlog.py             # backlog items and status transitions
  capture.py             # atomic inbox writer and log append
  claims.py              # path claims and reservations
  cleanup.py             # delete, archive and restore
  config.py              # wiki.toml organization and plan settings
  context.py             # provenance and worktree resolution
  daemon.py              # scheduled organizer runner
  graph.py               # linked page and inbox graph traversal
  herdr.py               # Herdr command helper
  interfaces.py          # vendored shared dataclasses
  lifecycle.py           # supersede, withdraw and status helpers
  organizer.py           # single-writer inbox reconciliation
  plan_registry.py       # plan IDs, session bindings and expiry
  plans.py               # plan lifecycle
  search_index.py        # lexical and optional semantic search index
  show.py                # full page and inbox record lookup
  textsearch.py          # tokenized text matching
  vocab_audit.py         # advisory vocabulary checks
  vocabulary.py          # vocabulary loading, validation and export
  workers_config.py      # worker dispatch capacity configuration
  starter_tbox.toml      # starter capture vocabulary
  capture_tbox.ttl       # generated Turtle export of the starter
.opencode/skills/wiki/   # OpenCode skill (SKILL.md)
skills/                  # skills for other agents
  claude/wiki/SKILL.md   # Claude Code skill
  codex/                 # Codex plugin + local marketplace
tests/                   # pytest suite
```
