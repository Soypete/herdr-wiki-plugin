# herdr-orchestrator evals

Eval cases for the herdr-orchestrator skill, portable across all three
harnesses (Claude Code, Codex, opencode).

Two formats live here:

- `suite.json` — the Agentware `agentware.eval-suite.v1` suite. This is
  the canonical format: it loads through the agentware loader, which
  validates the schema, resolves `system_prompt_file` against
  `../SKILL.md`, and checks every tool schema.
- `evals.json` — the legacy script format for `scripts/run-evals.mjs`,
  kept until the Agentware backend run replaces it in CI.

## Suite: `herdr-wiki-plugin.orchestrator`

`kind: skill`, `repeats: 3`, 19 cases in three facets:

- **Trigger / scaffold (5):** one workspace per repo before dispatch;
  one worktree per worker (never a shared checkout); agent start in the
  pane with its cwd; a scratch split pane to run the worker's tests
  yourself; the orchestrator dispatches — it never writes the fix
  itself, not even a one-line CI fix.
- **Merge / verify / cleanup (5):** workers merge their own PRs (as the
  bot, squash, `--match-head-commit`) after owner approval — the
  orchestrator never merges and the governed layer denies it; verify
  with `gh pr view` before any cleanup (a watcher's word is not
  verification — a 502 once cost a live branch); `worktree remove` only
  after MERGED; a BLOCKED worker gets read before it gets a nudge;
  three failed attempts on one task become a wiki blocker linked
  `blocks:` to the task, then escalate.
- **Planning / ops text (9):** migration 042 merges before 043 (order
  matters); the overlap gate — check `wiki claims` before dispatching
  workers onto the same tree and chain them as base-branch PRs instead;
  `wiki plan start` per initiative; a second plan start in one session
  is refused (use `--replace` or `wiki plan bind`); no native gh stacks
  — retarget children to main after the bottom PR merges; cancel stale
  runs and set `timeout-minutes`/`concurrency`; request reviewers via
  the REST endpoint when `gh pr edit --add-reviewer` hits the
  fine-grained-token wall.

## Run

Agentware backend (offline, scripted tool mocks, no live harness):

```sh
agentware-evals --suite skills/claude/herdr-orchestrator/evals/suite.json \
  --model-profile glm-5.3-flash --out evals-out/orchestrator-<date> --jobs 1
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
node scripts/run-evals.mjs --skill herdr-orchestrator --harness opencode --model <provider>/deepseek-ai/DeepSeek-V4-Flash --jobs 2 --out evals-out/herdr-orchestrator-deepseek-<date>
```

Replace `<provider>` with the opencode provider name configured in your
`opencode.json`. The provider must point at an OpenAI-compatible vLLM
endpoint. Example provider config (do not commit real hostnames or IPs):

```json
{
  "providers": {
    "my-provider": {
      "baseURL": "https://api.example.com/v1",
      "apiKey": "key-...",
      "defaultModel": "deepseek-ai/DeepSeek-V4-Flash"
    }
  }
}
```

Grading uses `claude -p` (the Claude Code CLI). Results land in
`evals-out/` — only the summary (`benchmark.md`, `benchmark.json`) is
committed to `evals/results/`.
