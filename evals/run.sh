#!/usr/bin/env bash
# Run this plugin's skill evals inside the OpenShell eval sandbox
# (evals/Containerfile), with the model from a Kei model profile and every
# run inside a headless herdr server. Manual only: never in CI.
#
#   run.sh [--out DIR] [--skill NAME]... [--profile-id UUID]
#          [--wire openai|vllm|llamacpp] [--jobs N] [--repeats N]
#          [--threshold X] [--legacy]
#
# evals/host.sh run calls it through `openshell sandbox exec` and downloads
# DIR afterwards. What it does:
#
#   1. Resolves the Kei model profile assigned to the runtime's agent with
#      `kei-proxy model profile --metadata-only` (or --profile-id). The call
#      goes to the Kei control plane, where OpenShell swaps the
#      KEI_RUNTIME_TOKEN placeholder for the runtime installation credential
#      (the kei-runtime provider). Only auth_type none is used: the sandbox
#      holds no model key.
#   2. Writes a one-profile agentware profiles file for that endpoint and
#      model. The endpoint goes in EVAL_KEI_MODEL_BASE_URL and is never
#      printed; agentware-evals scrubs URLs from its output.
#   3. Starts `herdr --session evals server` and links the plugin, with a
#      throwaway WIKI_PATH.
#   4. For each skill with skills/claude/<skill>/evals/suite.json
#      (agentware.eval-suite.v1), runs agentware-evals in its own herdr pane
#      and writes DIR/agentware/<skill>/benchmark.{json,md}.
#   5. With --legacy, runs the evals.json cases through pi (start-pi) in herdr
#      panes and grades them with pi: DIR/legacy/.
#
# Why not agentware's `backend: kei`: it reads GET /v1/model-config on the
# kei-proxy socket with KEI_RUNTIME_TOKEN as the bearer, and kei-proxy refuses
# an OpenShell placeholder there (invalid_runtime_token). Step 1 is the path
# the template's start-pi uses for Pi's model.
#
# Exit: 0 every suite met the threshold; 1 a suite is below it; 2 a run did
# not execute (missing tool, no profile, blocked agentware run, no suites).
set -euo pipefail
set +x

plugin=/opt/herdr-wiki-plugin
session=evals
out="" profile_id="" wire=openai jobs=1 repeats="" threshold=0.9 legacy=0
skills=()

say() { printf '%s\n' "$*"; }
die() { printf 'run.sh: %s\n' "$1" >&2; exit "${2:-2}"; }
usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-2}"; }

while [ $# -gt 0 ]; do
	case $1 in
	--out) out=${2:?}; shift 2 ;;
	--skill) skills+=("${2:?}"); shift 2 ;;
	--profile-id) profile_id=${2:?}; shift 2 ;;
	--wire) wire=${2:?}; shift 2 ;;
	--jobs) jobs=${2:?}; shift 2 ;;
	--repeats) repeats=${2:?}; shift 2 ;;
	--threshold) threshold=${2:?}; shift 2 ;;
	--legacy) legacy=1; shift ;;
	-h | --help) usage 0 ;;
	*) usage ;;
	esac
done

uuid='^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
[ -z "$profile_id" ] || [[ $profile_id =~ $uuid ]] || die "--profile-id must be a UUID"
case $wire in openai | vllm | llamacpp) ;; *) die "--wire must be openai, vllm or llamacpp" ;; esac
[[ $jobs =~ ^[1-9][0-9]?$ ]] || die "--jobs must be 1-99"
[ -z "$repeats" ] || [[ $repeats =~ ^[1-9][0-9]?$ ]] || die "--repeats must be 1-99"
[[ $threshold =~ ^(0(\.[0-9]+)?|1(\.0+)?)$ ]] || die "--threshold must be between 0 and 1"
for s in ${skills[@]+"${skills[@]}"}; do
	[[ $s =~ ^[a-z0-9][a-z0-9-]{0,63}$ ]] || die "bad skill name: $s"
	[ -d "$plugin/skills/claude/$s" ] || die "no skill $s"
done

# --- 0. the sandbox, as start-pi expects it.
for t in herdr agentware-evals node python3 start-pi /opt/kei/bin/kei-proxy; do
	command -v "$t" >/dev/null 2>&1 || die "$t is missing: run this in the evals/Containerfile image"
done
case "${KEI_RUNTIME_TOKEN:-}" in
openshell:resolve:env:*KEI_RUNTIME_TOKEN) ;;
"") die "no Kei runtime credential: create the sandbox with the Kei runtime provider (evals/host.sh sandbox)" 3 ;;
*) die "KEI_RUNTIME_TOKEN is not an OpenShell placeholder; refusing to run" 3 ;;
esac

