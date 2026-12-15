# Agent skills

This repo ships skills for two agents that work together:

- [**wiki**](#wiki) — search and capture in the herdr wiki knowledge base.
- [**herdr-orchestrator**](#herdr-orchestrator) — orchestrate parallel coding
  work across herdr worker agents (policy layer over the base herdr skill).
- [**herdr-reviewer**](#herdr-reviewer) — review a worker's PR as a pi agent:
  read the handoff, review the diff, capture an `ack` or `blocker`. Never
  merges, never pushes.

A fourth skill, [**worker-git-identity**](#worker-git-identity), is a template
for having workers commit, push and open PRs as a bot account instead of you.

All skills are available for three harnesses: Claude Code, Codex (plugin), and
opencode. **`skills/claude/` is the single source**; the opencode and Codex
copies are generated from it with `python3 scripts/sync-skills.py` and stay
byte-identical (verified by `tests/test_skill_drift.py`, which runs the
script's `--check`). Edit `skills/claude/`, run the script, commit all copies.

herdr-orchestrator is a **policy layer** over the base herdr skill. It requires
`herdr` (installed and running) plus the `wiki` CLI (`haikei_wiki`) from this
plugin; without both it stops with a clear error.

---

## Install (any harness via the skills CLI)

The repo is a [skills.sh](https://skills.sh)-compatible package. Install one
skill by name:

```bash
npx skills add Soypete/herdr-wiki-plugin --skill wiki
```

Check for duplicates before installing: `npx skills list` shows what is already
installed, and the CLI warns when a skill with the same name exists elsewhere.
The `wiki` skill works on its own; the `herdr-orchestrator` and `herdr-reviewer`
skills assume herdr and the wiki CLI are installed (see prerequisites below).

---

## wiki

The wiki skill is available to agents in three ecosystems. All of them delegate
to the same `wiki` command (the `haikei_wiki` CLI), so behavior is identical
everywhere.

### One-time setup: put `wiki` on PATH

Every skill calls the `wiki` launcher. Symlink it onto PATH once and check
that the shell finds it:

```
mkdir -p ~/.local/bin
ln -s "$(pwd)/bin/wiki" ~/.local/bin/wiki
command -v wiki || echo 'add ~/.local/bin to your PATH'
```

(`~/.local/bin` is on PATH by default on most Linux distributions, but not
in a default macOS shell; if `command -v wiki` prints nothing, add
`export PATH="$HOME/.local/bin:$PATH"` to your shell profile — `~/.zshrc`
for zsh, `~/.bashrc` or `~/.bash_profile` for bash, or run
`fish_add_path ~/.local/bin` in fish — then open a new shell.) Verify:

```
wiki stats
```

The launcher resolves the repo from its own location, so it works from any
directory and via the symlink.

### opencode

The skill is a standard OpenCode skill at `.opencode/skills/wiki/SKILL.md`
(discovered when OpenCode runs in this repo). The repo's `opencode.json`
already allows it:

```json
{ "permission": { "skill": { "wiki": "allow" } } }
```

To use it in another project, copy the skill and the permission. Copy the
whole skill directory — `SKILL.md` refers to files under `references/`:

```
mkdir -p .opencode/skills
cp -R /path/to/herdr-wiki-plugin/.opencode/skills/wiki .opencode/skills/wiki
```

and add `permission.skill.wiki = allow` to that project's `opencode.json`.
Then in an opencode session the agent can run `wiki search <query>`,
`wiki stats`, …

### Claude Code

Copy the whole skill directory (`SKILL.md` plus its `references/`) to your
user or project skills dir:

```
mkdir -p ~/.claude/skills
cp -R skills/claude/wiki ~/.claude/skills/wiki
```

Claude picks it up automatically; it runs `wiki <args>` from its shell.

### Codex

The skill ships as a Codex plugin + local marketplace (`skills/codex/`).
Install it:

```
codex plugin marketplace add /path/to/herdr-wiki-plugin/skills/codex
codex plugin add herdr-wiki --marketplace herdr-wiki
```

Verify:

```
codex plugin list | grep herdr-wiki
```

It registers the `wiki` skill, which runs `wiki <args>`.

### Alternative: `CLAUDE.md` / `AGENTS.md` (no skill needed)

If you don't want to set up a skill/plugin, put the commands in the agent's
instruction file instead — it's read at session start, so the agent always
knows the wiki exists:

- **Claude Code** → paste into your project's `CLAUDE.md`
- **Codex** (and most other agents) → paste into your project's `AGENTS.md`

The ready-to-paste block is in [`../agent-instructions.md`](../agent-instructions.md).

### The commands (all agents)

```
wiki search <query> [--top-k N] [--no-inbox] [--json] [--mode hybrid|lexical|semantic] [--explain] [--type T] [--since 24h] [--repo owner/name]
wiki show <page> [--json]
wiki claim --repo owner/name --paths '<glob[,glob]>' [--branch b] [--pr n] [--owner o] [--expires 24h]
wiki release <claim-id>
wiki claims [--repo r] [--paths glob] [--json]
wiki reserve --repo owner/name --kind migration --value 074
wiki audit [--collisions [--repo owner/name]]
wiki stats
wiki capture --title T --type T --content C [--link predicate:target ...]
wiki organize [--daemon]  # scheduled runner; see scripts/com.haikei.wiki-organize.plist (15-min launchd job, single-writer lock, run log in the state dir, no LLM calls)
wiki migrate vocabulary [--yes]  # opt-in: adds supersedes/part_of (and later plan/backlog) to an installed tbox.toml
wiki vocab diff                  # how the installed tbox differs from the starter (never overwrites)
wiki vocab export --ttl          # emit the RDFS/OWL Turtle T-box
wiki plan start --title T --content C [--ttl 7d] [--replace]  # allocate P-NNNN, bind the session; captures link part_of:<P-NNNN>
wiki plan status|show|extend|bind|unbind|complete|interrupt|archive  # plan lifecycle; `status`/takeover lists open tasks of active or interrupted plans
wiki graph <page> [--depth N]    # what a decision or plan connects to (supersedes, part_of, blocks, answers)
wiki audit [--json] [--stale-days N]
wiki delete page|inbox <exact>   # owner-only: really removes
wiki archive page|inbox <exact>  # owner-only: moves to wiki/.archive/ (reversible)
```

Full command guide with examples: [`claude/wiki/references/commands.md`](claude/wiki/references/commands.md).

Search includes pending inbox records by default (marked `inbox:` in results)
so agents can see each other's unorganized captures; `--no-inbox` limits the
search to settled wiki pages. Search never modifies the inbox.

`wiki show <page>` prints a full page or inbox record (agents should use it
instead of reading wiki files directly); `--json` returns
`{path, title, category, created, content, links}`.

Cross-orchestrator collisions have a structured form (issue #10): `wiki
claim` registers path-level claims ("PR X owns dir A until merged"),
`wiki reserve` pins shared sequence values (migration numbers, eval-case
ids), `wiki claims` lists active claims and flags overlaps, and `wiki
audit --collisions` diffs open PRs (via `gh`) against the claims —
unclaimed PRs and claims whose PR also touches unclaimed files are
reported. Claims expire (default 24h); `wiki release <id>` frees paths
at merge time. A `wiki sync` shared backend for cross-machine
orchestrators is a follow-up.

Dispatch capacity is **declared, not probed** (issue #23):
`$HERDR_PLUGIN_CONFIG_DIR/worker-capacity.toml` caps simultaneous workers
(`[parallel_capacity]`, per-repo overrides), lists installed harnesses
(codex/claude/opencode/pi) with their headless commands, and assigns models
per harness (per-task > default > fallback). Whether the assigned model is
enforced depends on the launch command: a command with a `{model}`
placeholder sets the model at launch — headless (`opencode run --model
"{model}"`, `codex exec --model "{model}"`) or interactive
(`opencode mini --model "{model}"`). A command without `{model}` — for
example an interactive TUI whose model switch is a UI action — leaves the
model advisory: state it in the worker brief.
Schema, precedence, and setup: see docs/worker-capacity.md.

Search is **hybrid** by default: a local FTS5 (BM25) index is kept
incrementally by `capture`/`organize`/`delete` and combined (reciprocal rank
fusion) with semantic embeddings when a provider is configured
(`WIKI_EMBED_MODEL`, optionally `WIKI_EMBED_URL` for an OpenAI-compatible
/Ollama-style endpoint on the tailnet). Without one it degrades to
lexical-only, offline. `--mode` pins `lexical`/`semantic`; `--explain`
(text/json) adds per-result score breakdowns; `--type`, `--since`, and
`--repo` narrow results for orchestrator queries.

`wiki audit` is read-only: scans for orphans, broken links, unindexed pages,
empty pages, and stale inbox records. `wiki delete page|inbox <exact>`
requires an exact path or id — no glob/regex patterns — really removes the
record, and logs all deletions in log.md. `wiki archive` moves it to
`wiki/.archive/` (inbox records to `inbox/archived/`) instead, reversible by
moving it back. **Both are owner-only**: agents supersede or withdraw; they
never delete or archive.

---

## herdr-orchestrator

The herdr-orchestrator skill orchestrates parallel coding work across herdr
worker agents (Codex, Claude Code, opencode). It is a **policy layer** over
the base herdr skill: it handles decomposition, scaffolding, watching, nudging,
failure handling, and wiki-based coordination.

**Prerequisites:**

1. `herdr` installed and running (`herdr agent` works).
2. The `wiki` CLI from this plugin on PATH (see [wiki setup](#one-time-setup-put-wiki-on-path)).
3. `gh stack` if the repo uses stacks (optional fallback to `gh pr create`).

### opencode

The skill is at `.opencode/skills/herdr-orchestrator/SKILL.md` (auto-discovered
when opencode runs in this repo). The repo's `opencode.json` allows it:

```json
{ "permission": { "skill": { "herdr-orchestrator": "allow" } } }
```

To use it in another project, copy the whole skill directory and add the
permission:

```
mkdir -p .opencode/skills/herdr-orchestrator
cp -R /path/to/herdr-wiki-plugin/.opencode/skills/herdr-orchestrator/ .opencode/skills/herdr-orchestrator/
```

Then add `"herdr-orchestrator": "allow"` to that project's `opencode.json`
under `permission.skill`.

### Claude Code

Copy the skill directory to your user or project skills dir:

```
mkdir -p ~/.claude/skills/herdr-orchestrator
cp -R skills/claude/herdr-orchestrator/ ~/.claude/skills/herdr-orchestrator/
```

Claude picks it up automatically. The orchestrator runs `herdr`, `wiki`, and
`gh` from its shell.

### Codex

The skill ships inside the same `herdr-wiki` plugin that provides the wiki
skill. If you have already installed the plugin (see [Codex](#codex) under
wiki), the herdr-orchestrator skill is available automatically — no additional
installation needed. The plugin's `skills/` directory contains `wiki/`,
`herdr-orchestrator/` and `herdr-reviewer/`.

---

## herdr-reviewer

The herdr-reviewer skill turns a pi agent into a PR reviewer: it reads the
worker's handoff from the wiki (`wiki show <handoff>`), verifies the real PR
state with `gh pr view`, reviews the diff against the handoff and the wiki
decisions, runs the test command, and captures its verdict — an `ack` to
approve or a `blocker` if the worker must fix something first — linked
`answers:<handoff>`. It never merges, pushes, or commits.

Install like herdr-orchestrator (Claude Code: copy the directory; opencode:
copy into `.opencode/skills/`; Codex: it ships in the `herdr-wiki` plugin).
The orchestrator starts reviewers with `herdr pane split --current ...` inside
the worker's workspace, so the reviewer reads the same checkout.

---

## worker-git-identity

A **template** skill that teaches workers to commit, push and open pull
requests as a dedicated bot GitHub account, so you can formally approve their
PRs and protect `main` with code-owner review. It ships a `gh` wrapper
(`scripts/worker-gh`) that hands the bot's token to `gh` as `GH_TOKEN` from a
0600 file, and a debugging table for the usual traps (the shared macOS keyring
slot, Apple git's `osxkeychain` helper, global `insteadOf` rewrites to SSH,
`git config --local` in linked worktrees).

Set up the bot account, team, token and branch protection first:
[**Setting up a worker identity**](../docs/setting-up-a-worker-identity.md).
Then fill in the placeholders (`<BOT_USER>`, `<BOT_ID>`, `<ORG>`,
`<TOKEN_FILE>`, `<WRAPPER_NAME>`) in your installed copy.

| Harness | Source in this repo | Install |
| --- | --- | --- |
| Claude Code | `skills/claude/worker-git-identity/` | copy to `~/.claude/skills/worker-git-identity/` (without `evals/`) |
| opencode | `.opencode/skills/worker-git-identity/` | already allowed in this repo's `opencode.json`; elsewhere copy it and add `"worker-git-identity": "allow"` |
| Codex | `skills/codex/plugins/herdr-wiki/skills/worker-git-identity/` | ships in the `herdr-wiki` plugin (see [Codex](#codex)) |
