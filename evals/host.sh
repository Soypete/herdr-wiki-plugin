#!/usr/bin/env bash
# Host side of the manual skill evals: build the eval image, give the evals
# their own Kei runtime installation as an OpenShell provider, create the
# sandbox, run evals/run.sh in it, download and publish the results.
#
#   evals/host.sh build
#   evals/host.sh provider --workspace WS --profile PROFILE [--template DIR]
#   evals/host.sh sandbox [--provider NAME] [--model-allowed-ip CIDR]... [--recreate]
#   evals/host.sh run [run.sh flags...]
#   evals/host.sh publish DIR
#   evals/host.sh remove [--yes]
#
# Needs podman (build); kei, openshell and jq (provider, sandbox, run).
# KEI, OPENSHELL and PODMAN override the binaries.
#
# The credential follows HaikeiLabs/pi-agent-template setup.sh exactly: it
# goes from `kei bot credential` straight into the environment of
# `openshell provider create`, never into a file, an argument, a log or the
# terminal. In the sandbox KEI_RUNTIME_TOKEN is only an OpenShell placeholder.
# evals-out/.host/state (gitignored) holds names and ids, no secret.
set -euo pipefail
set +x

root=$(cd "$(dirname "$0")/.." && pwd -P)
state_dir=$root/evals-out/.host
state=$state_dir/state
name=herdr-evals
image=localhost/herdr-evals:dev
sandbox_out=/sandbox/evals-out

kei() { "${KEI:-kei}" "$@"; }
openshell() { "${OPENSHELL:-openshell}" "$@"; }
podman() { "${PODMAN:-podman}" "$@"; }

say() { printf '%s\n' "$*"; }
die() { printf 'host.sh: %s\n' "$1" >&2; exit "${2:-1}"; }
need() { local t; for t in "$@"; do command -v "$t" >/dev/null 2>&1 || die "missing: $t"; done; }

get() { [ -f "$state" ] && sed -n "s/^$1=//p" "$state" | tail -1 || true; }
put() {
	mkdir -p "$state_dir"
	chmod 700 "$state_dir"
	local tmp=$state.tmp
	{ [ -f "$state" ] && grep -v "^$1=" "$state" || true; printf '%s=%s\n' "$1" "$2"; } >"$tmp"
	chmod 600 "$tmp"
	mv "$tmp" "$state"
}

uuid='^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'

# --- build: the image, with the commit it is built from.
build() {
	need "${PODMAN:-podman}" git
	podman info >/dev/null 2>&1 || die "podman is not running (on macOS: podman machine start)"
	local sha
	sha=$(git -C "$root" rev-parse HEAD)
	git -C "$root" diff --quiet HEAD -- || sha=$sha-dirty
	podman build -f "$root/evals/Containerfile" --build-arg "GIT_SHA=$sha" -t "$image" "$root"
	put image "$image"
	say "built $image ($sha)"
}