stamp=$(date -u +%Y-%m-%dT%H-%M-%SZ)
out=${out:-/sandbox/evals-out/$stamp}
case $out in /sandbox/* | /tmp/*) ;; *) die "--out must be under /sandbox or /tmp" ;; esac
mkdir -p "$out"
out=$(cd "$out" && pwd -P)

# A throwaway wiki: what the skills capture during a run stays in the run.
mkdir -p /sandbox/evals
WIKI_PATH=$(mktemp -d /sandbox/evals/wiki.XXXXXX)
export WIKI_PATH

# --- 1. the Kei model profile (metadata only, never a key).
export KEI_RUNTIME_TOKEN_SOURCE=openshell
export KEI_RUNTIME_CONTROL_PLANE_URL="${KEI_RUNTIME_CONTROL_PLANE_URL:-https://app.haikeilabs.com}"
export KEI_RUNTIME_STATE_DIR=/sandbox/kei/state
export KEI_PROXY_MODEL_CREDENTIAL_IN_LISTINGS=false
mkdir -p "$KEI_RUNTIME_STATE_DIR"
chmod 700 /sandbox/kei "$KEI_RUNTIME_STATE_DIR"
profile_json=$(/opt/kei/bin/kei-proxy model profile --metadata-only ${profile_id:+--profile-id "$profile_id"} 2>"$out/kei-profile.log") ||
	{ cat "$out/kei-profile.log" >&2; die "kei-proxy could not resolve the Kei model profile (is one assigned to the runtime's agent?)"; }
# Fields, one per line: profile_id, display_name, default_model, auth_type,
# status, endpoint. The endpoint is checked here and never echoed.
mapfile -t f < <(python3 -c '
import json, re, sys
p = json.loads(sys.argv[1])
ep = p.get("endpoint") or ""
ok = re.fullmatch(r"https://[a-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?", ep) is not None
for k in ("profile_id", "display_name", "default_model", "auth_type", "status"):
    print(re.sub(r"[^A-Za-z0-9 ._:/@-]", "", str(p.get(k) or "")))
print(ep.rstrip("/") if ok else "")
' "$profile_json")
profile_json=""
[ "${f[4]}" = active ] || die "Kei model profile ${f[0]} is ${f[4]:-unknown}, not active"
[ "${f[3]}" = none ] || die "Kei model profile ${f[0]} has auth type ${f[3]}; the eval sandbox holds no model key, so only none is used"
[ -n "${f[2]}" ] || die "Kei model profile ${f[0]} names no default model"
[ -n "${f[5]}" ] || die "Kei model profile ${f[0]} has an endpoint this sandbox cannot use (https, a host, a path)"
export EVAL_KEI_MODEL_BASE_URL=${f[5]}
f[5]=""
say "Kei model profile: ${f[1]} (${f[0]}), model ${f[2]}"

# --- 2. the agentware profiles file: names the env var, never the URL.
profiles=$out/model-profiles.yaml
cat >"$profiles" <<EOF
# Written by evals/run.sh from Kei model profile ${f[0]}.
profiles:
  kei:
    backend: $wire
    model: "${f[2]}"
    base_url_env: EVAL_KEI_MODEL_BASE_URL
    concurrency: $jobs
    temperature: 0
    seed: 42
EOF
cat >"$out/run.json" <<EOF
{"created_at": "$stamp", "git_sha": "${EVAL_GIT_SHA:-unknown}", "kei_model_profile": "${f[1]}",
 "kei_model_profile_id": "${f[0]}", "model": "${f[2]}", "wire": "$wire", "threshold": $threshold}
EOF

# --- 3. a headless herdr server, its own session, the plugin linked.
herdr session stop "$session" >/dev/null 2>&1 || true
herdr --session "$session" server >"$out/herdr-server.log" 2>&1 &
server_pid=$!
# shellcheck disable=SC2329 # run by the EXIT trap
stop_server() {
	herdr session stop "$session" >/dev/null 2>&1 || kill "$server_pid" 2>/dev/null || true
}
trap stop_server EXIT
n=0
until herdr --session "$session" workspace list >/dev/null 2>&1; do
	n=$((n + 1))
	[ "$n" -le 60 ] || { tail -n 20 "$out/herdr-server.log" >&2; die "herdr server did not start"; }
	sleep 0.5
done
if ! herdr --session "$session" plugin list --plugin herdr.wiki --json 2>/dev/null | grep -q '"herdr.wiki"'; then
	herdr --session "$session" plugin link "$plugin" >/dev/null || die "herdr plugin link failed"
fi
ws=$(herdr --session "$session" workspace create --cwd /sandbox --label skill-evals --no-focus |
	python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["workspace"]["workspace_id"])')

# Run a script in a new tab of the eval workspace and wait for it. Output
# and exit code go through files; the done marker is printed by printf, so
# the command line herdr echoes cannot match the wait.
in_pane() { # in_pane LABEL SCRIPT -> the script's exit code
	local label=$1 script=$2 token tab pane rc
	token=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
	printf '\necho $? >%q.exit\nprintf "EVAL-%%s-%%s\\n" DONE %s\n' "$script" "$token" >>"$script"
	tab=$(herdr --session "$session" tab create --workspace "$ws" --cwd /sandbox --label "$label" --no-focus)
	pane=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["result"]["root_pane"]["pane_id"])' "$tab")
	herdr --session "$session" pane run "$pane" "sh $(printf %q "$script")" >/dev/null
	rc=0
	herdr --session "$session" pane wait-output "$pane" --regex "^EVAL-DONE-$token\\s*\$" --timeout 7200000 >/dev/null || rc=$?
	herdr --session "$session" tab close "$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["result"]["tab"]["tab_id"])' "$tab")" >/dev/null 2>&1 || true
	[ "$rc" -eq 0 ] || { echo 2; return; }
	cat "$script.exit" 2>/dev/null || echo 2
}

# --- 4. agentware suites, one skill at a time.
if [ ${#skills[@]} -eq 0 ]; then
	for d in "$plugin"/skills/claude/*/; do
		s=$(basename "$d")
		[ -f "$d/evals/suite.json" ] || [ "$legacy" = 1 ] && skills+=("$s")
	done
