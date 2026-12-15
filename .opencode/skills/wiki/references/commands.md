# Wiki command guide

Every `wiki` command with examples, checked against the real CLI
(`./bin/wiki <cmd> --help`). The installed `wiki --help` is the syntax
authority: if a flag here is missing from `--help`, use what `--help` shows.

Multiple named local wikis are supported. Select one with `--wiki NAME` (before
or after a command), configured in `[wikis.roots]` in `wiki.toml`. Selection
order is `--wiki`, `WIKI_PATH`, the configured default, then the default wiki
directory. Unknown names fail; a broken configuration exits 2 for commands
requiring a wiki unless `WIKI_PATH` selects one. See the human command reference in `docs/commands.md` for all flags.

## Read

```bash
wiki search "token rotation" --mode hybrid --explain --top-k 10        # hybrid search; inbox records included, marked inbox:
wiki search "migration" --type decision        # filter by record type
wiki search "skills" --since 7d                # only recent records (24h, 7d, or a date)
wiki search "kei-cli" --repo your-org/your-repo   # only records mentioning a repo
wiki search "refresh tokens" --expand 1        # add linked neighbours of hits, marked via:<predicate>
wiki search "handoff" --status active          # filter by lifecycle status (active, expired, superseded, withdrawn)
wiki search "token rotation" --plan P-0042     # only records part_of this plan
wiki search "auth" --no-inbox --json           # settled pages only; structured output for parsing
wiki show wiki/decision/token-rotation.md      # full page (path as printed by search)
wiki show inbox:20261211T165527782418-78751200 # full pending inbox record
wiki stats                                     # counts: pages, inbox, claims, plans
wiki inbox --json                              # list pending capture records
```

Read hits in full with `wiki show`, never from a snippet and never with a file
tool. An empty search result is valid — record the query in your handoff.

## Graph traversal

```bash
wiki graph wiki/decision/token-rotation.md --depth 2   # what this page connects to: supersedes, part_of, blocks, answers
wiki graph inbox:20261211T165527782418-78751200        # inbox:<id> works as a graph root too
wiki graph <page> --json                               # structured edges for parsing
```

`--expand N` on `search` adds linked neighbours of each hit, marked
`via:<predicate>`; `wiki graph <page>` walks links from one page (default depth
2). Both accept `inbox:<id>` refs. The installed `wiki --help` is the syntax
authority.

## Capture (the only way to write)

```bash
wiki capture --title "auth: rotating refresh tokens, 14d lifetime" \
             --type decision \
             --content "..." \
             --link about:wiki/plan/auth-refresh.md \
             --link derived_from:inbox:20261210T...-abcd
```

- `--type` and link predicates come from the closed vocabulary (see SKILL.md);
  invalid values are rejected. Do not guess or coerce.
- `--link predicate:target` is repeatable. Targets are page paths, `inbox:<id>`,
  capture ids, or URLs.
- In a herdr session with a bound plan, captures get `part_of:<P-NNNN>`
  automatically. Override per capture with `--plan <id>` / `--no-plan`, or set
  `WIKI_PLAN` in the environment (per pane or workspace). An unknown plan id is
  a hard error.

### The four definitions

| Type | It is |
|---|---|
| `handoff` | the historical record / minutes — what was done or not, and why |
| `decision` | what we chose |
| `backlog` | what someone should do later (new type; lifecycle open/picked_up/done/dropped) |
| `plan` | how a session will do it |

The resolving handoff for a backlog item links `answers:` to it.

### Supersede by id

When a record replaces an older one, the new capture carries the tracing link:

```bash
wiki capture --title "SUPERSEDED: routing now from local config" \
             --type decision --content "..." \
             --link supersedes:20261210T...-abcd          # capture id or page path
wiki supersede wiki/decision/old-routing.md --by <new-page-or-url> [--reason "..."]
```

Organize resolves the `supersedes:` link and marks the target
`status: superseded` with `superseded_by` set to the new record. No title
heuristics. Use `contradicts` only for two records that disagree and are both
still live.

