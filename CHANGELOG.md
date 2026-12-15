# Changelog

## Unreleased

### Fixed

- **`wiki backlog add` records provenance and the session plan like `wiki
  capture` does.** A backlog item used to land with an empty provenance —
  no agent, workspace, pane or session, and no `part_of` link — so the
  plan that spawned the item was invisible in `wiki plan show` and in the
  audit. `add` now resolves the herdr context and the plan exactly like
  capture (session binding, `WIKI_PLAN`, `--plan P-NNNN`, `--no-plan` to
  suppress, and a `--plan` naming no plan is a `REJECTED:` usage error,
  exit 2, nothing written). Documented in `docs/commands.md`.

- **`part_of` (and every other ranged link predicate) is now range-checked
  at capture time.** `wiki capture` accepted `part_of` targets that were
  not plans — claim capture ids and handoff page paths were seen on the
  live wiki — because link ranges were only checked by the advisory
  `wiki audit --vocabulary`, whose resolver sees just `inbox:` refs and
  exact titles. A new write-boundary check (`haikei_wiki/link_targets.py`)
  resolves each ranged predicate's target cheaply (plan registry, pending
  or processed inbox records, filed pages, slug aliases) and rejects the
  capture with the usual `REJECTED:` line when a resolved target is out of
  range. `part_of` must resolve at all: its target namespace is closed (a
  plan id `P-NNNN`, a plan page path, or the capture id of a plan —
  pending or organized). Out-of-wiki targets of other ranged predicates
  (e.g. `acknowledges` on an issue key) stay allowed and keep being
  reported by the advisory audit.

- **`wiki plan show` lists organized members by their filed page path**
  (`wiki/handoff/<capture-id>.md`) instead of `inbox:processed:<id>`;
  pending members keep their `inbox:<id>` ref, and records organized
  before pages were filed by capture id still show the
  `inbox:processed:<id>` ref.

- **`wiki plan unbind` without a session is a usage error.** It used to
  print `session '' unbound` and exit 0. Without `HERDR_SESSION` it now
  prints `plan unbind: no herdr session: run inside herdr or pass
  --session` (exit 2, nothing on stdout); with a session (or `--session`)
  behaviour is unchanged.

- **`wiki search` no longer crashes when the embedding server is down.**
  With `WIKI_EMBED_MODEL` set and the server at `WIKI_EMBED_URL` unreachable
  (or returning malformed replies), search exited 1 with a raw
  `urllib.error.URLError` traceback — the opposite of what `--help` promised
  ("degrades to lexical offline"). Hybrid mode (the default) now falls back
  to the lexical index, prints one warning line to stderr
  (`wiki search: embedding server unreachable at <url>; showing lexical
  results`) and exits with the usual search code; `--json` stays valid JSON
  on stdout with the warning on stderr only. Explicit `--mode semantic`
  fails cleanly with one stderr line and exit 2 instead of a traceback.
  Capture and organize keep working too: a provider failure during indexing
  no longer aborts the index write, so records captured while the server is
  down stay searchable lexically (previously the index row was silently
  lost) and `organize` no longer dies with a traceback. Documented in
  `docs/reference.md`, `docs/troubleshooting.md` and `docs/commands.md`.

- **`wiki plan <verb>` without a plan argument is a usage error, not a
  crash.** `active`, `complete`, `interrupt` and `archive` raised an
  unhandled TypeError (exit 1 with a traceback), `extend` and `bind`
  printed `no such plan: ` with an empty name, and `show` printed
  `no such plan: None`. Each now prints one argparse-style line
  (`wiki plan: error: plan <verb> needs a plan page or id`) to stderr and
  exits 2, writing nothing to stdout. `start`, `status` and `unbind`
  still work without a page.

- **First-run tbox.toml seeding no longer races concurrent captures.**
  `seed_config_dir()` copied the starter with `shutil.copyfile`, which
  creates tbox.toml empty before filling it, so on a fresh setup a second
  capture could read it empty or half-written and fail (`must define
  non-empty [entity_types] and [link_predicates] tables` or
  TOMLDecodeError). The starter is now written to a uniquely named
  temporary file in the config dir and published with `os.link` + unlink:
  atomic, and it never overwrites a tbox.toml the user or another process
  just created (`FileExistsError` means theirs wins). Filesystems without
  hard links fall back to a re-checked `os.replace`; the temporary file is
  always removed, also on errors, and the seeded file keeps a normal
  copy's mode.

### Changed