fi
worst=0
ran=0
scripts=$out/.scripts
mkdir -p "$scripts"
for s in ${skills[@]+"${skills[@]}"}; do
	suite=$plugin/skills/claude/$s/evals/suite.json
	[ -f "$suite" ] || { say "$s: no evals/suite.json, skipped"; continue; }
	ran=$((ran + 1))
	dest=$out/agentware/$s
	mkdir -p "$dest"
	script=$scripts/agentware-$s.sh
	{
		# shellcheck disable=SC2016 # expanded in the pane, not here
		echo 'export GITHUB_SHA="${EVAL_GIT_SHA:-unknown}"'
		printf 'agentware-evals --suite %q --profiles %q --model-profile kei --out %q --jobs %q --threshold %q --transcripts %q' \
			"$suite" "$profiles" "$dest" "$jobs" "$threshold" "$dest/transcripts.jsonl"
		[ -z "$repeats" ] || printf ' --repeats %q' "$repeats"
		printf ' >%q 2>&1\n' "$dest/agentware.log"
	} >"$script"
	say "$s: agentware-evals in herdr pane"
	rc=$(in_pane "agentware-$s" "$script")
	case $rc in
	0) say "$s: every suite met $threshold" ;;
	1) say "$s: below $threshold (see $dest/benchmark.md)"; [ "$worst" -ge 1 ] || worst=1 ;;
	*) say "$s: run did not execute (exit $rc); see $dest/agentware.log"; worst=2 ;;
	esac
done

# --- 5. the legacy evals.json cases: pi in herdr panes, graded by pi.
if [ "$legacy" = 1 ]; then
	say "legacy evals.json: warming up kei-proxy and pi"
	start-pi -p --no-session "Reply with the one word ready." >"$out/pi-ready.txt" 2>"$out/pi-ready.log" ||
		{ tail -n 20 "$out/pi-ready.log" >&2; die "pi did not answer in the sandbox"; }
	legacy_args=()
	for s in ${skills[@]+"${skills[@]}"}; do
		[ -f "$plugin/skills/claude/$s/evals/evals.json" ] && legacy_args+=(--skill "$s")
	done
	if [ ${#legacy_args[@]} -gt 0 ]; then
		ran=$((ran + 1))
		rc=0
		PI_BIN=start-pi node "$plugin/scripts/run-evals.mjs" --harness pi --herdr-session "$session" \
			--answer-only --jobs "$jobs" --out "$out/legacy" "${legacy_args[@]}" || rc=$?
		if [ "$rc" -eq 0 ]; then
			PI_BIN=start-pi node "$plugin/scripts/run-evals.mjs" --harness pi --grader pi \
				--grade-only "$out/legacy" --jobs "$jobs" || rc=$?
		fi
		case $rc in 0) ;; 1) [ "$worst" -ge 1 ] || worst=1 ;; *) worst=2 ;; esac
	fi
fi

[ "$ran" -gt 0 ] || die "no skill has evals/suite.json (pass --legacy for evals.json cases)"
rm -rf "$scripts"
say "results: $out"
exit "$worst"