# --- provider: a Kei runtime installation for the evals, its credential in
# an OpenShell provider, a model profile (auth type none) assigned to its agent.
provider() {
	local ws="" prof="" template=""
	while [ $# -gt 0 ]; do
		case $1 in
		--workspace) ws=${2:?}; shift 2 ;;
		--profile) prof=${2:?}; shift 2 ;;
		--template) template=${2:?}; shift 2 ;;
		*) die "usage: host.sh provider --workspace WS --profile PROFILE [--template DIR]" 2 ;;
		esac
	done
	need "${KEI:-kei}" "${OPENSHELL:-openshell}" jq
	ws=${ws:-$(get workspace)} prof=${prof:-$(get profile)}
	[ -n "$ws" ] && [ -n "$prof" ] || die "give --workspace and --profile (kei workspaces list; kei model-profiles list --workspace WS)" 2
	[[ $ws =~ ^[A-Za-z0-9][A-Za-z0-9\ ._-]{0,99}$ ]] || die "bad workspace name" 2
	kei workspaces list >/dev/null 2>&1 || die "not logged in to Kei: run kei login (an org owner or admin approves it)"

	local found id endpoint auth status
	found=$(kei model-profiles list --workspace "$ws" --json | jq -c --arg p "$prof" '
		(if type == "array" then . else ([.. | arrays] | add // []) end)
		| map(select(type == "object" and (.profile_id == $p or .display_name == $p)))') ||
		die "cannot read the model profiles of $ws"
	[ "$(jq length <<<"$found")" = 1 ] || die "want exactly one model profile called $prof in $ws (give its id)"
	id=$(jq -r '.[0].profile_id // ""' <<<"$found")
	endpoint=$(jq -r '.[0].endpoint // ""' <<<"$found")
	auth=$(jq -r '.[0].auth_type // ""' <<<"$found")
	status=$(jq -r '.[0].status // "active"' <<<"$found")
	[[ $id =~ $uuid ]] || die "model profile $prof has no id"
	[ "$status" = active ] || die "model profile $prof is $status, not active"
	[ "$auth" = none ] || die "model profile $prof has auth type $auth; the eval sandbox holds no model key, so only none is used"
	[[ $endpoint =~ ^https://[a-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$ ]] ||
		die "model profile $prof has an endpoint the sandbox cannot use: https, a host, a path, nothing else"
	put workspace "$ws"
	put profile "$id"
	put model_endpoint "$endpoint"
	say "workspace $ws, profile $id"

	if ! openshell provider profile export kei-runtime >/dev/null 2>&1; then
		[ -n "$template" ] && [ -f "$template/openshell/providers/kei-runtime.yaml" ] ||
			die "OpenShell has no kei-runtime provider profile: pass --template <pi-agent-template checkout> to import it"
		openshell provider profile import -f "$template/openshell/providers/kei-runtime.yaml" >/dev/null ||
			die "cannot import the kei-runtime provider profile"
		say "imported provider profile kei-runtime"
	fi

	local inst
	inst=$(get installation)
	if [ -z "$inst" ]; then
		inst=$(kei bot init --platform cli --name "$name" --workspace "$ws" | jq -r '.installation_id // ""') ||
			die "kei bot init failed"
		[[ $inst =~ $uuid ]] || die "kei bot init returned no installation id"
		put installation "$inst"
		say "created installation $inst"
	fi

	if [ -z "$(get provider)" ]; then
		# Issued once; after a failed provider create the next run rotates it.
		local tok rc rotate=()
		[ -z "$(get credential_issued)" ] || rotate=(--rotate)
		put credential_issued 1
		tok=$(kei bot credential --installation "$inst" --workspace "$ws" ${rotate[@]+"${rotate[@]}"} 2>/dev/null) || {
			tok=""
			die "kei bot credential failed"
		}
		if [[ ! $tok =~ ^kh_live_[A-Za-z0-9_-]+$ ]] || [ "${#tok}" -lt 20 ] || [ "${#tok}" -gt 4096 ]; then
			tok=""
			die "kei bot credential did not print one runtime credential"
		fi
		rc=0
		KEI_RUNTIME_TOKEN=$tok openshell provider create \
			--name "kei-$name" --type kei-runtime --credential KEI_RUNTIME_TOKEN >/dev/null || rc=$?
		tok=""
		[ "$rc" -eq 0 ] || die "openshell provider create failed (exit $rc); run host.sh provider again"
		put provider "kei-$name"
		say "created provider kei-$name"
	fi

	local agent
	agent=$(get agent)
	if [ -z "$agent" ]; then
		agent=$(kei bot agents list --installation "$inst" | jq -r '[.. | objects | .agent_id? | strings] | unique | if length == 1 then .[0] else "" end') ||
			die "cannot list the agents of installation $inst"
		[[ $agent =~ $uuid ]] || die "installation $inst does not have exactly one agent yet; run host.sh provider again"
		put agent "$agent"
	fi
	kei model-profiles assign "$id" --workspace "$ws" --agent "$agent" >/dev/null ||
		die "kei model-profiles assign failed"
	say "agent $agent uses profile $id"
}

# Fill in the sandbox policy for the model endpoint.
policy() {
	local ep=$1 out=$2 hostport base host port ips=""
	shift 2
	hostport=${ep#https://}
	hostport=${hostport%%/*}
	base=${ep#https://"$hostport"}
	base=${base%/}
	host=${hostport%%:*}
	port=443
	[ "$host" = "$hostport" ] || port=${hostport#*:}
	if [ $# -gt 0 ]; then
		ips="allowed_ips: [$(printf '"%s", ' "$@" | sed 's/, $//')]"
	fi
	sed -e "s|{{MODEL_HOST}}|$host|" -e "s|{{MODEL_PORT}}|$port|" -e "s|{{MODEL_BASE}}|$base|g" \
		-e "s|{{ALLOWED_IPS}}|$ips|" "$root/evals/sandbox-policy.yaml" >"$out"
}

# --- sandbox: from the eval image, with the provider and the policy.
sandbox() {
	local pv="" recreate=0 ips=()
	while [ $# -gt 0 ]; do
		case $1 in
		--provider) pv=${2:?}; shift 2 ;;
		--recreate) recreate=1; shift ;;
		--model-allowed-ip)
			[[ ${2:-} =~ ^[0-9a-fA-F.:]+/[0-9]{1,3}$ ]] || die "bad --model-allowed-ip (want an address/prefix)" 2
			ips+=("$2"); shift 2 ;;
		*) die "usage: host.sh sandbox [--provider NAME] [--model-allowed-ip CIDR]... [--recreate]" 2 ;;
		esac
	done
	need "${OPENSHELL:-openshell}"
	pv=${pv:-$(get provider)}
	[ -n "$pv" ] || die "no provider: run host.sh provider (or pass --provider NAME)"
	[ -n "$(get image)" ] || die "no image: run host.sh build"
	[ -n "$(get model_endpoint)" ] || die "no model endpoint: run host.sh provider"
	if openshell sandbox get "$name" >/dev/null 2>&1; then
		[ "$recreate" = 1 ] || { say "have sandbox $name (--recreate after a rebuild)"; return; }
		openshell sandbox delete "$name" >/dev/null
	fi
	local file rc=0
	file=$(mktemp "${TMPDIR:-/tmp}/eval-sandbox-policy.XXXXXX")
	trap 'rm -f "$file"' RETURN
	policy "$(get model_endpoint)" "$file" ${ips[@]+"${ips[@]}"}
	openshell sandbox create --name "$name" --from "$(get image)" --policy "$file" \
		--provider "$pv" --no-auto-providers --no-tty --detach >/dev/null || rc=$?
	[ "$rc" -eq 0 ] || die "openshell sandbox create failed (exit $rc)"
	put sandbox "$name"
	say "created sandbox $name"
}

# --- run: evals/run.sh in the sandbox, then download its results.
run() {
	need "${OPENSHELL:-openshell}"
	local sb stamp rc=0 dest
	sb=$(get sandbox)
	[ -n "$sb" ] || die "no sandbox: run host.sh sandbox"
	stamp=$(date -u +%Y-%m-%dT%H-%M-%SZ)
	openshell sandbox exec "$sb" --no-tty --no-login-shell -- \
		/opt/herdr-wiki-plugin/evals/run.sh --out "$sandbox_out/$stamp" "$@" || rc=$?
	dest=$root/evals-out/sandbox
	mkdir -p "$dest"
	openshell sandbox download "$sb" "$sandbox_out/$stamp" "$dest" ||
		die "download failed; the results are in the sandbox at $sandbox_out/$stamp"
	say "results: $dest/$stamp (run.sh exit $rc)"
	say "publish: evals/host.sh publish $dest/$stamp"
	return "$rc"
}

# --- publish: copy only benchmark.{json,md} into each skill's evals/results/.
publish() {
	local dir=${1:?usage: host.sh publish DIR}
	[ -f "$dir/run.json" ] || die "$dir is not a run.sh results directory"
	python3 - "$root" "$dir" <<'PY'
import json, pathlib, re, shutil, sys
root, run = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
meta = json.loads((run / "run.json").read_text())
slug = lambda s: re.sub(r"[^a-z0-9.-]+", "-", s.lower()).strip("-")
name = f"{meta['created_at'][:10]}-herdr-pi-{slug(meta['kei_model_profile'] or meta['model'])}"
written = []
for bench in sorted((run / "agentware").glob("*/benchmark.json")):
    skill = bench.parent.name
    dest = root / "skills" / "claude" / skill / "evals" / "results" / name
    dest.mkdir(parents=True, exist_ok=True)
    for f in ("benchmark.json", "benchmark.md"):
        shutil.copyfile(bench.parent / f, dest / f)
    written.append(dest)
legacy = run / "legacy" / "skill-benchmark.json"
if legacy.exists():
    b = json.loads(legacy.read_text())
    for skill, configs in b.get("by_skill", {}).items():
        dest = root / "skills" / "claude" / skill / "evals" / "results" / f"{name}-legacy"
        dest.mkdir(parents=True, exist_ok=True)
        one = {**{k: v for k, v in b.items() if k not in ("results", "by_skill")},
               "kei_model_profile": meta["kei_model_profile"], "model": meta["model"], "git_sha": meta["git_sha"],
               "results": [r for r in b["results"] if r.get("skill") == skill], "by_skill": {skill: configs}}
        (dest / "benchmark.json").write_text(json.dumps(one, indent=2) + "\n")
        pct = lambda c: f"{round(100 * c['passed'] / c['total'])}% ({c['passed']}/{c['total']})" if c and c.get("total") else "-"
        (dest / "benchmark.md").write_text(
            f"# {skill} evals (legacy evals.json, pi in herdr, Kei model profile {meta['kei_model_profile']})\n\n"
            f"| With skill | Without skill |\n| --- | --- |\n| {pct(configs.get('with_skill'))} | {pct(configs.get('without_skill'))} |\n")
        written.append(dest)
for d in written:
    print(d.relative_to(root))
if not written:
    sys.exit("nothing to publish")
PY
	say "commit only these benchmark.{json,md} files"
}

remove() {
	local yes=0 sb pv inst img
	[ "${1:-}" != --yes ] || yes=1
	sb=$(get sandbox) pv=$(get provider) inst=$(get installation) img=$(get image)
	if [ -z "$sb$pv$inst$img" ]; then
		say "nothing to remove (evals-out/.host/state lists nothing)"
		return
	fi
	say "This deletes:"
	[ -z "$sb" ] || say "  OpenShell sandbox    $sb"
	[ -z "$pv" ] || say "  OpenShell provider   $pv"
	[ -z "$inst" ] || say "  Kei installation     $inst (its credential stops working)"
	[ -z "$img" ] || say "  podman image         $img"
	if [ "$yes" != 1 ]; then
		local reply=""
		[ -t 0 ] || die "remove needs --yes when there is no terminal to ask on" 2
		read -r -p "Delete them? [y/N] " reply
		case "$reply" in y | Y | yes) ;; *) say "nothing deleted"; return ;; esac
	fi
	if [ -n "$sb" ]; then openshell sandbox delete "$sb" >/dev/null && put sandbox ""; fi
	if [ -n "$pv" ]; then openshell provider delete "$pv" >/dev/null && put provider ""; fi
	if [ -n "$inst" ]; then
		kei bot delete --installation "$inst" --yes >/dev/null && { put installation ""; put agent ""; put credential_issued ""; }
	fi
	if [ -n "$img" ]; then podman rmi "$img" >/dev/null && put image ""; fi
	[ -z "$(get sandbox)$(get provider)$(get installation)$(get image)" ] || die "some deletes failed; evals-out/.host/state lists what is left"
	say "removed"
}

cmd=${1:-}
[ $# -eq 0 ] || shift
case $cmd in
build) build ;;
provider) provider "$@" ;;
sandbox) sandbox "$@" ;;
run) run "$@" ;;
publish) publish "$@" ;;
remove) remove "$@" ;;
*) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