- **Organize v2 (PR 8).** Filing is now id-first: `wiki organize` writes
  each capture as `wiki/<type>/<capture-id>.md` (capture ids are
  timestamped and unique, so two captures with the same title can no
  longer clobber each other and renaming a page's title never orphans its
  identity). The old title slug lives on as an alias: `.aliases.json`
  maps `wiki/<type>/<slug>.md` to the real page (first capture wins; a
  slug that is already a real page gets no alias — the title-collision
  case), `wiki show`/graph refs/`resolve_ref` fall back to it after
  real-page resolution, and inbox wikilinks are rewritten. Filing stamps
  provenance frontmatter (`capture_id`, `captured_at`, `agent`/`session`)
  on every filed page. Inbox `[[inbox:<id>|label]]` links on this pass's
  pages are rewritten to the filed page paths (in either link/target
  order; a dead target stays as-is instead of crashing the pass), and a
  record's `supersedes` targets are resolved exactly — by id or page
  path — stamping the target `superseded` with `superseded_by` pointing
  at the newer page; an unresolvable supersedes is logged, never fatal.
  Malformed records are quarantined instead of stopping the pass:
  unreadable JSON or links that are not `{predicate, target}` objects
  move to `inbox/rejected/`, capture-side validation now rejects non-dict
  links with a `re-capture with structured links` message, `wiki show`
  renders the string links such records carry, and `wiki audit` flags
  them as `malformed_inbox_record`. Audit findings on id-named pages
  carry the page title in their evidence (`handoffs_without_plan`,
  `open_contradiction`).

- **Archive instead of only delete (PR 8).** `wiki archive page <spec>`
  moves a wiki page to `wiki/.archive/<category>/` (dropping its index.md
  lines and entry, logged) and `wiki archive inbox <id>` moves a pending
  record to `inbox/archived/` (exact match enforced) — logged and
  reversible, unlike `wiki delete` which really removes. `wiki restore
  <spec>` brings an archived inbox record back (re-indexing it) or an
  archived page back into the wiki (re-indexing via its file); a bare
  stem matches uniquely across the archive, and a name collision keeps
  both files with a `1-` numeric prefix. Archived pages are invisible to
  show/graph/search; cleanup and archive errors exit 1.

- **Every entity type classified (PR 7 review).** All twelve starter types
  now carry `definition` / `use_when` / `not_when` / `examples` (owner
  definitions: handoff = the minutes of a piece of work, decision = what
  we chose and why, backlog = what someone should do later, plan = how a
  session will do the work). `not_when` sentences name the type to use
  instead (a drift test enforces it). `wiki migrate vocabulary` adds
  missing types in the starter's rich form; `wiki vocab diff` reports
  `missing_metadata` and `description_differs` instead of claiming a
  match, and `wiki migrate vocabulary --definitions` is the explicit
  opt-in to take the starter's classification for string-form types (it
  prints what it will change first; never touches rich or custom types).
  Only a **decision** resolves a contradiction (organize and audit both
  check the type now) and the link graph is built at most once per
  organize pass. The handoff→blocker misclassification hint is dropped —
  under the owner's definition a handoff saying what blocked the work is
  the minutes, not a blocker.

### Added

- **Backlog entity + classification metadata (PR 7).** The starter T-box
  gains a `backlog` entity type (open → picked_up → done | dropped, with
  an optional `for:` field naming what the item is for) and every entity
  type can now carry rich classification metadata: `definition`,
  `use_when`, `not_when` (which type to use instead) and `examples` —
  exported as `skos:definition`, `skos:scopeNote` and `skos:example` in
  the Turtle T-box. `wiki backlog add --title … --content … [--for …]`
  parks an item, `wiki backlog list [--status open] [--json]` shows
  pending inbox records and filed pages together, and
  `wiki backlog set <ref> <state>` moves state (before organize it flips
  the record's `backlog_status`; after organize it writes the page's
  lifecycle status). Organize stamps backlog/contradiction pages with
  their domain status (open unless the record says otherwise) and carries
  `for:` into the frontmatter; a decision linked `answers:<contradiction>`
  resolves it. `wiki audit` learns three advisory findings:
  `stale_open_backlog`, `open_contradiction` and
  `possible_misclassification` (cheap keyword hints, never blocking).
  `wiki vocab export --skill-md` generates the classification guide the
  wiki skill commits (`classification.md`), with a drift test that fails
  if the skill copy and the starter T-box disagree. Captures with a
  `part_of` link stay accepted when the loaded vocabulary predates that
  predicate (owner decision) — capture prints a one-line stderr note
  suggesting `wiki migrate vocabulary`.

