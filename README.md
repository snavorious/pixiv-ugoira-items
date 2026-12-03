# pixiv-ugoira-items

The seeder half of a two-stage ArchiveTeam-style project for pixiv
ugoira. [`pixiv-ugoira-grab`](https://github.com/kanuvutiq/pixiv-ugoira-grab)'s
`pipeline.py` is stage two: it consumes `illust:<id>` items a tracker
hands it. This is stage one.

## Discovery vector

pixiv illustration ids are a flat, sequential integer space -- confirmed
live via `/ajax/illust/<id>`, which answers real content for ids up to
the current frontier and pixiv's own "not yet issued" signature (an
`error: true` response with an EMPTY `message`, confirmed distinct from a
deleted work's populated message) immediately above it.

Ugoira are **not** a separate id space -- they're regular illustrations
with `illustType == 2`, mixed in among every other id. This seeder
deliberately does not check each id's type before seeding it (that would
mean one `/ajax/illust/<id>` call here PLUS the grab pipeline's own,
doubling the real request cost for every id); it just emits every id in
range and lets `pixiv-ugoira-grab` record the common, entirely expected,
non-failure `not_ugoira` outcome for the ones that aren't.

Frontier detection is a coarse step scan (5-million-wide steps) followed
by a run-confirmed binary search against `/ajax/illust/<id>`, plus a
safety margin. A naive single-probe binary search was tried first and
found to converge on the WRONG answer (orders of magnitude too low) --
illustration id existence has real, scattered gaps (deleted/cancelled
works) wide enough to fool it into stopping at a gap instead of the true
frontier; `_exists_confirmed` requires an entire run of consecutive ids
(default 30) to all come back not-yet-issued before accepting that as the
edge. Confirmed live after the fix: detected `152785337` as the current
ceiling on 2026-12-03, consistent with manual spot-checks done during
development.

```
python3 pixiv_ugoira_items.py --survey
python3 pixiv_ugoira_items.py --out items.txt --state state.json --limit 5000
```

`--state` tracks the last sequentially-seeded id, so a re-run continues
from where it left off. `--order shuffle` exists for broad sampling
without committing to a full sequential sweep (does not advance the
resume mark, matching this warrior family's bowlroll-items/tieba-items
convention for the same reason).

## What this is not

A pre-filter for "only ugoira ids" -- see above for why that would cost
more than it saves. Every id in range is seeded; `pixiv-ugoira-grab`
is where the real filtering happens.
