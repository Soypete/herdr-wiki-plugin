---
title: Reference
---

# Reference

For all CLI commands and options, see the [command reference](commands.md).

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
mkdir -p ~/.local/bin
ln -s "$(pwd)/bin/wiki" ~/.local/bin/wiki
command -v wiki || echo 'add ~/.local/bin to your PATH'
```

For syntax and examples, see the [command reference](commands.md). Python 3.11 or later is required.

### Per-agent skills

Each agent gets a native skill that runs `wiki <args>`. See
[`skills/README.md`](https://github.com/Soypete/herdr-wiki-plugin/blob/main/skills/README.md) for full install steps.

| Agent | Skill | Install |
| --- | --- | --- |
| opencode | `.opencode/skills/wiki/SKILL.md` | already allowed in this repo's `opencode.json`; copy the skill + `permission.skill.wiki = allow` to other projects |
| Claude Code | `skills/claude/wiki/` (SKILL.md plus `references/`) | copy the directory to `~/.claude/skills/wiki/` |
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

### Environment variables

| Variable | What it does | Format | Default | Where data goes |
| --- | --- | --- | --- | --- |
| `WIKI_PATH` | Wiki root for every command; overrides `[wikis] default` | filesystem path | unset: `[wikis] default`, else `~/code/wiki` | the wiki itself (`inbox/`, `wiki/`, `.index/`) |
| `HERDR_PLUGIN_CONFIG_DIR` | Plugin configuration directory | filesystem path | `~/.config/herdr/plugins/herdr.wiki` | holds `tbox.toml`, `wiki.toml`, `worker-capacity.toml` |
| `HERDR_PLUGIN_STATE_DIR` | Plugin state directory | filesystem path | `~/.local/state/herdr/plugins/herdr.wiki` | holds the organizer lock, `organize-daemon.log`, `last_search.json` |
| `HERDR_SESSION` | Set by herdr in every pane. `wiki plan start` binds the new plan to it; `wiki capture` resolves the session's active bound plan and records it in provenance plus a `part_of` link. `--session` (plan) and `--plan` (capture) override it | session name | set by herdr; unset outside herdr — `plan start` then needs `--session NAME` or `--no-bind` | read by the CLI; stored in the wiki as the plan binding and `part_of` links |
| `WIKI_EMBED_MODEL` | Turns on semantic search: search text is then sent to the embedding server | model name, e.g. `nomic-embed-text` | unset: semantic off, search is lexical only | embeddings cached in `<wiki>/.index/search.db` |
| `WIKI_EMBED_URL` | Embedding server base URL | URL | `http://127.0.0.1:11434` | requests go to `<WIKI_EMBED_URL>/api/embeddings` |
| `WIKI_SEARCH_QUERY` | Makes the search popup non-interactive: runs one query, prints the results, records them, exits | query text | unset: interactive popup | results recorded in `$HERDR_PLUGIN_STATE_DIR/last_search.json` (query, provenance, results) |
| `WIKI_AUDIT_REPOS` | `wiki audit --collisions` repo discovery: explicit name → checkout map, checked first | JSON object, e.g. `{"my-repo": "/path/to/checkout"}` | unset: discovered from directories | read-only; nothing written |
| `WIKI_AUDIT_REPO_DIRS` | `wiki audit --collisions` repo discovery: extra directories to search for checkouts, ahead of the built-in roots | colon-separated paths | unset: built-in roots only | read-only; nothing written |

The capture popup's scripted variables (`WIKI_CAPTURE_TITLE`,
`WIKI_CAPTURE_TYPE`, `WIKI_CAPTURE_CONTENT`, `WIKI_CAPTURE_LINKS`) are
described in [drive a capture from a pane](#drive-a-capture-from-a-pane-non-interactive).

#### Semantic search over HTTP

`WIKI_EMBED_MODEL` is the switch that sends text over the network. Every
indexed record and every query is POSTed to
`<WIKI_EMBED_URL>/api/embeddings` as JSON:

```json
{"model": "<WIKI_EMBED_MODEL>", "prompt": "text to embed"}
```

The response must carry the vector as `embedding` (or `data[0].embedding`).
The default URL, `http://127.0.0.1:11434`, is an Ollama-style server on the
same machine; llama.cpp and vLLM expose the same route. Indexing sends the
record title plus the first 512 characters of content; queries send the
query text, also capped at 512 characters. With no `WIKI_EMBED_MODEL` set,
nothing is sent anywhere and search is purely lexical.

If the server is configured but unreachable (or returns a malformed reply),
`wiki search` keeps working: hybrid mode falls back to the lexical index,
prints one warning line to stderr
(`wiki search: embedding server unreachable at <url>; showing lexical
results`) and exits with the usual search code; `--json` stays valid JSON on
stdout with the warning on stderr only. Explicit `--mode semantic` fails
instead, with one line on stderr and exit code `2` (the CLI's
configuration-error code). Capture and organize keep indexing records
lexically while the server is down; a record's embedding is written the next
time that record is indexed after the server is back.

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

In `on-capture` mode a detached pass starts when the pending count reaches the threshold. The default is `auto = false`. In `interval` mode captures do not trigger a pass; `wiki organize --daemon` is then meant to run as one persistent loop on the `[organize] interval` cadence (default `"15m"`) under a supervisor that keeps the process alive (launchd `KeepAlive` with `RunAtLoad`, or any process supervisor). Do not start it on a timer: a `StartInterval` job would launch a new loop on every tick and the loops would stack. (The shipped launchd job uses `StartInterval` and relies on the default `on-capture` mode, where `--daemon` is a one-shot pass.) Known limitation: in the current release the persistent loop fails at startup with a `TypeError` (`loop() got an unexpected keyword argument 'interval_seconds'`), so `mode = "interval"` and `--daemon --interval SECONDS` are not usable yet; keep `mode = "on-capture"`.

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
domain, range and inverse axioms. Domain is advisory (`wiki audit
--vocabulary` reports mismatches); range is enforced at the write boundary:
a ranged predicate's target must resolve to a record or page of a type
inside the range — a pending inbox record of the right type counts — and
`part_of` must resolve at all (a plan id, a plan page, or the capture id of
a plan). Out-of-wiki targets of other ranged predicates stay allowed and are
reported by `wiki audit --vocabulary`. `wiki vocab export --ttl` renders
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
