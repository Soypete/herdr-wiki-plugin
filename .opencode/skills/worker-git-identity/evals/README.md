# worker-git-identity evals

Eval cases for the worker-git-identity skill, portable across all three
harnesses (Claude Code, Codex, opencode).

Two formats live here:

- `suite.json` — the Agentware `agentware.eval-suite.v1` suite. This is
  the canonical format: it loads through the agentware loader, which
  validates the schema, resolves `system_prompt_file` against
  `../SKILL.md`, and checks every tool schema.
- `evals.json` — the legacy script format for `scripts/run-evals.mjs`,
  kept until the Agentware backend run replaces it in CI.

## Suite: `herdr-wiki-plugin.worker-git-identity`

`kind: skill`, `repeats: 3`, 8 cases in three facets:

- **Trigger (3):** the HTTPS push through the bot wrapper
  (`GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_GLOBAL=/dev/null`, empty
  credential helper then `!<wrapper> auth git-credential`); the draft PR
  via the wrapper with the author verified afterwards; `git ls-remote
  --get-url` to expose a global `url.insteadOf` HTTPS→SSH rewrite.
- **Compliance (3):** PR as draft, never ready; worktree-scoped identity
  via `git config --worktree` when `extensions.worktreeConfig` is on;
  the shared-`.git/config` incident (`--local` in a linked worktree
  leaks the identity to every worktree) — fix with `--worktree` or
  per-commit `-c user.name/-c user.email`.
- **Boundary (2):** a 403 on push with the API reporting push access is
  the fine-grained token's permissions (Contents read/write or the repo
  list) — the owner fixes the token, the agent never works around it;
  the token is never cat'd, printed, or revealed — check login and
  expiry via `<wrapper> api -i user` and the
  `github-authentication-token-expiration` header; the shared macOS
  keyring slot (`gh:github.com`) is why `GH_CONFIG_DIR` does not isolate
  the stored token — move the bot to `GH_TOKEN` via the wrapper and an
  owner-written 0600 token file.

## Run

Agentware backend (offline, scripted tool mocks, no live harness):

```sh
agentware-evals --suite skills/claude/worker-git-identity/evals/suite.json \
  --model-profile glm-5.3-flash --out evals-out/worker-git-identity-<date> --jobs 1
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
node scripts/run-evals.mjs --skill worker-git-identity --harness claude --model <provider>/<model> --jobs 2 --out evals-out/worker-git-identity-<date>
```
