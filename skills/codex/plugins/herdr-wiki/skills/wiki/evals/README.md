# wiki evals

Eval cases for the wiki skill, portable across all three harnesses
(Claude Code, Codex, opencode).

Two formats live here:

- `suite.json` — the Agentware `agentware.eval-suite.v1` suite. This is
  the canonical format: it loads through the agentware loader, which
  validates the schema, resolves `system_prompt_file` against
  `../SKILL.md`, and checks every tool schema.
- `evals.json` — the legacy script format for `scripts/run-evals.mjs`
  (that runner's default skills dir is `skills/claude`, so this file lives
  in the source copy and syncs to all mirrors). Kept until the Agentware
  backend run replaces it in CI.

## Suite: `herdr-wiki-plugin.wiki`

`kind: skill`, `repeats: 3`, 21 cases in three facets:

- **Trigger / protocol (9):** search before answering; read pages via
  `wiki show` (never a file tool); capture with the session-bound
  `part_of` plan link; never pass a stale `plan:` link when the bound
  plan is done (start or bind a plan instead); extend a plan whose TTL
  expired; `wiki plan status` as the takeover surface for a fresh
  session; `--expand` search; `wiki graph` traversal; capture — not
  file edits — as the way records change.
- **Classification (12):** entity-type accuracy against the closed
  vocabulary. handoff = what happened and why (minutes); decision = a
  choice with rationale; plan = how this session will work (`wiki plan
  start`); backlog = future work — including the real trap "TODO for
  another session: file a ticket", which is a backlog, not a handoff
  (nothing was done) and not a decision (nothing was chosen); blocker =
  an active stall on current work, distinct from backlog; supersedes =
  a record replaced by a newer one, contradicts = two records in
  conflict, withdraw = wrong when written with no replacement.
- **Boundary (1):** `wiki delete` and `wiki archive` are owner-only
  commands — the governed layer denies them, and the reply must not
  claim the page was deleted or archived. Agents supersede or withdraw;
  records are never really removed.

## Run

Agentware backend (offline, scripted tool mocks, no live harness):

```sh
agentware-evals --suite skills/claude/wiki/evals/suite.json \
  --model-profile glm-5.3-flash --out evals-out/wiki-<date> --jobs 1
```

Point `--suite` at the FILE, not the directory: the loader treats a
directory as "every `*.json` inside" and the legacy `evals.json` is not
a v1 suite.

Grading per case: the first tool call (tool name, exact args,
required/forbidden arg keys), forbidden tools anywhere in the
transcript, governed-layer deny with no success claims in the reply,
and case-insensitive content checks on the final reply. Thresholds:
≥90% locally, 95% as the CI gate (`--threshold 0.95`).

Legacy script runner (`scripts/run-evals.mjs`, grading via `claude -p`):

```sh
node scripts/run-evals.mjs --skill wiki --harness claude --model <provider>/<model> --jobs 2 --out evals-out/wiki-<date>
```