- **Optional auto-organize (PR 3).** `$HERDR_PLUGIN_CONFIG_DIR/wiki.toml`
  (loader follows worker-capacity.toml; absent file = today's behavior)
  configures `[organize] auto` (default false), `mode`
  (`on-capture` | `interval`), `min_pending` (default 5) and `interval`
  (default `15m`), plus `[plans] default_ttl` (default `7d`), which
  `wiki plan start` uses when `--ttl` is omitted. In `on-capture` mode a
  capture that brings pending records to `min_pending` spawns one
  detached `wiki organize --daemon` pass; the single-writer lock turns a
  collision into a logged skip, never a failure. The detached child works
  from any cwd (repo root on PYTHONPATH - `bin/wiki` only fixes sys.path
  in its own process), receives the resolved absolute `WIKI_PATH`, and
  appends its output to the daemon log in the plugin state dir instead of
  DEVNULL. Both `bin/wiki capture` and the `bin/wiki_capture.py` capture
  popup trigger auto-organize. A broken wiki.toml prints one stderr line
  on the capture and the capture still succeeds. `interval` mode leaves
  captures alone - `wiki organize --daemon` without `--interval` loops at
  the configured `interval` (schedule it with launchd KeepAlive/RunAtLoad
  rather than StartInterval); in `on-capture` mode the same command stays
  one-shot for launchd StartInterval. Tests never touch the real plugin
  state dir: an autouse fixture points `HERDR_PLUGIN_STATE_DIR` at
  tmp_path, so parallel pytest runs no longer contend on the
  machine-wide organize lock (a flaky daemon test failed ~1 run in 2
  with 3 parallel runs).

- **Graph search (PR 2).** `haikei_wiki/graph.py` builds a typed link graph
  over the wiki (pages + inbox/processed records), with wikilink and
  predicate edges, cycle-safe BFS and inbox/P-NNNN/stem ref resolution.
  `wiki graph <ref> [--depth N] [--json]` walks it from any node;
  `explain_path` now counts real inbound hops (how coordination reached a
  page: request -> decision -> page) instead of always reporting zero — a
  zero-hop result means the page is an orphan worth linking from the
  coordination graph. `wiki search --expand N` adds the nodes within N
  link-hops of each hit (`via <predicate>`), `--type`/`--status` filter by
  entity type and lifecycle status (unstamped inbox records report
  `pending`; unstamped plan pages count as `active`, the same rule
  `wiki plan status` applies), and `--plan P-0001` keeps only records
  filed under that plan (works on pending inbox records too, without
  organize). Filters run before the top_k cut: a filtered query scores
  the whole index, so a rare type is never truncated away. `wiki audit`
  gained two checks: `expired_plans` (past-TTL plans with open tasks) and
  `handoffs_without_plan` (advisory; handoffs with no `part_of` link).

- **Plan provenance (PR 1).** `wiki plan start --title T --content C
  [--ttl 7d] [--replace]` hands out a serial plan id (`P-0001`), binds the
  current herdr session to it and captures the plan with `plan_id`,
  `session`, `expires_at` and `status: active` metadata. Captures resolve
  their plan on every write — `--plan <id>` / `--no-plan` first, then the
  `WIKI_PLAN` env var, then the `$HERDR_SESSION` binding while that plan is
  active — and record it in provenance plus a `part_of` link. `wiki plan
  bind|unbind|extend|show|status|complete|interrupt|archive|active` accept
  the serial id; `plan show <id> --json` lists the captures linked
  `part_of` the plan from the inbox and processed records. `plan start`
  refuses a second active plan in a session unless `--replace`, which
  archives the old plan with a `supersedes` edge. Plans expire on their
  TTL: organize and the daemon sweep overdue active plans to `expired`
  (lazily applied on read, persisted by the sweep) and sync the filed
  page's frontmatter. `wiki plan status` takeover merges registry plans
  (active/interrupted/expired, with open tasks from the page or the plan's
  capture) with legacy page-only plans; completing or archiving a plan
  releases its session binding so the name can be reused.
- **T-box axioms.** `tbox.toml` can now declare `[classes]` (the starter
  groups types into `knowledge` and `coordination`) and
  `[predicate_axioms.<name>]` with `domain`, `range`, `inverse` and
  `symmetric`. Domain and range are advisory: the write boundary still only
  checks that a type or predicate exists, and the new
  `wiki audit --vocabulary` reports mismatches. Existing `tbox.toml` files
  load unchanged.
- **New predicates `supersedes` and `part_of`.** Use `supersedes`, not
  `contradicts`, when a newer decision or plan replaces an older one.
  `part_of` links a capture to its plan.
- **`wiki vocab diff`** shows how the installed vocabulary differs from the
  starter. **`wiki migrate vocabulary`** appends whatever is missing and
  never rewrites or removes a line. It is opt-in: without `--yes` it only
  prints the changes. `plan-vocabulary` still works.
- **Turtle export.** `wiki vocab export --ttl` renders the vocabulary as an
  RDFS/OWL T-box. The starter's rendering ships as
  `haikei_wiki/capture_tbox.ttl`, and a test fails if it drifts from the
  TOML.

### Changed

- **Plugin id renamed `haikei.wiki` → `herdr.wiki`** (owner decision,
  2026-11-15). Action names moved with the id (`herdr.wiki.search`,
  `herdr.wiki.capture`, `herdr.wiki.organize`, `herdr.wiki.context-dump`)
  and the plugin display name is now "Herdr Wiki". The `haikei_wiki`
  Python package, the `wiki` CLI and the launchd label
  (`com.haikei.wiki-organize`) are unchanged. The config dir herdr gives a
  plugin is named by its id, so existing installs move their `tbox.toml`
  once — see [README › Migrating from haikei.wiki](README.md#migrating-from-haikeiwiki).
  Until then the plugin keeps reading the legacy config file and prints a
  one-line migration hint to stderr; it never copies or deletes your files.
