<!-- GENERATED from starter_tbox.toml by `wiki vocab export --skill-md`.
     Do not edit by hand: edit the TOML and regenerate. -->

# Capture classification guide

The capture vocabulary is CLOSED: a capture whose entity type or link
predicate is not listed here is rejected at the write boundary.

## ack

An acknowledgment that a handoff, request, or decision was received.

- Definition: An acknowledgment that a handoff, request, or decision was received.
- Use when: You received a handoff, request, or decision and are confirming receipt.
- Not when: You are the one passing the work on, not confirming receipt: use handoff.
- Example: received the handoff, picking up task 3
- Example: acknowledged the merge policy

## backlog

What someone should do later: heavier than a todo line, lighter than a plan.

- Definition: What someone should do later.
- Use when: Something must be done eventually but not now, and it should survive the session.
- Not when: You are recording a choice already made: use decision.
- Example: wire the deploy hook once the contract settles
- Example: audit stale locks after the next release

## blocker

A blocking issue that stalls the dependent task until resolved.

- Definition: A blocking issue that stalls the dependent task until it is resolved.
- Use when: Work is stalled now and whoever owns the dependency needs to see it.
- Not when: The task is merely waiting to be picked up, nothing is stalled: use backlog.
- Example: the deploy is stalled until the credential rotates
- Example: CI is red on the shared runner

## claim

A discrete assertion extracted from a source, conversation, or pane.

- Definition: A discrete assertion extracted from a source, a conversation, or a pane.
- Use when: A single point worth keeping surfaced and should be citable on its own.
- Not when: You are filing the raw document itself: use source.
- Example: the benchmark reports 3x throughput on Apple silicon
- Example: kei-proxy never sees plaintext credentials

## contract_change

A change to an inter-agent contract, such as the coordination protocol.

- Definition: A change to an inter-agent contract, such as the coordination protocol.
- Use when: A shared rule changed and every agent must adopt the new version.
- Not when: You are recording the decision that caused the change: use decision.
- Example: handoffs now require a plan id
- Example: captures now bind to the herdr session's plan

## contradiction

A recorded conflict between two claims or pages, open until a decision answers it.

- Definition: Two records disagree right now; the conflict stays open until a decision answers it.
- Use when: Two claims or pages conflict and the disagreement must stay visible until it is settled.
- Not when: You have already settled the disagreement: use decision.
- Example: two plans claim the same repo lock
- Example: one page says the API is stable, another says it changed

## decision

What we chose, and why.

- Definition: What we chose, and why.
- Use when: A choice was just made and its context and rationale should outlive the session.
- Not when: You are recording a conflict that still has to be settled: use contradiction.
- Example: we merge the stack bottom-up with squashes
- Example: the plugin id stays herdr.wiki

## entity

A named thing (person, project, tool, concept) worth its own page.

- Definition: A named thing (a person, project, tool, or concept) worth its own page.
- Use when: The same named thing keeps coming up and deserves one canonical page.
- Not when: You are making an assertion about the thing rather than describing the thing: use claim.
- Example: kei-proxy, the governance sidecar
- Example: the L2WS curriculum project

## handoff

A historical record, the minutes of a piece of work: what was done or not done, and why.

- Definition: A historical record, the minutes of a piece of work: what was done or not done, and why.
- Use when: Work finished or stopped and the next agent or session needs the minutes to pick it up.
- Not when: You are recording what someone should do later, not what happened: use backlog.
- Example: the minutes of P-0004: tasks 1-2 done, 3 left, and why we stopped
- Example: graph search is ready for review at 010f314

## plan

How a session will do the work: tasks, owners, status, and recoverable incomplete work.

- Definition: How a session will do the work: tasks, owners, and status.
- Use when: A session (or a longer effort) needs an execution plan others can follow and recover from.
- Not when: You are recording what already happened instead of what will happen: use handoff.
- Example: this session's P-0004 with three tasks and owners
- Example: the organize-v2 rollout plan

## release

A declared release of a resource, lock, or responsibility.

- Definition: A declared release of a resource, lock, or responsibility.
- Use when: Something held (a lock, a claim, a duty) was let go and others may take it.
- Not when: You are recording that work was received rather than let go: use ack.
- Example: the repo lock is free
- Example: the on-call duty moves back to the owner

## source

An immutable raw source document ingested into the wiki (raw/ + a wiki page).

- Definition: The immutable raw document a piece of knowledge came from, ingested into the wiki (raw/ plus its wiki page).
- Use when: A raw artifact arrived that later claims will cite as evidence.
- Not when: You are recording an assertion drawn from the document, not the document itself: use claim.
- Example: the spec PDF dropped into raw/
- Example: the transcript of a recorded design review

## Link predicates

- `about`: This capture is ABOUT the target: the target is its subject (an entity, repo, PR or page it describes). Prefer it over relates_to when one exists.
- `acknowledges`: This capture acknowledges the target handoff, request, or decision.
- `answers`: This capture answers the target request or question.
- `blocks`: This capture blocks the target task until resolved.
- `contradicts`: This claim or page contradicts the target.
- `derived_from`: This capture is derived from the target source/page.
- `part_of`: This capture belongs to the target plan (set automatically from the herdr session's bound plan).
- `relates_to`: A weaker association: the target is related context, not the subject. Use it when no sharper predicate fits.
- `supersedes`: This capture replaces the target, which was true but no longer describes reality. Use it, not contradicts, when a newer decision or plan replaces an older one.
- `supports`: This capture provides evidence supporting the target claim.