## Plans

```bash
wiki plan start --title "auth-refresh: ship token rotation" \
                --content "$(cat plan.md)" --ttl 7d    # allocates P-NNNN, binds $HERDR_SESSION
wiki plan start --title "Release" --content "- [ ] Review" --no-bind  # no session binding
wiki plan status                                       # active/interrupted/expired plans with open tasks (takeover surface)
wiki plan show P-0042                                  # the plan and everything captured part_of it
wiki plan extend P-0042 --by 3d                        # push back an expiring TTL (takes the plan id)
wiki plan bind <id> [--session SESSION]               # bind this session to an existing plan
wiki plan active <page>                               # lifecycle: set the plan's status back to active
wiki plan unbind                                      # drop the session binding
wiki plan complete|interrupt|archive <page>            # lifecycle; complete/archive clear the binding
```

Backlog items are a capture type (`--type backlog`), with their own subcommand:

```bash
wiki backlog add --title "wire the deploy hook" --content "..." --for P-0042
wiki backlog list [--status open|picked_up|done|dropped]
wiki backlog set <ref> <state>        # ref: inbox:<id> or page path; state: open, picked_up, done, dropped
```

Clash handling: `plan start` in a session that already has an active plan is
refused unless `--replace` (the old plan is superseded by the new one). A stale
binding (completed/archived/expired plan under a reused session name) warns and
links nothing — rebind or start.

## Claims, reservations, releases (coordination)

```bash
wiki claims --repo your-org/your-repo                        # who holds what; flags overlaps
wiki claims --repo your-org/your-repo --paths 'internal/**' --json
wiki claim  --repo your-org/your-repo --paths 'internal/auth/*.go,README.md' \
            --branch feat/x --pr 123 --owner <name> --expires 7d
wiki release <claim-id>                                      # when the PR merges or you stop
wiki reserve --repo your-org/your-repo --kind migration --value 074 --owner <name>
```

Claims expire (default 24h; set `--expires` to cover the PR's life). A
reservation does not refuse a taken value — re-run `wiki claims` right after
reserving and resolve clashes yourself.

## Audit and vocabulary (read-only)

```bash
wiki audit --json                          # orphans, broken links, stale inbox, unindexed pages
wiki audit --collisions --repo your-org/your-repo   # diff open PRs against active claims
wiki audit --vocabulary                    # advisory T-box check: domain/range mismatches, unknown types/predicates
wiki vocab diff                            # how the installed tbox.toml differs from the starter (never overwrites)
wiki vocab export --ttl [--starter]        # emit the RDFS/OWL Turtle T-box; --starter emits the shipped starter
wiki vocab export --skill-md               # regenerate references/classification.md (committed, byte-checked by a test)
```

`wiki migrate vocabulary [--yes] [--definitions]` is the opt-in migration that
adds `supersedes`/`part_of`, `plan`/`backlog` and their classification metadata
to an installed `tbox.toml`. It reports drift against the starter and never
overwrites. Other migrations: `plan-vocabulary`, `worker-capacity`.

## Owner-only: delete and archive

```bash
wiki delete  page|inbox <exact path or id>   # really removes; logged in log.md
wiki archive page|inbox <exact path or id>   # moves to wiki/.archive/ (inbox records to inbox/archived/)
wiki restore <archived path or id>           # undo an archive (owner command too)
```

Delete and archive are exact-match, no globs. **These commands are not for agents**: agents supersede or
withdraw; delete and archive belong to the owner.

## Organize

```bash
wiki organize            # fold the inbox into the graph (single writer)
wiki organize --daemon   # scheduled-runner mode: one locked pass, logged (launchd)
wiki organize --daemon --interval 900  # repeat at this cadence in seconds
```

Captures are searchable immediately (marked `inbox:`) before organizing. Leave
`organize` to the user or a configured single-writer runner; never edit wiki
files by hand to "fix" what organize should do.
