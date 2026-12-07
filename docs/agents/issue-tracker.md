# Issue tracker: Local Markdown

Store tickets and specs as Markdown files in `.scratch/`.

## Conventions

- One feature per directory: `.scratch/<feature-slug>/`
- The spec is `.scratch/<feature-slug>/spec.md`
- Use one file per ticket: `.scratch/<feature-slug>/issues/<NN>-<slug>.md`.
  Start ticket numbers at `01`.
- Put a `Status:` line near the top. Use the
  [status labels](triage-labels.md).
- Add comments at the end under `## Comments`.

## Completion and selection

These rules apply to implementation tickets. Wayfinding uses the separate
lifecycle below.

### Complete an implementation

Set `Status: done` after the agreed implementation scope is complete and
validated. Check the completed criteria and record the changes, validation
results and remaining evidence limits in `## Comments`.
Use an optional `Resolution:` field for an outcome summary; `Status:` owns
completion and selection.

Record a deferred acceptance check separately, for example:

```text
Status: done
Resolution: Implemented.
Acceptance: Live Spotify acceptance pending; no live run performed.
```

Use `done` with pending acceptance only if the agreed scope permits delivery
without that acceptance. If acceptance is required to complete the ticket,
keep it open and record the blocker. Pending evidence is not a success claim.
Track follow-up acceptance as separate work when requested; it does not
automatically reopen implementation or authorize live requests.

Surface a conflicting status rather than repeat completed work.
Completing a child does not close its parent.

### Select implementation work

1. Use the supplied ticket reference. Ask if the reference or scope is unclear.
   If it is already done, report completion before starting any new work.
2. When asked to choose the next ticket, stay within the requested effort.
   Select only `ready-for-agent` tickets with no completed resolution or active
   claim and with all prerequisites complete. Choose the lowest ticket number.
3. Check dependency scope: `done` satisfies an implementation dependency.
   A `wontfix` ticket does not satisfy a dependency unless the dependent
   requirement is explicitly waived. Pending acceptance blocks a dependency
   that requires that evidence, even when its implementation is done.
4. If no ticket is eligible, report that result and any blockers. Keep
   `done`, `wontfix`, human work and tickets awaiting triage or information out
   of the automatic implementation queue.

## When a skill says "publish to the issue tracker"

Create the file under `.scratch/<feature-slug>/`. Create the directory if needed.

## When a skill says "fetch the relevant ticket"

Read the file at the supplied path or find the supplied ticket number.

## Wayfinding operations

For `/wayfinder`, use one map file and one file per child ticket.

- **Map**: Use `.scratch/<effort>/map.md` with Notes, Decisions-so-far and Fog.
- **Child ticket**: Use `.scratch/<effort>/issues/NN-<slug>.md`.
  Start at `01`. Put the question in the body.
  Set `Type:` to `research`, `prototype`, `grilling` or `task`.
  Set `Status:` to `claimed` or `resolved`.
- **Dependencies**: Add `Blocked by: NN, NN` near the top.
  Start a ticket only after all listed tickets are resolved.
- **Next ticket**: Select the lowest open number with no blocker or claim.
- **Claim**: Set `Status: claimed` and save before work.
- **Resolve**: Add `## Answer`, then set `Status: resolved`.
  Add a short answer and a ticket link to Decisions-so-far in the map.
