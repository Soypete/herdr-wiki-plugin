# Skill evals in headless herdr, inside OpenShell, governed by Kei

The skill evals run where the skills run: a headless herdr server, with this
plugin linked and `wiki` on PATH, inside an OpenShell sandbox built on
[HaikeiLabs/pi-agent-template](https://github.com/HaikeiLabs/pi-agent-template).
The model comes from a Kei model profile, and the sandbox reaches Kei through
the evals' own Kei runtime installation. **Manual runs only, never CI.**

| File | What it is |
| --- | --- |
| `Dockerfile` | The eval image: the template image pinned by tag and digest, plus herdr (pinned, sha256-checked), agentware-evals (hash-pinned wheels), python3, this plugin and `wiki` |
| `requirements-agentware.txt` | `haikeilabs-agentware[evals]==0.20.0` and its dependencies, with hashes for linux aarch64 and x86_64 |
| `sandbox-policy.yaml` | The template's sandbox policy, plus the plugin, the agentware venv, the pty devices, and python3 to the model endpoint |
| `run.sh` | Runs in the sandbox: resolves the Kei model profile, starts `herdr server`, runs each skill's suite with agentware-evals in a herdr pane |
| `host.sh` | Runs on your machine: build, Kei installation and OpenShell provider, sandbox, run, download, publish |

## What runs

1. **Agentware suites (primary).** Every `skills/claude/<skill>/evals/suite.json`
   (`agentware.eval-suite.v1`, written by the eval-cases work) runs through
   `agentware-evals` in its own herdr pane, so `HERDR_ENV`, `HERDR_SOCKET_PATH`
   and `HERDR_PANE_ID` are real. A skill without a `suite.json` is skipped.
   Output: `<run>/agentware/<skill>/benchmark.{json,md}`, `transcripts.jsonl`
   and `agentware.log`.
2. **Legacy `evals.json` cases (`--legacy`).** `scripts/run-evals.mjs
   --harness pi --herdr-session evals` runs each case through `start-pi -p`
   in a herdr pane, with and without the skill, then grades with pi
   (`--grader pi`). Output: `<run>/legacy/`.

The `wiki` the skills see is a throwaway (`WIKI_PATH` under
`/sandbox/evals/`), new for each run. Your own wiki never enters the image or
the sandbox.

## Prerequisites

- `kei` (logged in as an org owner or admin), `openshell` (0.1.11 was used),
  `podman` (running: `podman machine start` on macOS) and `jq`.
- A Kei workspace with a model profile that is **active**, has **auth type
  `none`** and an **https** endpoint. The sandbox holds no model key, which is
  the template's rule too (its `docs/model-provider.md`).
- OpenShell's `kei-runtime` provider profile. If you already ran the
  template's `./setup.sh`, it is imported. Otherwise pass
  `--template <pi-agent-template checkout>` to `host.sh provider`.

## The Kei runtime credential becomes the OpenShell provider

`host.sh provider` does what the template's `setup.sh` does (steps 5 and 6),
for a separate installation named `herdr-evals`. The evals then have their
own agent, audit trail and model assignment:

1. `kei bot init --platform cli --name herdr-evals --workspace WS` creates the
   runtime installation.
2. `kei bot credential --installation ID --workspace WS` issues the runtime
   credential **once**. `host.sh` captures it in a shell variable and passes
   it only in the environment of `openshell provider create --name
   kei-herdr-evals --type kei-runtime --credential KEI_RUNTIME_TOKEN`. It then
   clears the variable. The credential never goes into a file, an argument, a
   log, the terminal or an image layer.
3. The first credential also creates the installation's agent. `host.sh`
   assigns your model profile to it (`kei model-profiles assign`).

In the sandbox, `KEI_RUNTIME_TOKEN` holds only an OpenShell placeholder.
OpenShell swaps in the real value only on the kei-proxy requests to the Kei
control plane that the `kei-runtime` provider profile lists. `run.sh` and the
template's `start-pi` refuse to run with anything else in that variable.

`evals-out/.host/state` (gitignored) records names and ids, never the
credential. If `provider create` fails after the credential was issued, run
`host.sh provider` again: it rotates the credential (`--rotate`) because the
first one is gone.

To reuse the template's own installation instead, skip `host.sh provider` and
pass `host.sh sandbox --provider kei-pi-agent`. You then also need
`model_endpoint=` in the state file.

### Why not agentware's `backend: kei`

Agentware's Kei backend reads `GET /v1/model-config` on the kei-proxy socket,
with `KEI_RUNTIME_TOKEN` as the bearer. kei-proxy (0.16.0, `serve.go`
`authorized`) refuses an OpenShell placeholder on that route, answering
`invalid_runtime_token`, so that backend cannot run in this sandbox. `run.sh`
uses the path the template's `start-pi` uses for Pi's model instead:
`kei-proxy model profile --metadata-only`, a control-plane call that OpenShell
authenticates. From that answer it writes a one-profile agentware file:
`backend: openai` (`--wire vllm|llamacpp` to change it), the profile's model,
and `base_url_env: EVAL_KEI_MODEL_BASE_URL`. The endpoint stays in that
environment variable, is never printed, and agentware-evals scrubs URLs from
everything it writes. The model is still the one Kei assigns to the agent.

## Build, set up, run

From the repository root:

```sh
evals/host.sh build                                          # podman build -f evals/Dockerfile
evals/host.sh provider --workspace WS --profile PROFILE      # Kei installation + OpenShell provider
evals/host.sh sandbox                                        # openshell sandbox create (--recreate after a rebuild)
evals/host.sh run                                            # every skill's suite.json
evals/host.sh run --skill herdr-orchestrator --repeats 3     # one skill, 3 runs per case
evals/host.sh run --legacy --jobs 2                          # also the evals.json cases through pi
```

`run` passes its flags to `run.sh`:

| Flag | Meaning | Default |
| --- | --- | --- |
| `--skill NAME` | Only this skill (repeatable) | every skill with a suite |
| `--profile-id UUID` | Another assigned Kei model profile | the agent's assigned one |
| `--wire openai\|vllm\|llamacpp` | agentware's request dialect for the endpoint | `openai` |
| `--jobs N` | Cases in flight; use 1 on a shared model host | `1` |
| `--repeats N` | Runs per case, overriding the suite's `repeats` | the suite's |
| `--threshold X` | Minimum pass rate per suite | `0.9` |
| `--legacy` | Also run the `evals.json` cases (pi in herdr, graded by pi) | off |

The exit code is the worst over all skills. 0 means every suite met the
threshold. 1 means a suite fell below it. 2 means a run did not execute: no
profile, a blocked agentware run (see its `agentware.log`), or no suites.

To remove everything, run `evals/host.sh remove`. After asking, it deletes
the sandbox, the provider, the Kei installation (which revokes its
credential) and the image.

## Results: only the benchmark is committed

`host.sh run` downloads the run to `evals-out/sandbox/<timestamp>/`
(gitignored). Then:

```sh
evals/host.sh publish evals-out/sandbox/<timestamp>
```

This copies only `benchmark.json` and `benchmark.md` into
`skills/claude/<skill>/evals/results/<date>-herdr-pi-<kei profile>/`, and
into `...-legacy/` for the `evals.json` cases. Commit those files. Do not
commit transcripts, logs or responses.

You can grade a legacy run again on the host with Claude:
`node scripts/run-evals.mjs --grade-only evals-out/sandbox/<timestamp>/legacy`.

## Verified and not verified

| Step | Status |
| --- | --- |
| `podman build -f evals/Dockerfile .` (arm64): base digest pulled, herdr sha256, agentware wheel hashes, `herdr plugin link` | Tested |
| `run.sh` in the image under plain podman, with a stub kei-proxy, a placeholder token and a local fake model. Covers: profile resolution, `herdr server`, plugin linked, agentware-evals in a pane scoring a suite, exit codes, endpoint absent from outputs | Tested |
| `run.sh --legacy` under podman, with a stub `start-pi`: answers in herdr panes, grading with `--grader pi` | Tested |
| `host.sh provider` and `sandbox` with stub `kei`/`openshell`: the credential only in `provider create`'s environment, the state file 0600, the policy rendered | Tested |
| The real OpenShell sandbox: landlock with the pty devices, the python3 network rule, the kei-runtime provider | **Not verified** (needs the owner's Kei org) |
| `kei-proxy model profile --metadata-only` through the OpenShell placeholder | **Not verified** here; it is the path `start-pi`/kei-lime-pi use |
| amd64 build | Not built; the herdr and wheel hashes for x86_64 are pinned |

## Updating the pins

- **Base image.** Take `image=` from the new pi-agent-template release's
  `IMAGE_DIGEST.txt` (`gh release download vX.Y.Z -R
  HaikeiLabs/pi-agent-template -p IMAGE_DIGEST.txt`) and write it as
  `<repo>:vX.Y.Z@sha256:...`: the digest is enforced, the tag only names the
  version, so change both. Check `sandbox-policy.yaml` against that release's
  `openshell/sandbox-policy.yaml`.
- **herdr.** Set `HERDR_VERSION` and the two sums from `gh api
  repos/herdrdev/herdr/releases/tags/vX.Y.Z -q '.assets[]|.name+" "+.digest'`.
- **agentware.** In an empty directory, for `m` in `aarch64` and `x86_64`:
  `pip download --only-binary=:all: --platform manylinux2014_$m --platform
  manylinux_2_17_$m --platform manylinux_2_28_$m --python-version 3.11
  --implementation cp --abi cp311 --abi abi3 --abi none
  'haikeilabs-agentware[evals]==X.Y.Z' -d $m`. Then write each wheel's
  version and sha256 into `requirements-agentware.txt`, with both
  architectures' hashes for a compiled package.
