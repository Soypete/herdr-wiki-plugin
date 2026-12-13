# Worker brief

A worker starts with no knowledge of the plan, the other workers, or why this task exists. The brief is its whole scaffold. Most worker failures trace back to a brief that left something to guess.

Write each brief to `$BRIEFS/<name>.md` (a scratch directory), then send it with `herdr agent prompt <name> "$(cat "$BRIEFS/<name>.md")"`. The worker is already running in its own `herdr worktree` workspace; the brief tells it where it is.

## Principles

- **One outcome.** A brief that asks for two unrelated things gets half of each.
- **Say why.** One or two sentences of purpose lets the worker make sensible calls you didn't anticipate.
- **Bounded context.** Search wiki before targeted `rg`; don't paste whole histories. For 100K OpenCode contexts, checkpoint at 60-70K and compact/restart near 80K.
- **Atomic history.** Require one logical change per commit; dependent PRs form a GitHub stack (`gh stack`) with a single chain owner.
- **Name the plan.** Every brief carries the plan id (`P-NNNN`). Captures in the worker's herdr session link `part_of` the plan automatically; the id lets the worker check that, and pass `--plan` when it runs outside the session.
- **Point, don't paste.** Name the wiki searches and files to read; don't paste whole files into the prompt.
- **Wiki writes go through commands only.** The worker writes to the wiki exclusively via `wiki capture`/`claim`/`reserve`/`release`/`supersede`/`withdraw` — never by creating or editing files under the wiki's inbox/ or wiki/ directories (a hand-written record breaks organize for every orchestrator).
- **Make "done" checkable.** An exact test command and an exact deliverable.
- **Draw the fence.** Say what is out of scope and which files belong to other workers.
- **Tell it how to stop.** What to do when blocked, so it records the problem instead of improvising around it.

## Template

```markdown
# Task: <name> — <one-line outcome>

## Why
<1–2 sentences: what this enables and where it fits in the larger goal.>

## Context — read first
- `wiki search "<query>"` — <what they'll find: e.g. the token format decision>
- After those searches, use targeted `rg -n "<symbol>" <relevant/path>` to locate current implementation and tests; inspect only matching files.
- `<path/to/file>` — <why it matters>
- Plan: `wiki plan show <P-NNNN>` — the task list and everything already captured `part_of` it; see which tasks other workers own.

## Scope
- Change: <files/packages/areas>
- Do NOT touch: <paths owned by other workers or out of scope>
- Interfaces you must honor: <signatures, API contracts, schemas>

## Environment
- Worktree workspace: <path> (herdr workspace <workspace-id>, created for you; do not create or remove worktrees)   Branch: <branch>   Base: <parent-branch>
- Plan: <P-NNNN>. Your captures link `part_of` it automatically through the herdr session `<session>`. If `wiki capture` warns about a stale or missing binding, pass `--plan <P-NNNN>` and tell the orchestrator.
- Bash/test runs: in this pane, or a split (`herdr pane split --current --direction right --cwd <path> --no-focus`). Never start another agent here.
- PR: dependent layers are a GitHub stack (`gh stack`, submitted as drafts with `gh stack submit --draft`); otherwise open it as a **DRAFT** (`gh pr create --draft --base <parent-branch>`). The orchestrator verifies the draft; only then do you mark it ready and request the owner's review.

## Done means
1. Unit tests cover the change, including <specific cases>.
2. `<exact test command>` passes.
3. Changes are in small, logically atomic commits, each independently understandable.
4. **DRAFT** PR opened with `gh pr create --draft --base <parent-branch>`, with a description covering what/why/how-tested. Do NOT mark it ready yourself: the orchestrator verifies the draft, then tells you to mark it ready and request the owner's review (the owner reviews only ready PRs).
5. A wiki `handoff` (linked `part_of` <P-NNNN> — check the capture output) records wiki queries, changed commits, PR URL, head sha, tests and remaining work.
6. Reply with: PR URL, test command output summary, anything the reviewer should look at first.
7. Do not merge until the orchestrator tells you the owner approved a specific head sha; then merge with `gh pr merge <N> --squash --match-head-commit <sha>` (see *Merge after approval*).
8. When the PR merges or closes (or work on it stops): run the PR closeout steps — the brief's last section — before your pane closes.

## Coordination
- Before editing, run every wiki search named above. If a relevant contract or decision conflicts with this brief, stop and report the conflict before changing the interface.
- Record durable decisions with `wiki capture --type decision ...`.
- If you change a shared interface: `wiki capture --type contract_change ... --link about:<page>`.
- If the orchestrator or another worker records a relevant contract change, read it and capture an `ack` before continuing against that interface.
- If you are blocked: `wiki capture --type blocker ...`, then stop and say "BLOCKED: <one line>". Don't work around it.
- Before finishing, capture a task-linked `handoff` summarizing wiki search queries (including empty results), decisions applied, atomic commits, PR URL, test results, and any loose ends.
```

