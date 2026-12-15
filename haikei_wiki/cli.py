"""Command-line interface for agent-context lookups.

This is how an AGENT (opencode, claude, codex, ...) searches the wiki from
inside a pane: it runs a command and reads stdout. Unlike the herdr plugin's
search popup (a human UI), this prints results to the terminal.

Usage:
    python3 -m haikei_wiki search <query> [--top-k N] [--no-inbox] [--json]
    python3 -m haikei_wiki inbox [--json]
    python3 -m haikei_wiki show <page> [--json]
    python3 -m haikei_wiki stats
    python3 -m haikei_wiki capture --title T --type T --content C [--link p:t ...]
    python3 -m haikei_wiki organize
    python3 -m haikei_wiki audit [--json] [--stale-days N] [--structural]
    python3 -m haikei_wiki delete page <path>
    python3 -m haikei_wiki delete inbox <id>
    python3 -m haikei_wiki supersede <page> --by <page-or-url> [--reason "..."]
    python3 -m haikei_wiki withdraw <page> --reason "..."
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import claims as claims_mod
from .adapter import LLMWikiAdapter
from .audit import (
    CONF_JUDGMENT,
    CONF_LIKELY,
    CONF_POSSIBLY,
    run_audit,
    structural_audit,
)
from .capture import (
    Capture,
    CaptureError,
    CaptureInbox,
    WikiRootError,
    WikiSelectionError,
    select_wiki,
    wiki_root,
)
from .cleanup import ArchiveResult, CleanupError, archive_inbox, archive_page, delete_inbox, delete_page, restore
from .context import parse_provenance, resolve_worktree
from .lifecycle import (
    LIFECYCLE_STATES,
    LifecycleError,
    parse_frontmatter,
    supersede,
    withdraw,
)
from . import daemon as daemon_mod
from . import graph as graph_mod
from . import plans as plans_mod
from .plan_registry import DEFAULT_TTL, PlanError, PlanRegistry, is_plan_id
from . import organizer as organizer_mod
from .organizer import OrganizerError, organize
from .search_index import get_index, parse_since
from .show import ShowError, show
from .vocabulary import VocabularyViolation, load_vocabulary


def page_category(text: str, page: Path) -> str:
    """Frontmatter category for filters; falls back to the directory name."""
    fields, _, _ = parse_frontmatter(text)
    cat = str(fields.get("category", "")).strip()
    if cat:
        return cat
    return page.parent.name if page.parent.name not in ("wiki", ".") else ""


# Superseded/withdrawn pages still surface in search (the history is the point)
# but rank below current ones and are labelled so a worker sees at a glance that
# a hit is historical.
_STATUS_DOWNRANK = 0.5

_CONF_ORDER = (CONF_LIKELY, CONF_POSSIBLY, CONF_JUDGMENT)


def _search(
    query: str,
    top_k: int,
    as_json: bool,
    include_inbox: bool = True,
    mode: str = "hybrid",
    explain: bool = False,
    type_filter: str | None = None,
    since: str | None = None,
    repo: str | None = None,
    expand: int = 0,
    status_filter: str | None = None,
    plan: str | None = None,
) -> int:
    root = wiki_root()

    # Pull a wider pool so status down-ranking can reorder before we truncate:
    # a superseded page must not displace a current one from the final top_k.
    # When a filter is set the pool must cover EVERYTHING the query matches -
    # truncating first would hide rare types (a lone plan among thousands of
    # pages). Filtering happens on candidates before the top_k cut.
    filtered = bool(type_filter or status_filter or plan)
    pool = 10**9 if filtered else max(top_k * 3, top_k + 10)

    # The graph powers --plan filtering and --expand; build it once, only when
    # either is requested.
    graph = None
    plan_id = plan_page_ref = None
    if plan:
        graph = graph_mod.build_graph(root)
        plan_id, plan_page_ref = _resolve_plan(graph, plan)
        if plan_id is None:
            print(f"search: unknown plan: {plan!r}", file=sys.stderr)
            return 2
    elif expand > 0:
        graph = graph_mod.build_graph(root)

    # Hybrid/FTS path: the local index is the fast, ranked retrieval source.
    # The adapter scan is the fallback (no FTS5, or an empty index).
    raw_results = None
    search_meta = None
    index = get_index(root)
    if index is not None and index.fts_ok and index.doc_count() > 0:
        raw, search_meta = index.search(query, mode=mode, top_k=pool)
        if search_meta.get("semantic_failed"):
            # --mode semantic with a failing provider: fail cleanly instead of
            # silently returning lexical results (exit 2 = configuration error)
            print(f"wiki search: {search_meta['semantic_failed']}", file=sys.stderr)
            return 2
        if search_meta.get("semantic_error") and search_meta.get("semantic_configured"):
            # hybrid default: degrade to lexical with one warning line
            print(
                f"wiki search: {search_meta['semantic_error']}; "
                "showing lexical results",
                file=sys.stderr,
            )
        hydrated = []
        for path_str, score, breakdown in raw:
            if path_str.startswith("inbox:"):
                rid = path_str[6:]
                m = root / "inbox" / f"{rid}.json"
                if not m.is_file():
                    continue  # index is stale on this record
                try:
                    record = json.loads(m.read_text())
                except (OSError, json.JSONDecodeError):
                    continue
                hydrated.append(
                    (
                        rid,
                        "inbox",
                        f"inbox:{record.get('id', rid)}",
                        str(record.get("title", "")),
                        str(record.get("content", "")),
                        str(record.get("created_at", "")),
                        str(record.get("entity_type", "")),
                        str(record.get("status", "pending")),
                        score,
                        breakdown,
                    )
                )
            else:
                p = root / path_str
                if not p.is_file():
                    continue
                # frontmatter category for filters
                try:
                    text = p.read_text()
                except OSError:
                    continue
                cat = page_category(text, p)
                src_m = re.search(r"^created:\s*(.+)$", text, re.M)
                hydrated.append(
                    (
                        path_str,
                        "page",
                        str(p),
                        p.stem,
                        text,
                        (src_m.group(1).strip().strip('"') if src_m else ""),
                        cat,
                        "",
                        score,
                        breakdown,
                    )
                )
        raw_results = hydrated

    if raw_results is None:
        results = LLMWikiAdapter(root).search_memory(
            query, top_k=pool, include_inbox=include_inbox
        )
        raw_results = []
        for r in results:
            if r.id.startswith("inbox:"):
                rid = r.id[6:]
                m = root / "inbox" / f"{rid}.json"
                created = ""
                etype = ""
                try:
                    record = json.loads(m.read_text())
                    created = str(record.get("created_at", ""))
                    etype = str(record.get("entity_type", ""))
                except (OSError, json.JSONDecodeError):
                    record = {}
                raw_results.append(
                    (
                        rid,
                        "inbox",
                        r.id,
                        str(record.get("title", "")),
                        str(record.get("content", "")),
                        created,
                        etype,
                        str(record.get("status", "pending")),
                        r.score,
                        {},
                    )
                )
            else:
                p = Path(r.id)
                text = ""
                try:
                    text = p.read_text()
                except OSError:
                    pass
                cat = page_category(text, p)
                src_m = re.search(r"^created:\s*(.+)$", text, re.M)
                created = src_m.group(1).strip().strip('"') if src_m else ""
                raw_results.append(
                    (str(p), "page", r.id, p.stem, text, created, cat, "", r.score, {})
                )

    since_ts = parse_since(since) if since else None
    rows = []
    for (
        _key,
        kind,
        path_str,
        title,
        content,
        created,
        category,
        rec_status,
        score,
        breakdown,
    ) in raw_results:
        if kind == "inbox" and not include_inbox:
            continue
        if type_filter and category.lower() != type_filter.lower():
            continue
        if since_ts:
            if not created:
                continue
            try:
                c = datetime.fromisoformat(created)
                if c.tzinfo is None:
                    c = c.replace(tzinfo=timezone.utc)
                if c.timestamp() < since_ts:
                    continue
            except ValueError:
                continue
        if repo and repo.lower() not in (title + " " + content).lower():
            continue
        status = ""
        # Settled wiki pages carry frontmatter status; inbox records default
        # to pending until a lifecycle verb stamps them. Plan pages share the
        # plan lifecycle's rule: an unstamped plan is active.
        if kind == "page" and not path_str.endswith("index.md"):
            fields, _, _ = parse_frontmatter(content or "")
            if Path(path_str).parent.name == "plan":
                status = plans_mod.plan_fields_status(fields)
            else:
                status = str(fields.get("status", "")).strip()
        elif kind == "inbox":
            status = rec_status
        if status_filter and status != status_filter:
            continue
        if plan_id is not None and not _row_in_plan(
            graph, root, path_str, plan_id, plan_page_ref
        ):
            continue
        if kind == "page" and status in LIFECYCLE_STATES:
            score *= _STATUS_DOWNRANK
        row = {
            "path": path_str,
            "source": kind if kind == "inbox" else Path(path_str).name,
            "score": round(score, 3),
            "snippet": " ".join(content.split())[:300]
            if kind == "page"
            else " ".join(f"[inbox] {title}\n{content}".split())[:300],
            "status": status,
        }
        if explain and breakdown:
            row["scores"] = breakdown
        rows.append(row)
    rows.sort(key=lambda x: x["score"], reverse=True)
    rows = rows[:top_k]
    if expand > 0 and graph is not None:
        for row in rows:
            ref = _row_ref(root, row["path"])
            try:
                hits = graph_mod.bfs(graph, ref, depth=expand)
            except graph_mod.GraphError:
                hits = []
            row["links"] = [
                {"via": h.via, "path": h.ref, "title": h.title} for h in hits
            ]
    if as_json:
        payload = {"query": query, "results": rows}
        if search_meta is not None:
            payload["search"] = {
                k: v for k, v in search_meta.items() if k != "requested_mode" or explain
            }
        print(json.dumps(payload, indent=2))
    else:
        if not rows:
            print(f"no results for {query!r}")
            return 1
        print(f"{len(rows)} results for {query!r}")
        for row in rows:
            label = f" [{row['status']}]" if row["status"] else ""
            src = f" ({row['source']})" if explain else ""
            print(f"[{row['score']:.2f}]{label}{src} {row['path']}")
            print(f"    {row['snippet']}")
            for link in row.get("links", []):
                print(f"    via {link['via']} -> {link['path']}")
    return 0


def _row_ref(root: Path, path_str: str) -> str:
    """Search-row path -> graph node ref (inbox refs pass through)."""
    if path_str.startswith("inbox:"):
        return path_str
    p = Path(path_str)
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        try:
            return p.resolve().relative_to(Path(root).resolve()).as_posix()
        except ValueError:
            return path_str


def _row_in_plan(graph, root, path_str, plan_id, plan_page_ref) -> bool:
    """True when a search row is the plan page or is linked part_of it."""
    ref = _row_ref(root, path_str)
    if ref == plan_page_ref:
        return True
    node = graph.nodes.get(ref)
    if not node:
        return False
    return any(
        pred == "part_of"
        and (
            target == plan_id
            or (
                plan_page_ref is not None
                and graph_mod.resolve_ref(graph, target) == plan_page_ref
            )
        )
        for pred, target in node.links
    )


def _resolve_plan(graph, plan: str):
    """Resolve a --plan argument (plan id or plan page ref) to (plan_id, page_ref)."""
    plan = plan.strip()
    if graph_mod.PLAN_ID_RE.match(plan):
        return plan, graph.plan_pages.get(plan)
    ref = graph_mod.resolve_ref(graph, plan)
    node = graph.nodes.get(ref) if ref else None
    if node and node.plan_id:
        return node.plan_id, ref
    return None, None


def _graph(args) -> int:
    g = graph_mod.build_graph(wiki_root())
    try:
        root_ref = graph_mod.resolve_ref(g, args.ref)
        if root_ref is None and args.ref not in g.nodes:
            raise graph_mod.GraphError(f"unknown graph root: {args.ref!r}")
        hits = graph_mod.bfs(g, args.ref, depth=args.depth)
    except graph_mod.GraphError as e:
        print(f"graph: {e}", file=sys.stderr)
        return 2
    if root_ref is None:
        root_ref = args.ref
    if args.json:
        print(
            json.dumps(
                {
                    "root": root_ref,
                    "depth": args.depth,
                    "nodes": [
                        {"ref": h.ref, "title": h.title, "depth": h.depth, "via": h.via}
                        for h in hits
                    ],
                },
                indent=2,
            )
        )
        return 0
    print(f"{len(hits)} node(s) within {args.depth} hop(s) of {root_ref}")
    for h in hits:
        print(f"  d{h.depth} via {h.via} {h.ref}")
    return 0


def _claim(args) -> int:
    paths = [g for g in (args.paths or "").split(",") if g.strip()]
    try:
        c = claims_mod.create_claim(
            repo=args.repo,
            paths=paths,
            branch=args.branch,
            pr=args.pr or 0,
            owner=args.owner or "",
            expires=args.expires,
        )
    except claims_mod.ClaimError as e:
        print(f"claim: {e}", file=sys.stderr)
        return 2
    print(c.id)
    return 0


def _reserve(args) -> int:
    try:
        c = claims_mod.create_reservation(
            repo=args.repo,
            sequence_kind=args.kind,
            value=args.value,
            owner=args.owner or "",
        )
    except claims_mod.ClaimError as e:
        print(f"reserve: {e}", file=sys.stderr)
        return 2
    print(c.id)
    return 0


def _release(claim_id: str) -> int:
    try:
        claims_mod.release(claim_id)
    except claims_mod.ClaimError as e:
        print(f"release: {e}", file=sys.stderr)
        return 2
    print(f"released {claim_id}")
    return 0


def _claims_list(args) -> int:
    active, overlaps = claims_mod.list_claims(repo=args.repo or None, paths=args.paths)
    if args.json:
        print(json.dumps({"claims": active, "overlaps": overlaps}, indent=2))
        return 0
    if not active:
        print("no active claims")
        return 0
    for c in active:
        span = (
            ",".join(c.get("paths", []))
            or f"{c.get('sequence_kind')}={c.get('value')}"
        )
        meta = []
        if c.get("pr"):
            meta.append(f"pr #{c['pr']}")
        if c.get("branch"):
            meta.append(c["branch"])
        if c.get("owner"):
            meta.append(c["owner"])
        suffix = f" ({', '.join(meta)})" if meta else ""
        print(f"{c['id']}  {c['kind']:<12} {c['repo']}  {span}{suffix}")
    for o in overlaps:
        if o["kind"] == "path_overlap":
            print(
                f"OVERLAP {o['repo']} {o['claims'][0]} vs {o['claims'][1]} on {o['paths']}",
                file=sys.stderr,
            )
        else:
            print(
                f"CONFLICT {o['repo']} {o['claims'][0]} vs {o['claims'][1]} on {o['sequence']}",
                file=sys.stderr,
            )
    return 0


def _collisions(args) -> int:
    report, notes = claims_mod.collisions(repos=args.repo or None)
    if args.json:
        print(json.dumps({"collisions": report, "notes": notes}, indent=2))
        return 0
    if not report:
        print("no active claims or PR data; nothing to diff")
        return 0
    for repo, row in report.items():
        print(f"{repo}: {row['claims']} active path/reservation claims")
        for o in row["overlapping_claims"]:
            print(f"  OVERLAP {o['claims']} on {o.get('paths', [])}")
        if row["unclaimed_prs"]:
            print(f"  open PRs with no claim:")
            for u in row["unclaimed_prs"]:
                print(f"    #{u['number']} ({u['branch']}) touches {u['files']} files")
        for c in row["claims_vs_pr"]:
            print(f"  #{c['number']} claims {c['claim']} but also touches unclaimed:")
            for f in c["unclaimed_files"]:
                print(f"    {f}")
    for n in notes:
        print(f"note: {n}")
    return 0


def _show(spec: str, as_json: bool) -> int:
    try:
        page = show(spec)
    except ShowError as e:
        print(f"show: {e}", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(page.to_dict(), indent=2))
        return 0
    print(f"path: {page.path}")
    print(f"title: {page.title}")
    print(f"category: {page.category}")
    print(f"created: {page.created}")
    if page.links:
        print(f"links: {', '.join(page.links)}")
    print()
    print(page.content.rstrip())
    return 0


def _stats(as_json: bool) -> int:
    adapter = LLMWikiAdapter(wiki_root())
    s = adapter.get_stats()
    if as_json:
        print(
            json.dumps(
                {"total_items": s.total_items, "size_bytes": s.storage_size_bytes},
                indent=2,
            )
        )
    else:
        print(f"total_items: {s.total_items}")
        print(f"size: {s.storage_size_bytes / 1024 / 1024:.1f} MB")
    return 0


def _inbox(as_json: bool) -> int:
    records = []
    for path in CaptureInbox(wiki_root()).pending():
        try:
            record = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(record, dict):
            continue

        title = str(record.get("title", ""))
        entity_type = str(record.get("entity_type", ""))
        content = str(record.get("content", ""))
        records.append(
            {
                "path": f"inbox:{path.stem}",
                "source": "inbox",
                "score": 0.0,
                "snippet": " ".join(f"[inbox] {title}\n{content}".split())[:300],
                "title": title,
                "entity_type": entity_type,
                "created_at": str(record.get("created_at", "")),
            }
        )

    records.sort(
        key=lambda record: (record["created_at"], record["path"]), reverse=True
    )
    if as_json:
        print(json.dumps({"results": records}, indent=2))
        return 0
    if not records:
        print("no pending captures")
        return 0

    print(f"{len(records)} pending captures")
    for record in records:
        type_label = f" [{record['entity_type']}]" if record["entity_type"] else ""
        print(f"{record['path']}{type_label} {record['title']}")
        print(f"    {record['snippet']}")
    return 0


def _attach_plan(prov, links: list[dict], vocab, plan_id: str | None) -> None:
    """Record the plan in provenance and add a `part_of` link (deduped).

    Shared by `wiki capture` and `wiki backlog add` so both resolve and
    record the plan exactly the same way. An installed vocabulary without
    `part_of` keeps the provenance but skips the link, so captures are
    never rejected because of plan tracing.
    """
    if not plan_id:
        return
    prov.plan_id = plan_id
    link = {"predicate": "part_of", "target": plan_id}
    if link in links:
        return
    if "part_of" not in vocab.link_predicates:
        print(
            "wiki: installed vocabulary has no `part_of` predicate; plan recorded "
            "in provenance only. Run `wiki migrate vocabulary` to add it.",
            file=sys.stderr,
        )
        return
    links.append(link)


def _parse_links(specs) -> list[dict]:
    links = []
    for spec in specs or []:
        predicate, _, target = spec.partition(":")
        links.append({"predicate": predicate.strip(), "target": target.strip()})
    return links


def _capture(args) -> int:
    prov = resolve_worktree(parse_provenance())
    links = _parse_links(args.link)
    try:
        vocab = load_vocabulary()
        resolution = PlanRegistry(wiki_root()).resolve(
            explicit=getattr(args, "plan", None), no_plan=getattr(args, "no_plan", False)
        )
    except PlanError as e:
        print(f"REJECTED: {e}", file=sys.stderr)
        return 2
    if resolution.warning:
        print(resolution.warning, file=sys.stderr)
    _attach_plan(prov, links, vocab, resolution.plan_id)
    capture = Capture(
        title=args.title,
        entity_type=args.type,
        content=args.content,
        links=links,
        provenance=prov,
    )
    try:
        path = CaptureInbox(wiki_root()).write(capture, vocab)
    except VocabularyViolation as e:
        print(f"REJECTED: {e}", file=sys.stderr)
        return 2
    print(str(path))
    organizer_mod.maybe_auto_organize(wiki_root())
    return 0


def _migrate(args) -> int:
    """Opt-in migrations: plan vocabulary, worker-capacity config."""
    from .vocabulary import config_dir

    cfg = config_dir() / "tbox.toml"
    if not cfg.exists():
        print(f"migrate: no installed vocabulary at {cfg}", file=sys.stderr)
        return 2
    text = cfg.read_text()
    if re.search(r"^plan\s*=", text, re.M):
        print("vocabulary already has the plan entity type; nothing to do")
        return 0
    if not args.yes:
        print(
            "This adds the `plan` entity type to "
            f"{cfg} and is otherwise untouched. Re-run with --yes to apply."
        )
        return 0
    if "[entity_types]" not in text:
        print(f"migrate: {cfg} has no [entity_types] table", file=sys.stderr)
        return 2
    line = 'plan = "A session-scoped execution plan (task list, owners, status; issue #22)."'
    text = text.replace("[entity_types]", f"[entity_types]\n{line}", 1)
    cfg.write_text(text)
    print(f"added plan entity type to {cfg}")
    return 0


def _migrate_vocabulary(args) -> int:
    """Append-only: add starter types, predicates, classes and axioms."""
    from .vocabulary import STARTER_TBOX, migrate_vocabulary_text, vocabulary_path

    cfg = vocabulary_path()
    if not cfg.exists():
        print(f"migrate: no installed vocabulary at {cfg}", file=sys.stderr)
        return 2
    text = cfg.read_text()
    try:
        new_text, changes, replacements = migrate_vocabulary_text(
            text,
            load_vocabulary(cfg),
            load_vocabulary(STARTER_TBOX),
            definitions=bool(getattr(args, "definitions", False)),
        )
    except ValueError as e:
        print(f"migrate: {e}", file=sys.stderr)
        return 2
    if not changes:
        print("vocabulary already has every starter term; nothing to do")
        return 0
    if not args.yes:
        if replacements:
            replaced = ", ".join(t for t, _old, _new in replacements)
            print(
                f"This appends to {cfg} AND replaces the one-line "
                f"description of {replaced} with the starter's definition:"
            )
            for t, old, new in replacements:
                if old and old != new:
                    print(f"  ~ {t}:")
                    print(f"      old: {old}")
                    print(f"      new: {new}")
                else:
                    print(f"  ~ {t} (description text unchanged)")
        else:
            print(f"This appends to {cfg} (nothing is rewritten or removed):")
        for c in changes:
            if replacements and c.startswith("definition for "):
                continue
            print(f"  + {c}")
        print("Re-run with --yes to apply.")
        return 0
    cfg.write_text(new_text)
    load_vocabulary(cfg)  # fail loudly if the result does not parse
    print(f"updated {cfg}: " + "; ".join(changes))
    return 0


def _backlog(args) -> int:
    """`wiki backlog add|list|set` (PR 7): the backlog entity lifecycle."""
    from .backlog import (
        BACKLOG_STATES,
        BacklogError,
        add as backlog_add,
        list_items,
        set_status,
    )
    from .vocabulary import VocabularyViolation

    wiki = wiki_root()
    if args.backlog_cmd == "add":
        # Same provenance + plan resolution path as `wiki capture`: the
        # backlog record knows who added it, from which worktree and pane,
        # and (like a capture) links part_of the active session plan.
        prov = resolve_worktree(parse_provenance())
        links: list[dict] = []
        try:
            vocab = load_vocabulary()
            resolution = PlanRegistry(wiki_root()).resolve(
                explicit=getattr(args, "plan", None),
                no_plan=getattr(args, "no_plan", False),
            )
        except PlanError as e:
            print(f"REJECTED: {e}", file=sys.stderr)
            return 2
        if resolution.warning:
            print(resolution.warning, file=sys.stderr)
        _attach_plan(prov, links, vocab, resolution.plan_id)
        try:
            path = backlog_add(
                wiki,
                title=args.title,
                content=args.content,
                for_ref=getattr(args, "for", "") or "",
                provenance=prov,
                links=links,
            )
        except (VocabularyViolation, CaptureError) as e:
            print(f"REJECTED: {e}", file=sys.stderr)
            return 2
        print(str(path))
        organizer_mod.maybe_auto_organize(wiki)
        return 0
    if args.backlog_cmd == "list":
        items = list_items(wiki)
        if args.status:
            items = [i for i in items if i["status"] == args.status]
        if args.json:
            print(json.dumps(items, indent=2))
            return 0
        if not items:
            print("no backlog items")
            return 0
        for item in items:
            mark = f"  for={item['for']}" if item["for"] else ""
            print(f"{item['ref']}  {item['status']}{mark}  {item['title']}")
        return 0
    if args.backlog_cmd == "set":
        try:
            set_status(wiki, args.ref, args.state)
        except BacklogError as e:
            print(f"backlog set: {e}", file=sys.stderr)
            return 2
        print(f"{args.ref} -> {args.state}")
        return 0
    print("usage: wiki backlog add|list|set", file=sys.stderr)
    return 2


def _vocab(args) -> int:
    from .vocabulary import STARTER_TBOX, diff_vocabulary, export_skill_md, export_ttl

    if args.vocab_cmd == "export":
        if not args.ttl and not args.skill_md:
            print("vocab export: only --ttl and --skill-md are supported", file=sys.stderr)
            return 2
        vocab = load_vocabulary(STARTER_TBOX if args.starter else None)
        if args.skill_md:
            sys.stdout.write(export_skill_md(vocab))
        else:
            sys.stdout.write(export_ttl(vocab))
        return 0
    if args.vocab_cmd == "diff":
        d = diff_vocabulary(load_vocabulary(), load_vocabulary(STARTER_TBOX))
        if args.json:
            print(json.dumps(d, indent=2))
            return 0
        if not any(d.values()):
            print("installed vocabulary matches the starter")
            return 0
        for key, values in d.items():
            if values:
                print(f"{key.replace('_', ' ')}: {', '.join(values)}")
        if any(d[k] for k in ("missing_types", "missing_predicates", "missing_axioms", "missing_classes")):
            print("run `wiki migrate vocabulary` to append what is missing")
        elif d["missing_metadata"] or d["description_differs"]:
            print(
                "run `wiki migrate vocabulary --definitions` to take the "
                "starter's classification for the string-form types "
                "(it prints what it will change first)"
            )
        return 0
    print("usage: wiki vocab diff|export --ttl", file=sys.stderr)
    return 2


def _migrate_worker_capacity(args) -> int:
    """Write the commented worker-capacity example (no-op if present)."""
    from . import workers_config

    if args.migration == "worker-capacity":
        existed = workers_config.config_path().exists()
        p = workers_config.write_example()
        print(f"capacity config: {p}" + (" (already present)" if existed else " (example written)"))
        return 0
    raise AssertionError("unreachable")


_PLAN_USAGE = (
    "usage: wiki plan start|status|show|bind|unbind|extend|"
    "active|complete|interrupt|archive [<plan id or page>]"
)

# Verbs that act on one plan: they must be told which plan. start, status and
# unbind legitimately run without a page.
_PLAN_PAGE_VERBS = ("show", "bind", "extend", "active", "complete", "interrupt", "archive")


def _plan_default_ttl() -> str:
    """[plans] default_ttl from wiki.toml, else the built-in 7d."""
    from . import config as config_mod

    try:
        return config_mod.load_config().plans.default_ttl
    except config_mod.ConfigError as e:
        print(f"plan start: ignoring bad wiki.toml ({e}); using {DEFAULT_TTL}", file=sys.stderr)
        return DEFAULT_TTL


def _plan_start(args) -> int:
    if not args.title or not args.content:
        print("plan start: --title and --content are required", file=sys.stderr)
        return 2
    session = args.session or os.environ.get("HERDR_SESSION", "")
    bind = not args.no_bind
    if bind and not session:
        print(
            "plan start: no herdr session to bind; run inside herdr, pass "
            "--session NAME, or pass --no-bind",
            file=sys.stderr,
        )
        return 2
    reg = PlanRegistry(wiki_root())
    vocab = load_vocabulary()
    if "plan" not in vocab.entity_types:
        print("plan start: vocabulary lacks the `plan` type; run `wiki migrate vocabulary`", file=sys.stderr)
        return 2
    ttl = args.ttl or _plan_default_ttl()
    try:
        rec, replaced = reg.start(args.title, session=session, ttl=ttl, replace=args.replace, bind=bind)
    except PlanError as e:
        print(f"plan start: {e}", file=sys.stderr)
        return 2
    prov = resolve_worktree(parse_provenance())
    prov.session = session or prov.session
    prov.plan_id = rec.plan_id
    links = _parse_links(args.link)
    if replaced and "supersedes" in vocab.link_predicates:
        links.append({"predicate": "supersedes", "target": replaced})
    capture = Capture(
        title=f"{rec.plan_id} {args.title}",
        entity_type="plan",
        content=args.content,
        links=links,
        provenance=prov,
        extra={"plan": {"plan_id": rec.plan_id, "session": rec.session, "expires_at": rec.expires_at}},
    )
    try:
        path = CaptureInbox(wiki_root()).write(capture, vocab)
    except VocabularyViolation as e:
        print(f"plan start: {e}", file=sys.stderr)
        return 2
    rec.capture_id = capture.id
    reg._write(rec)
    note = f" (supersedes {replaced})" if replaced else ""
    where = f"bound to session {session!r}" if bind else "not bound to a session"
    print(f"{rec.plan_id}: {args.title}{note}; {where}; expires {rec.expires_at}")
    print(str(path))
    return 0


def _plan_show(args) -> int:
    reg = PlanRegistry(wiki_root())
    rec = reg.get(args.page or "")
    if rec is None:
        print(f"plan show: no such plan: {args.page}", file=sys.stderr)
        return 2
    records = plans_mod.records_for_plan(wiki_root(), rec.plan_id)
    if args.json:
        from dataclasses import asdict

        plan = asdict(rec)
        plan["effective_status"] = rec.effective_status()
        print(json.dumps({"plan": plan, "records": records}, indent=2))
        return 0
    print(f"{rec.plan_id}  {rec.effective_status()}  session={rec.session or '-'}  expires={rec.expires_at}")
    print(f"  {rec.title}")
    if rec.superseded_by:
        print(f"  superseded by {rec.superseded_by}")
    for r in records:
        print(f"  {r['entity_type']:<16} {r['ref']}  {r['title']}")
    if not records:
        print("  (no captures linked part_of this plan yet)")
    return 0


def _plan_status() -> int:
    rows = plans_mod.takeover(wiki_root())
    if not rows:
        print("no active, interrupted or expired plans")
        return 0
    for r in rows:
        tag = r["status"]
        if r["status"] == "interrupted" and r["interrupt_reason"]:
            tag += f" ({r['interrupt_reason']})"
        name = r.get("plan_id") or r["page"]
        extra = ""
        if r.get("plan_id"):
            extra = f"  session={r.get('session') or '-'}  expires={r.get('expires_at')}  {r.get('title', '')}"
        print(f"{name}  {tag}{extra}")
        for t in r["open_tasks"]:
            print(f"  [ ] {t}")
    return 0


def _plan(args) -> int:
    cmd = args.plan_cmd
    if cmd in _PLAN_PAGE_VERBS and not args.page:
        print(f"wiki plan: error: plan {cmd} needs a plan page or id", file=sys.stderr)
        return 2
    reg = PlanRegistry(wiki_root())
    session = getattr(args, "session", None) or os.environ.get("HERDR_SESSION", "")
    try:
        if cmd == "start":
            return _plan_start(args)
        if cmd == "status":
            return _plan_status()
        if cmd == "show":
            return _plan_show(args)
        if cmd == "bind":
            previous = reg.bind(session, args.page or "")
            moved = f" (was {previous})" if previous and previous != args.page else ""
            print(f"session {session!r} -> {args.page}{moved}")
            return 0
        if cmd == "unbind":
            if not session:
                # A session-less unbind used to print "session '' unbound" —
                # a usage error like the other plan verbs instead.
                raise PlanError("no herdr session: run inside herdr or pass --session")
            previous = reg.unbind(session)
            print(f"session {session!r} unbound" + (f" from {previous}" if previous else " (no binding)"))
            return 0
        if cmd == "extend":
            rec = reg.extend(args.page or "", args.by or "3d")
            plans_mod.sync_page_status(wiki_root(), rec)
            print(f"{rec.plan_id}: {rec.status}, expires {rec.expires_at}")
            return 0
    except PlanError as e:
        print(f"plan {cmd}: {e}", file=sys.stderr)
        return 2
    action = cmd
    if action is None:
        print(_PLAN_USAGE, file=sys.stderr)
        return 2
    # The CLI verbs are not the lifecycle states: map each verb to the state
    # plans.set_status() validates against (active, completed, interrupted,
    # archived). Anything else is a real bad value and keeps the error.
    verb_to_state = {
        "active": plans_mod.ACTIVE,
        "complete": plans_mod.COMPLETED,
        "interrupt": plans_mod.INTERRUPTED,
        "archive": plans_mod.ARCHIVED,
    }
    if is_plan_id(args.page or ""):
        status = verb_to_state.get(action, action)
        try:
            rec = reg.set_status(args.page, status, reason=getattr(args, "reason", None))
        except PlanError as e:
            print(f"plan {action}: {e}", file=sys.stderr)
            return 2
        plans_mod.sync_page_status(wiki_root(), rec)
        # the title, not the id: the caller just typed the id, and output is
        # grepped as a whole (the status listing is checked separately)
        print(f"{rec.title}: status={status}")
        return 0
    if action not in ("status",):
        status = verb_to_state.get(action, action)
        try:
            p = plans_mod.set_status(
                args.page,
                status=status,
                wiki_path=wiki_root(),
                reason=getattr(args, "reason", None),
            )
        except plans_mod.PlanError as e:
            print(f"plan {action}: {e}", file=sys.stderr)
            return 2
        print(f"{p.name}: status={status}")
    return 0


def _organize(args=None) -> int:
    if args is not None and getattr(args, "daemon", False):
        interval = getattr(args, "interval", 0) or 0
        if interval > 0:
            return daemon_mod.loop(interval_seconds=interval)
        # No --interval: read the cadence from wiki.toml. mode=interval loops
        # at [organize] interval (schedule with KeepAlive/RunAtLoad - a
        # StartInterval would stack loops); mode=on-capture stays one-shot
        # for the launchd StartInterval use.
        from . import config as config_mod

        try:
            cfg = config_mod.load_config()
        except config_mod.ConfigError as e:
            print(f"organize: ignoring bad wiki.toml ({e}); running one pass", file=sys.stderr)
            return daemon_mod.run_once()
        if cfg.organize.mode == "interval":
            return daemon_mod.loop(
                interval_seconds=config_mod.duration_seconds(cfg.organize.interval)
            )
        return daemon_mod.run_once()
    try:
        result = organize()
    except OrganizerError as e:
        print(f"organize skipped: {e}", file=sys.stderr)
        return 1
    print(f"organized: {len(result.organized)}  rejected: {len(result.rejected)}")
    for src, rel in result.organized:
        print(f"  {src} -> {rel}")
    for src, reason in result.rejected:
        print(f"  rejected {src}: {reason}", file=sys.stderr)
    return 0


def _audit_vocabulary(as_json: bool) -> int:
    from .vocab_audit import vocabulary_audit

    report = vocabulary_audit(wiki_root(), load_vocabulary())
    if as_json:
        print(json.dumps(report, indent=2))
        return 0
    c = report["counts"]
    print(
        f"vocabulary audit (advisory): {report['records_scanned']} records, "
        f"{report['links_scanned']} links, {report['unresolved_targets']} targets outside the wiki"
    )
    print(
        f"  domain {c['domain']}  range {c['range']}  "
        f"unknown predicate {c['unknown_predicate']}  unknown type {c['unknown_type']}"
    )
    for row in report["top_rules"]:
        print(f"  {row['count']:>5}  {row['kind']}: {row['rule']}")
    for f in report["findings"]:
        if f["kind"].startswith("unknown"):
            print(f"  {f['kind']}: {f['record']} {f['detail']}")
    return 0


def _audit(
    as_json: bool,
    stale_days: float,
    repo_dirs: list,
    structural: bool,
    collisions: bool = False,
    col_repo: list | None = None,
) -> int:
    if collisions:
        return _collisions(
            type("C", (), {"json": as_json, "repo": col_repo})()
        )
    if structural:
        report = structural_audit(wiki_root(), stale_days=int(stale_days))
        if as_json:
            print(
                json.dumps(
                    {
                        "orphans": report.orphans,
                        "broken_links": [
                            {"source": s, "target": t} for s, t in report.broken_links
                        ],
                        "unindexed": report.unindexed,
                        "empty_pages": report.empty_pages,
                        "stale_inbox": report.stale_inbox,
                        "total_pages": report.total_pages,
                        "total_inbox": report.total_inbox,
                    },
                    indent=2,
                )
            )
        else:
            print(
                f"structural audit ({report.total_pages} pages, {report.total_inbox} inbox)"
            )
            if report.orphans:
                print(f"\norphans ({report.total_orphans}):")
                for p in report.orphans:
                    print(f"  {p}")
            if report.broken_links:
                print(f"\nbroken links ({report.total_broken_links}):")
                for src, tgt in report.broken_links:
                    print(f"  {src} -> [[{tgt}]]")
            if report.unindexed:
                print(f"\nunindexed ({report.total_unindexed}):")
                for p in report.unindexed:
                    print(f"  {p}")
            if report.empty_pages:
                print(f"\nempty/trivial ({report.total_empty}):")
                for p in report.empty_pages:
                    print(f"  {p}")
            if report.stale_inbox:
                print(f"\nstale inbox records ({report.total_stale}):")
                for p in report.stale_inbox:
                    print(f"  {p}")
            if not any(
                [
                    report.orphans,
                    report.broken_links,
                    report.unindexed,
                    report.empty_pages,
                    report.stale_inbox,
                ]
            ):
                print("no issues found")
        return 0

    # Coordination-graph audit (default)
    report = run_audit(wiki_root(), stale_days=stale_days, extra_repo_dirs=repo_dirs)
    if as_json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        groups = report.by_confidence()
        if not report.findings:
            print(
                f"no stale candidates among {report.pages_scanned} coordination pages"
            )
            return 0
        print(
            f"{len(report.findings)} candidates among {report.pages_scanned} coordination pages"
        )
        for conf in _CONF_ORDER:
            items = groups.get(conf, [])
            if not items:
                continue
            print(f"\n{conf}")
            for f in items:
                print(f"  {f.page}  [{f.check}]")
                print(f"      {f.evidence}")
                if f.related:
                    print(f"      related: {f.related}")
    return 0


def _delete(args) -> int:
    if args.delete_target == "page":
        result = delete_page(page_spec=args.spec)
    elif args.delete_target == "inbox":
        result = delete_inbox(inbox_spec=args.spec)
    else:
        print(f"unknown delete target: {args.delete_target}", file=sys.stderr)
        return 2

    if result.error:
        print(f"ERROR: {result.error}", file=sys.stderr)
        return 1
    if result.deleted_page:
        print(f"deleted page: {result.deleted_page}")
    if result.deleted_inbox:
        print(f"deleted inbox record: {result.deleted_inbox}")
    return 0


def _archive(args) -> int:
    result = ArchiveResult()
    if args.archive_target == "page":
        result = archive_page(page_spec=args.spec)
    elif args.archive_target == "inbox":
        result = archive_inbox(inbox_spec=args.spec)
    else:
        print(f"unknown archive target: {args.archive_target}", file=sys.stderr)
        return 2

    if result.error:
        print(f"ERROR: {result.error}", file=sys.stderr)
        return 1
    if result.archived_page:
        print(f"archived page: {result.archived_page} (restore with: wiki restore {result.archived_page})")
    if result.archived_inbox:
        print(f"archived inbox record: {result.archived_inbox} (restore with: wiki restore {result.archived_inbox})")
    return 0


def _restore(args) -> int:
    result = restore(spec=args.spec)
    if result.error:
        print(f"ERROR: {result.error}", file=sys.stderr)
        return 1
    if result.restored:
        print(f"restored: {result.restored}")
    return 0


def _supersede(page_path: str, by: str, reason) -> int:
    try:
        path = supersede(_resolve_page(page_path), by, reason)
    except LifecycleError as e:
        print(f"supersede: {e}", file=sys.stderr)
        return 2
    print(f"superseded {path}")
    return 0


def _withdraw(page_path: str, reason) -> int:
    try:
        path = withdraw(_resolve_page(page_path), reason)
    except LifecycleError as e:
        print(f"withdraw: {e}", file=sys.stderr)
        return 2
    print(f"withdrew {path}")
    return 0


def _resolve_page(page_path: str) -> Path:
    p = Path(page_path)
    return p if p.is_absolute() else wiki_root() / p


def _extract_wiki(argv: list[str]) -> tuple[str | None, list[str]]:
    """Pull the global ``--wiki <name>`` (or ``--wiki=<name>``) out of argv.

    It is accepted before or after the subcommand for every wiki command, so
    it is taken out before argparse sees the rest.
    """
    name = None
    rest = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--wiki":
            if i + 1 >= len(argv):
                raise WikiSelectionError("--wiki needs a wiki name")
            name = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--wiki="):
            name = arg[len("--wiki="):]
            i += 1
            continue
        rest.append(arg)
        i += 1
    return name, rest


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        wiki_name, argv = _extract_wiki(argv)
    except WikiSelectionError as e:
        print(f"wiki: {e}", file=sys.stderr)
        return 2
    select_wiki(wiki_name)
    if wiki_name is not None:
        # Validate now: an unknown name must fail before any command runs,
        # never silently fall back to another wiki.
        try:
            wiki_root()
        except WikiSelectionError as e:
            print(f"wiki: {e}", file=sys.stderr)
            return 2

    parser = argparse.ArgumentParser(
        prog="haikei-wiki",
        description=__doc__,
        epilog="Every command also accepts --wiki <name> to pick a named wiki "
        "from [wikis.roots] in wiki.toml.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_search = sub.add_parser("search", help="search the wiki (agent-context lookup)")
    p_search.add_argument("query")
    p_search.add_argument("--top-k", type=int, default=10)
    p_search.add_argument(
        "--no-inbox",
        action="store_true",
        help="exclude pending inbox records (by default they are included)",
    )
    p_search.add_argument("--json", action="store_true")
    p_search.add_argument(
        "--mode",
        choices=["hybrid", "lexical", "semantic"],
        default="hybrid",
        help="retrieval mode (default hybrid; degrades to lexical offline; "
        "semantic fails if the configured embedding server is unreachable)",
    )
    p_search.add_argument(
        "--explain",
        action="store_true",
        help="show per-result score breakdown (--json adds a search meta block)",
    )
    p_search.add_argument(
        "--type",
        help="filter by record type (claim, decision, handoff, …)",
    )
    p_search.add_argument(
        "--since",
        help="only records created within a window (24h, 7d) or after a date",
    )
    p_search.add_argument(
        "--repo",
        help="only records mentioning a repo (owner/name or name)",
    )
    p_search.add_argument(
        "--expand",
        type=int,
        default=0,
        metavar="N",
        help="also return nodes within N link-hops of each hit (\"via <predicate>\")",
    )
    p_search.add_argument(
        "--status",
        help="filter by lifecycle status (active, expired, superseded, withdrawn; "
        "inbox records default to pending)",
    )
    p_search.add_argument(
        "--plan",
        metavar="PLAN",
        help="only records part_of the plan: a plan id (P-0001) or plan page ref",
    )

    p_graph = sub.add_parser(
        "graph", help="walk the link graph from a page or inbox record"
    )
    p_graph.add_argument(
        "ref", help="page path/ref as printed by search, or inbox:<id>"
    )
    p_graph.add_argument(
        "--depth", type=int, default=2, help="max link hops (default 2)"
    )
    p_graph.add_argument("--json", action="store_true")

    p_show = sub.add_parser(
        "show",
        help="print a full wiki page or inbox record (agents: use this, not a file tool)",
    )
    p_show.add_argument(
        "spec",
        help="page path as printed by search (wiki/decision/foo.md, decision/foo) "
        "or an inbox id (inbox:<id>)",
    )
    p_show.add_argument("--json", action="store_true", help="structured output")

    p_claim = sub.add_parser(
        "claim", help="register a path-level claim for a PR/branch (issue #10)"
    )
    p_claim.add_argument("--repo", required=True, help="owner/name")
    p_claim.add_argument("--paths", required=True, help="comma-separated globs")
    p_claim.add_argument("--branch", default="")
    p_claim.add_argument("--pr", type=int, default=0)
    p_claim.add_argument("--owner", default="", help="orchestrator/worker id")
    p_claim.add_argument("--expires", default="24h")

    p_release = sub.add_parser("release", help="release a claim id")
    p_release.add_argument("claim_id")

    p_claims = sub.add_parser(
        "claims", help="list active claims and flag overlaps"
    )
    p_claims.add_argument("--repo", default="")
    p_claims.add_argument("--paths", default="")
    p_claims.add_argument("--json", action="store_true")

    p_reserve = sub.add_parser(
        "reserve", help="reserve a shared sequence value (migration, eval-case, ...)"
    )
    p_reserve.add_argument("--repo", required=True)
    p_reserve.add_argument("--kind", required=True)
    p_reserve.add_argument("--value", required=True)
    p_reserve.add_argument("--owner", default="")

    p_stats = sub.add_parser("stats", help="wiki statistics")
    p_stats.add_argument("--json", action="store_true")


    p_inbox = sub.add_parser("inbox", help="list pending capture records")
    p_inbox.add_argument("--json", action="store_true")
    p_cap = sub.add_parser("capture", help="capture a note into the inbox")
    p_cap.add_argument("--title", required=True)
    p_cap.add_argument("--type", required=True, dest="type")
    p_cap.add_argument("--content", required=True)
    p_cap.add_argument("--link", action="append", help="predicate:target (repeatable)")
    p_cap.add_argument("--plan", default=None, help="link this capture part_of a plan id (overrides WIKI_PLAN and the session binding)")
    p_cap.add_argument("--no-plan", action="store_true", help="do not link this capture to any plan")

    p_organize = sub.add_parser(
        "organize", help="reconcile the inbox into the wiki"
    )
    p_organize.add_argument(
        "--daemon",
        action="store_true",
        help="scheduled-runner mode: one locked pass, logged (for launchd)",
    )
    p_organize.add_argument(
        "--interval",
        type=int,
        default=0,
        metavar="SECONDS",
        help="with --daemon: loop forever on this cadence (default 900 via launchd)",
    )

    p_migrate = sub.add_parser(
        "migrate",
        help="opt-in migrations (e.g. add the plan entity type to tbox.toml)",
    )
    p_migrate.add_argument("migration", nargs="?", default="", help="migration name (vocabulary, plan-vocabulary, worker-capacity)")
    p_migrate.add_argument("--yes", action="store_true", help="apply without prompting")
    p_migrate.add_argument(
        "--definitions",
        action="store_true",
        help="vocabulary: take the starter's classification metadata for "
        "types you still have as a plain string (prints what it will change)",
    )

    p_vocab = sub.add_parser("vocab", help="inspect the capture T-box (diff against the starter, export Turtle)")
    p_vocab.add_argument("vocab_cmd", choices=["diff", "export"])
    p_vocab.add_argument("--ttl", action="store_true", help="export: emit an RDFS/OWL Turtle T-box")
    p_vocab.add_argument(
        "--skill-md",
        action="store_true",
        help="export: emit the wiki skill's classification guide (skills worker commits it)",
    )

    p_backlog = sub.add_parser(
        "backlog", help="the backlog entity lifecycle (add, list, set)"
    )
    p_backlog.add_argument("backlog_cmd", choices=["add", "list", "set"])
    p_backlog.add_argument("--title", help="add: item title")
    p_backlog.add_argument("--content", help="add: item body")
    p_backlog.add_argument(
        "--plan", default=None, help="add: link this item part_of a plan id (overrides WIKI_PLAN and the session binding)"
    )
    p_backlog.add_argument("--no-plan", action="store_true", help="add: do not link this item to any plan")
    p_backlog.add_argument(
        "--for", dest="for", default="", metavar="REF",
        help="add: what the item is for (e.g. a plan id)",
    )
    p_backlog.add_argument("--status", help="list: filter by state (open, picked_up, done, dropped)")
    p_backlog.add_argument("--json", action="store_true", help="list: emit JSON")
    p_backlog.add_argument("ref", nargs="?", default="", help="set: inbox:<id> or page path")
    p_backlog.add_argument(
        "state", nargs="?", default="",
        help="set: open, picked_up, done or dropped",
    )
    p_vocab.add_argument("--starter", action="store_true", help="export the shipped starter, not the installed vocabulary")
    p_vocab.add_argument("--json", action="store_true")

    p_plan = sub.add_parser(
        "plan",
        help="plans: start/bind to a herdr session, status, show, expiry and lifecycle",
    )
    p_plan.add_argument(
        "plan_cmd",
        nargs="?",
        default=None,
        choices=[
            "start", "status", "show", "bind", "unbind", "extend",
            "active", "complete", "interrupt", "archive",
        ],
    )
    p_plan.add_argument("page", nargs="?", default=None, help="plan id (P-0042) or legacy plan page name")
    p_plan.add_argument("--reason", default=None, help="interrupt reason")
    p_plan.add_argument("--title", default=None, help="start: plan title")
    p_plan.add_argument("--content", default=None, help="start: plan body (tasks as `- [ ] ...`)")
    p_plan.add_argument("--link", action="append", help="start: extra predicate:target links")
    p_plan.add_argument("--ttl", default=None, help="start: time to live (default from wiki.toml, else 7d)")
    p_plan.add_argument("--replace", action="store_true", help="start: supersede the session's active plan")
    p_plan.add_argument("--session", default=None, help="herdr session to bind (default $HERDR_SESSION)")
    p_plan.add_argument("--no-bind", action="store_true", help="start: create the plan without a session binding")
    p_plan.add_argument("--by", default=None, help="extend: how much longer (e.g. 3d)")
    p_plan.add_argument("--json", action="store_true", help="show: structured output")


    p_audit = sub.add_parser(
        "audit",
        help="read-only: find coordination pages that no longer describe reality",
    )
    p_audit.add_argument("--json", action="store_true")
    p_audit.add_argument(
        "--stale-days",
        type=float,
        default=7,
        help="age threshold for the unresolved-claim check (default 7)",
    )
    p_audit.add_argument(
        "--repo-dir",
        action="append",
        default=[],
        help="extra directory to search for a repo (repeatable)",
    )
    p_audit.add_argument(
        "--collisions",
        action="store_true",
        help="diff open PRs against active claims (overlaps, unclaimed PRs)",
    )
    p_audit.add_argument(
        "--repo",
        dest="col_repo",
        action="append",
        default=[],
        help="with --collisions: restrict to these repos (repeatable)",
    )
    p_audit.add_argument(
        "--vocabulary",
        action="store_true",
        help="advisory T-box check: domain/range mismatches and unknown types or predicates",
    )
    p_audit.add_argument(
        "--structural",
        action="store_true",
        help="run structural audit (orphans, broken links, unindexed, etc.) instead",
    )

    p_del = sub.add_parser("delete", help="delete a wiki page or inbox record")
    p_del.add_argument(
        "delete_target",
        choices=["page", "inbox"],
        help="what to delete: 'page' or 'inbox'",
    )
    p_del.add_argument("spec", help="exact page path or inbox record id")

    p_archive = sub.add_parser(
        "archive",
        help="move a wiki page to wiki/.archive/ or an inbox record to "
        "inbox/archived/ (owner command; logged, reversible — agents "
        "supersede or withdraw instead)",
    )
    p_archive.add_argument(
        "archive_target",
        choices=["page", "inbox"],
        help="what to archive: 'page' or 'inbox'",
    )
    p_archive.add_argument("spec", help="exact page path or inbox record id")

    p_restore = sub.add_parser(
        "restore",
        help="restore an archived page or inbox record to its original "
        "location (owner command)",
    )
    p_restore.add_argument("spec", help="archived page path/stem or inbox record id")

    p_super = sub.add_parser(
        "supersede", help="mark a page superseded by another page/URL"
    )
    p_super.add_argument("page_path")
    p_super.add_argument(
        "--by", required=True, help="page path or URL that supersedes it"
    )
    p_super.add_argument("--reason", help="optional reason")

    p_withdraw = sub.add_parser(
        "withdraw", help="mark a page withdrawn (was wrong when written)"
    )
    p_withdraw.add_argument("page_path")
    p_withdraw.add_argument("--reason", required=True)

    args = parser.parse_args(argv)

    # A command that needs a wiki must stop before it reads or writes
    # anything when wiki.toml is broken and neither --wiki nor WIKI_PATH
    # chose one: the old silent ~/code/wiki fallback saved captures into
    # the wrong wiki and exited 0. --help, vocab and migrate need no wiki.
    if args.cmd not in ("vocab", "migrate"):
        try:
            wiki_root()
        except WikiRootError as e:
            if args.cmd == "organize" and getattr(args, "daemon", False):
                daemon_mod.log_line(f"error: {e}")
            print(f"wiki: {e}", file=sys.stderr)
            return 2

    if args.cmd == "search":
        return _search(
            args.query,
            args.top_k,
            args.json,
            not args.no_inbox,
            mode=args.mode,
            explain=args.explain,
            type_filter=args.type,
            since=args.since,
            repo=args.repo,
            expand=args.expand,
            status_filter=args.status,
            plan=args.plan,
        )
    if args.cmd == "graph":
        return _graph(args)
    if args.cmd == "claim":
        return _claim(args)
    if args.cmd == "reserve":
        return _reserve(args)
    if args.cmd == "release":
        return _release(args.claim_id)
    if args.cmd == "claims":
        return _claims_list(args)
    if args.cmd == "show":
        return _show(args.spec, args.json)
    if args.cmd == "stats":
        return _stats(args.json)
    if args.cmd == "inbox":
        return _inbox(args.json)
    if args.cmd == "capture":
        return _capture(args)
    if args.cmd == "organize":
        return _organize(args)
    if args.cmd == "migrate":
        if args.migration == "worker-capacity":
            return _migrate_worker_capacity(args)
        if args.migration == "vocabulary":
            return _migrate_vocabulary(args)
        if args.migration and args.migration != "plan-vocabulary":
            print(
                "unknown migration: {0} (known: vocabulary, plan-vocabulary, worker-capacity)".format(args.migration),
                file=sys.stderr,
            )
            return 2
        return _migrate(args)
    if args.cmd == "vocab":
        return _vocab(args)
    if args.cmd == "backlog":
        return _backlog(args)
    if args.cmd == "plan":
        return _plan(args)
    if args.cmd == "audit" and getattr(args, "vocabulary", False):
        return _audit_vocabulary(args.json)
    if args.cmd == "audit":
        return _audit(args.json, args.stale_days, args.repo_dir, args.structural, getattr(args, "collisions", False), getattr(args, "col_repo", []))
    if args.cmd == "delete":
        return _delete(args)
    if args.cmd == "archive":
        return _archive(args)
    if args.cmd == "restore":
        return _restore(args)
    if args.cmd == "supersede":
        return _supersede(args.page_path, args.by, args.reason)
    if args.cmd == "withdraw":
        return _withdraw(args.page_path, args.reason)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
