# Changes worth making later

What's left of the architecture review written after the first web app (3 December 2026). It looked for
what got in the way of changes, not at general principles. Its first three items are done: `paths.py` and
`migrate.py`, `Services` passed into `analyse`, and the page's API types generated from `server/schemas.py`.
The rest still holds as of 11 December 2026, checked against the code. None of it is urgent; each says
what it would make easier. The full review is in the git history (`docs/architecture-review.md` at `699b492`).

| # | Change | Size |
|---|---|---|
| 1 | Findings and progress as data, not wording | M |
| 2 | Split `Plan` into the analysis and your decisions | L |
| 3 | Split `app.py` | S |
| 4 | Steps and statuses from one place | S |
| 5 | One store per rip on the page | M |
| 6 | Previews: the latest request wins, and URLs name their content | S |
| 7 | Progress stream: resume instead of replay | S |

Suggested order: 1 → 2 → 5. The others can wait until they're felt.

## 1. Findings and progress as data, not wording

**Now.** Things to check carry a `Check` (kind and track), but are still keyed and dismissed by their text:
`Plan.dismiss(text)`, and `Report.checks` maps each line to its `Check`. Rewording a warning in `pipeline.py`
leaves old dismissals behind. Progress details are read out of log lines: `plainDetail()` in `JobPage.tsx`
turns "Found on Apple Music: …" into page text with a regular expression, and spots warnings by a leading
`"! "`.

**Change.** Give each finding a stable id (kind plus track or split) and store dismissals by id. Give
`Event` a `data` dict, for example `{"source": "apple", "count": 4}`, so the page writes its own wording.
The CLI keeps printing `text`.

**Pays off.** Wording can change freely, and findings can be counted and tested.

## 2. Split `Plan` into the analysis and your decisions

**Now.** `Plan` holds three kinds of thing: the expensive results of analysis, which never change (levels,
split candidates, preview matches, releases); what you decided (options, moved splits, tags, dismissals,
cleanup); and what follows from those (`segments`, `stages`, `gap`, `report.chain`, notes, `result`). Each
editing method (`move_split`, `set_cleanup`, `set_tags`) has to remember which derived parts to work out
again, and in what order. `report.cleanup_notes` exists because cleanup notes once piled up in
`report.notes` on every settings change: that fixed the symptom, not the design. Undo is worked out on the
page (`usePlanEdits` in `Review.tsx` computes the reverse of each edit), and is lost on a reload.

**Change.**

```
Analysis   (immutable, saved once)       → levels, candidates, matches, releases, findings
Decisions  (small JSON, versioned)       → split times, tags, cleanup, loudness, dismissed ids
derive(analysis, decisions) → Render     → segments, stages, gap, gains, chain, file names
```

`derive` is a pure function. Editing replaces `Decisions` and nothing else, so derived state can't go
stale. Keep each `Decisions` as a numbered revision in the rip's folder, so undo and redo live on the server
and survive a reload. A `PATCH` can carry `If-Match: <revision>`, so two windows can't overwrite each other
unnoticed.

**Pays off.** Server-side undo; preview cache keys straight from the decisions; small migrations; "apply
these settings to every rip from this session" becomes copying fields. **Cost:** touches `plan.py`,
`pipeline.py`, `preview.py`, the edit endpoint and `Review.tsx`. Do it after item 1.

## 3. Split `app.py`

**Now.** `server/app.py` is 1,076 lines. Its 51 endpoints are closures inside `create_app`, sharing the
variables it captures, beside `PreviewCache` and the presentation code (`summarise`, `split_info`,
`plain_cleanup`, `listening_spots`), which can only be tested through HTTP.

**Change.** Routers by area (inbox, jobs, review, record, settings, page), state shared through an
`AppContext` dependency, and the plan-to-page translation in a `views.py` of plain functions with unit tests.

## 4. Steps and statuses from one place

**Now.** Step names are in the `log(..., step=...)` calls in `pipeline.py`, in `jobs.STEPS`, and in
`STEP_LABELS` in `JobPage.tsx`. `steps()` in `JobPage.tsx` works out again which steps will run. The allowed
status changes are scattered across `edit`, `render`, `retry` and `cancel` in `jobs.py`.

**Change.** The job carries its planned steps, `[{id, label}]`, worked out by the server when it's queued;
the page just draws them. Write the allowed status changes down as a table in `jobs.py`.

## 5. One store per rip on the page

**Now.** `Review.tsx` is 1,212 lines and holds the edit queue, saving state, the nudge debounce, undo,
shortcuts and layout. `useJob` in `JobPage.tsx` keeps the job, events and plan separately. Reconnecting after
the server comes back remounts the whole page (`key={reconnects}` in `main.tsx`), which also resets the zoom.

**Change.** A `useRip(id)` store on `useSyncExternalStore`, like `player.ts`, owning the job, events, plan,
peaks, the stream, edits and undo (which moves to the server with item 2). Components become views of it, and
reconnecting refreshes the store instead of remounting.

## 6. Previews: the latest request wins, and URLs name their content

**Now.** Each Play, variant switch or settings change starts a new preview, and one it replaces keeps
running. The server caches by a hash of the stages and gain, and the page adds its own `v=` key to the audio
URL (`api.ts`): two keys for the same thing.

**Change.** `POST /preview` returns an immutable `/previews/<hash>.wav`, cacheable for ever, and a newer
request for the same rip cancels the older one (`events.Cancelled` already supports it).

## 7. Progress stream: resume instead of replay

**Now.** Each stream polls `events.jsonl` every 0.3 s and starts from the beginning on every connection; the
page clears its list when it reconnects to cope. Fine for one person, wasteful for a long rip.

**Change.** Send `id:` lines and resume from `Last-Event-ID`. Wake the stream with a `threading.Condition`
when the worker writes, instead of polling.

## Worth keeping as it is

- `analyse` and `render` around a saved plan.
- One worker thread, and a folder per rip: easy to inspect, they survive restarts, no database.
- `events.emit` using ContextVars, with cancellation that stops the child process.
- `preview.py` processing only the window it's asked for.