Every brief ends with this **footer** — the coordination terms the worker agrees to (issue #20):

```markdown
## Footer
- **Files I own (claim):** <exact files/dirs from Scope>. Register them yourself before editing, per the wiki skill (*Claims and reservations*): `wiki claims --repo <r> --paths '<globs>'` first, then `wiki claim --repo <r> --paths '<globs>' --pr <n> --branch <b> --owner <your name> --expires 7d`, and `wiki release <id>` when the PR merges. For any ordered value (migration number, eval-case id) use `wiki reserve` BEFORE writing the file; the next free value is: <value>.
- **PR shape:** dependent layers are a GitHub stack (`gh stack`, submitted as drafts with `gh stack submit --draft`); otherwise a plain base-branch PR opened as a DRAFT (`gh pr create --draft --base <parent-branch>`).
- **Review:** the draft is not done until the orchestrator verifies it; only then do you mark it ready (`gh pr ready <N>`) and request review from the owner — the owner reviews only ready PRs. Check `gh pr view <N> --json author` shows the worker identity (bot), not you: GitHub will not let an author approve their own PR; if it shows the owner, you used plain `gh` — re-open through the worker-git-identity skill's wrapper. If an agent review is wanted, a pi reviewer reads your handoff and captures an `ack` or a `blocker` (`answers:` your handoff); fix a blocker and capture a new handoff.
- **Merge after approval:** you merge your own PR, and only after the orchestrator relays the owner's approval of a specific head: `gh pr merge <N> -R <owner>/<repo> --squash --match-head-commit <sha>` for a single PR; if you own a stack, run `gh stack merge <PR>` for the highest approved layer — re-check every layer's head right before running it and stop if one changed. If a merge fails because a head moved, stop and say so; the PR needs a fresh approval. Never merge an unapproved PR, never `--admin`. The orchestrator removes your worktree after the merge; you never delete branches.
- **Scope discipline:** if I would touch a file outside my claim, stop and reply "OUT-OF-SCOPE: <file>" instead of editing it.
- **Coordination:** your only coordination tools are `wiki claim`/`reserve`/`release` and `wiki capture`. Do not message other workers and do not reorder anything. If your claim overlaps another or a number is already taken, capture a `blocker`, say "BLOCKED: <one line>", and wait for the orchestrator.
```

Every brief also ends with the **PR closeout** steps (wiki decision "PR closeout protocol", 2026-11-15) — paste this after the footer as the brief's last section:

```markdown
## PR closeout
When your PR merges or closes (or you stop working on it), before your pane closes:
1. Verify the real state: `gh pr view <N> -R <owner>/<repo> --json state,mergedAt,mergeCommit`.
2. Capture ONE final handoff titled `<worker>: <repo>#<N> MERGED <sha8>` or `<repo>#<N> CLOSED (<reason>)`, with merge/head sha, CI result and follow-ups (it links `part_of` the plan like every capture).
3. `wiki supersede` each of your earlier handoffs, claims and blockers about that PR `--by` the final handoff (`wiki withdraw` if one was wrong), including blockers the merge resolves.
4. `wiki release` every file claim and reservation you hold.
5. Verify: `wiki search "<repo>#<N>"` shows no page of yours still asserting the PR is open.
6. Never `wiki delete` or `wiki archive`: both are owner commands; supersede or withdraw keeps history.
7. Reply "CLOSED OUT" and stay idle; the orchestrator removes your worktree workspace.
```

Orchestrators: each tick, run `gh pr view` for every tracked PR; if one is MERGED or CLOSED and the worker has not done steps 2–5, send it this checklist and keep its pane open until done. After it replies CLOSED OUT, run `herdr worktree remove --workspace <id>`. Run `wiki audit` every ~5 tasks and act on `merged_pr`, `dead_branch` and `resolved_blocker` findings in your own herd.

**One step per prompt for opencode workers.** opencode sessions drift when a brief gives context but not the exact single step — a one-line test fix once became 1.5h of rebase planning this way. Send one concrete step per prompt: file, line, expected value, and the test command (`<file>:<line>` — make X equal Y, then run Z). Interrupt (`esc`) with a smaller prompt if the worker has not pushed within N minutes.

## Worked example

```markdown
# Task: auth-api — add token refresh endpoint

## Why
Web clients currently log users out when the access token expires. This endpoint lets them refresh silently. auth-ui (another worker) builds the client side on top of your PR.

## Context — read first
- `wiki search "refresh token decision"` — we chose rotating refresh tokens, 14-day lifetime.
- `internal/auth/token.go` — existing issuance logic; reuse `signToken`.
- Plan: `wiki plan show P-0042`.

## Scope
- Change: `internal/auth/`, `api/routes.go`
- Do NOT touch: `web/` (auth-ui owns it)
- Interface: `POST /auth/refresh` → `{access_token, refresh_token, expires_in}`; auth-ui is coding against this shape.

## Environment
- Worktree workspace: ~/.herdr/worktrees/app/token-refresh-api (workspace w4)   Branch: token-refresh-api   Base: main
- Plan: P-0042 (herdr session `token-refresh`; captures link `part_of` it automatically).
- PR: dependent layers are a GitHub stack (`gh stack`, submitted as drafts with `gh stack submit --draft`); otherwise `gh pr create --draft --base main`.

## Done means
1. Unit tests for: valid refresh, expired refresh token, reused (rotated-out) refresh token.
2. `go test ./internal/auth/... ./api/...` passes.
3. DRAFT PR via `gh pr create --draft --base main`; mark ready and request the owner's review only after the orchestrator verifies it.
4. Reply with PR URL + test summary.
5. Merge only when the orchestrator relays the owner's approval of a head sha: `gh pr merge <N> --squash --match-head-commit <sha>`.
6. When the PR merges or closes: run the PR closeout steps (the brief's last section) before your pane closes.

## Coordination
- If the response shape must change, capture a `contract_change` linked `about:` the refresh decision BEFORE changing it — auth-ui depends on it.
- Blocked → capture `blocker`, reply "BLOCKED: ...", stop.
- Finish with a `handoff` capture (check it printed `part_of:P-0042`).
```

## Re-brief after a failed attempt

Don't resend the same brief. Add a short section at the top:

```markdown
## Previous attempt
- What happened: <e.g. tests failed on expired-token case; worker edited web/ which is out of scope>
- Change this time: <e.g. only touch internal/auth; expired case must return 401 not 500>
```
