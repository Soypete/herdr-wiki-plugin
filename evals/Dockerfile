# The skill-eval sandbox image: the pi-agent-template image (Pi, kei-lime-pi,
# kei-proxy, start-pi) plus herdr, agentware-evals, python3, this plugin and
# `wiki`. Build from the repository root (evals/host.sh build does):
#
#   podman build -f evals/Dockerfile -t localhost/herdr-evals:dev .
#
# Every input is pinned:
# - the base is the released template image: the v0.1.0 tag for the reader, and
#   the digest in that release's IMAGE_DIGEST.txt, which is what is enforced
#   (HaikeiLabs/pi-agent-template, revision 57d58e8);
# - herdr is the GitHub release binary, checked against the sha256 GitHub
#   records for the release asset;
# - agentware-evals and its dependencies are wheels checked against
#   evals/requirements-agentware.txt (--require-hashes).
# No secret is in any layer: the Kei runtime credential reaches the sandbox
# only as an OpenShell provider placeholder (evals/README.md).

ARG BASE_IMAGE=public.ecr.aws/o1a1k4g0/pi-agent:v0.1.0@sha256:12babd94f951f1cf828696bcdad6c13d04569fd586f0b9412797b64e9fe23417
# The template's own build image (node:22-bookworm-slim, multi-arch index).
ARG FETCH_IMAGE=docker.io/library/node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

# --- herdr, from GitHub releases, pinned by sha256.
FROM ${FETCH_IMAGE} AS herdr
ARG TARGETARCH
ARG HERDR_VERSION=0.9.5
ARG HERDR_SHA256_ARM64=17d7536f2da50859523680ef279dffcac8e4a235f4e46fe8da6c2ec44141897c
ARG HERDR_SHA256_AMD64=14d9e8bc8b4a9e0118d77c32266f76d461f09b40342eb23752960bd89f59929d
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
WORKDIR /dl
RUN set -eu; \
    case "$TARGETARCH" in \
      arm64) asset=herdr-linux-aarch64; sum=$HERDR_SHA256_ARM64 ;; \
      amd64) asset=herdr-linux-x86_64; sum=$HERDR_SHA256_AMD64 ;; \
      *) echo "unsupported architecture $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o herdr "https://github.com/herdrdev/herdr/releases/download/v${HERDR_VERSION}/${asset}"; \
    echo "$sum  herdr" | sha256sum -c -; \
    install -m 0755 herdr /out-herdr; \
    /out-herdr --version | grep -qx "herdr ${HERDR_VERSION}"

# --- agentware-evals in a venv, built on the base so the venv's python3 is
# the final image's (/usr/bin/python3.11). Wheels only, every hash checked.
FROM ${BASE_IMAGE} AS agentware
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*
COPY evals/requirements-agentware.txt /tmp/requirements-agentware.txt
RUN python3 -m venv /opt/agentware \
 && /opt/agentware/bin/pip install --no-cache-dir --disable-pip-version-check \
      --require-hashes --only-binary=:all: --no-deps -r /tmp/requirements-agentware.txt \
 && /opt/agentware/bin/pip uninstall -y pip \
 && /opt/agentware/bin/agentware-evals --help >/dev/null

# --- the eval image.
FROM ${BASE_IMAGE}
USER root
# python3 for agentware-evals, `wiki` and the plugin's actions (the stdlib
# only for the plugin; watchdog is needed only by the wiki daemon).
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 \
 && rm -rf /var/lib/apt/lists/*

COPY --from=herdr /out-herdr /usr/local/bin/herdr
COPY --from=agentware /opt/agentware /opt/agentware
# The plugin: only what herdr, `wiki` and the eval runners read.
COPY herdr-plugin.toml /opt/herdr-wiki-plugin/herdr-plugin.toml
COPY haikei_wiki /opt/herdr-wiki-plugin/haikei_wiki
COPY bin /opt/herdr-wiki-plugin/bin
COPY skills /opt/herdr-wiki-plugin/skills
COPY scripts/run-evals.mjs /opt/herdr-wiki-plugin/scripts/run-evals.mjs
COPY evals/run.sh /opt/herdr-wiki-plugin/evals/run.sh

# Read-only and root's, like the rest of /opt. `wiki` resolves its symlink
# to find the package.
RUN find /opt/herdr-wiki-plugin -name __pycache__ -prune -exec rm -rf {} + \
 && chown -R root:root /opt/herdr-wiki-plugin /opt/agentware \
 && chmod -R u+rwX,go+rX,go-w /opt/herdr-wiki-plugin /opt/agentware \
 && chmod 0755 /opt/herdr-wiki-plugin/bin/wiki /opt/herdr-wiki-plugin/evals/run.sh \
 && ln -s /opt/herdr-wiki-plugin/bin/wiki /usr/local/bin/wiki \
 && ln -s /opt/agentware/bin/agentware-evals /usr/local/bin/agentware-evals \
 && herdr --version && agentware-evals --help >/dev/null

# The plugin commit the image was built from; agentware-evals records it as
# git_sha (it reads GITHUB_SHA, there is no git in the image).
ARG GIT_SHA=unknown
USER 1000:1000
# WIKI_PATH is a throwaway inside /sandbox (run.sh makes a fresh one per run);
# the owner's wiki never enters the image or the sandbox.
ENV HOME=/sandbox/home \
    SHELL=/bin/bash \
    WIKI_PATH=/sandbox/evals/wiki \
    EVAL_GIT_SHA=${GIT_SHA} \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/agent/bin:/usr/local/bin:/usr/bin:/bin

# Link the plugin into the `evals` herdr session the runs use: start that
# session's server, link, check, stop. The link is session state under
# /sandbox/home; run.sh links again if it is missing.
RUN set -eu; \
    mkdir -p "$HOME"; \
    herdr --session evals server >/tmp/herdr-build.log 2>&1 & \
    n=0; until herdr --session evals workspace list >/dev/null 2>&1; do \
      n=$((n + 1)); [ "$n" -le 40 ] || { cat /tmp/herdr-build.log >&2; exit 1; }; sleep 0.25; done; \
    herdr --session evals plugin link /opt/herdr-wiki-plugin >/dev/null; \
    herdr --session evals plugin list --plugin herdr.wiki --json | grep -q '"herdr.wiki"'; \
    herdr session stop evals >/dev/null; \
    rm -f /tmp/herdr-build.log

WORKDIR /sandbox
CMD ["/bin/sh"]
