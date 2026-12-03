#!/usr/bin/env python3
"""pixiv_ugoira_items.py - the seeder half of a two-stage ArchiveTeam
project.

`pixiv-ugoira-grab`'s `pipeline.py` is stage two: it consumes
`illust:<id>` items a tracker hands it. This is stage one.

Discovery vector: pixiv illustration ids are a flat, global, sequential
integer space (confirmed live: `/ajax/illust/<id>` answers real content
for ids immediately below the current frontier and empty-message errors
immediately above it -- see `detect_frontier`). Ugoira are not a separate
id space -- they're regular illustrations with `illustType == 2`, mixed
in among every other illustration id -- so there is no way to seed only
the ugoira ones without checking each id; this seeder deliberately does
NOT do that per-id check (an ajax call per id here would double the real
work `pixiv-ugoira-grab` already has to do per id), it just emits every
id in range and lets the grab pipeline record the (very common, entirely
expected, non-failure) `not_ugoira` outcome for the ones that aren't.

Frontier detection: a coarse-step scan followed by a run-confirmed binary
search against `/ajax/illust/<id>`, using pixiv's own "not yet issued"
signature (`error: true` with an EMPTY message -- confirmed live, distinct
from a deleted work's non-empty Japanese message). A plain single-probe
binary search (this script's first version) is NOT reliable here: id
existence has real, scattered gaps (deleted/cancelled works) wide enough
to fool it into stopping at a gap instead of the true frontier -- the
exact bug found live in this project's pixiv-novel-items sibling (a gap
at id 230 and another spanning 1,000,000-1,000,005, while surrounding ids
existed fine) and fixed the same way here before it could cause the same
wrong answer for illustration ids: `_exists_confirmed` only treats a
position as "past the frontier" once an entire RUN of consecutive ids
(default 30) all come back not-yet-issued. A coarse step scan first
narrows to the 5-million-wide window containing the true transition, then
the run-confirmed binary search narrows further, before the usual safety
margin is added on top.

Examples:
  python3 pixiv_ugoira_items.py --survey
  python3 pixiv_ugoira_items.py --out items.txt --state state.json --limit 5000
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 pixiv-ugoira-items/0.1")
ILLUST_URL_FMT = "https://www.pixiv.net/ajax/illust/%d"


def fetch(url, retries=4, log=print):
    last_exc = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, "Referer": "https://www.pixiv.net/"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except Exception as exc:
            last_exc = exc
            log("retrying %s after %s" % (url, exc))
            time.sleep(2.0 * (attempt + 1))
    raise last_exc


def illust_exists(illust_id, log=print):
    """True if pixiv currently has SOME response for this id (exists or was
    deleted -- either way the id has been issued), False only for the
    "never issued yet" signature (`error: true`, empty `message`)."""
    status, body = fetch(ILLUST_URL_FMT % illust_id, log=log)
    if status != 200:
        return False
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return False
    if not data.get("error"):
        return True
    return bool(data.get("message"))   # non-empty message -> deleted, still issued


def _exists_confirmed(exists_fn, start_id, run, log=print):
    """True if ANY id in [start_id, start_id+run) exists -- the id space
    around here is still "issued", a local gap notwithstanding. False only
    if the ENTIRE run comes back not-yet-issued, treated as genuinely past
    the frontier. See module docstring for why a single-probe check isn't
    reliable here."""
    return any(exists_fn(start_id + i, log=log) for i in range(run))


def detect_frontier(log=print, margin=2_000_000, seed=1,
                    coarse_step=5_000_000, max_coarse_steps=200,
                    confirm_run=30):
    """Coarse step scan, then a run-confirmed binary search within the
    5-million-wide window that scan finds, for the current illustration id
    ceiling (see module docstring)."""
    if not illust_exists(seed, log=log):
        # Even the seed doesn't exist -- pixiv is unreachable or ids start
        # higher than expected; report honestly rather than guessing.
        raise RuntimeError("seed id %d does not exist; cannot detect frontier" % seed)
    lo = seed
    hi = None
    pos = seed
    for _ in range(max_coarse_steps):
        pos += coarse_step
        if _exists_confirmed(illust_exists, pos, confirm_run, log=log):
            lo = pos
        else:
            hi = pos
            break
    else:
        raise RuntimeError("frontier not found after %d coarse steps of %d "
                           "from seed %d" % (max_coarse_steps, coarse_step, seed))

    while hi - lo > confirm_run:
        mid = (lo + hi) // 2
        if _exists_confirmed(illust_exists, mid, confirm_run, log=log):
            lo = mid
        else:
            hi = mid

    frontier = lo + margin
    log("detected illustration id frontier: last-confirmed-active-window %d "
       "(+%d margin) = %d" % (lo, margin, frontier))
    return frontier


def load_state(path):
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    else:
        state = {}
    state.setdefault("last_id", 0)
    return state


def save_state(path, state):
    if not path:
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="append illust:<id> lines here")
    ap.add_argument("--state", help="JSON file tracking the last id seeded, "
                    "so a re-run continues instead of starting over")
    ap.add_argument("--start", type=int, help="first id (default: resume "
                    "from --state, or 1)")
    ap.add_argument("--end", type=int, help="last id, inclusive (default: "
                    "auto-detect the current frontier)")
    ap.add_argument("--limit", type=int, default=10000,
                    help="stop after this many ids (default: 10000)")
    ap.add_argument("--order", choices=["index", "shuffle"], default="index")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--survey", action="store_true",
                    help="report the detected frontier and a live ugoira "
                    "density sample, write nothing")
    ap.add_argument("--survey-sample-size", type=int, default=30)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    log = (lambda *a: None) if args.quiet else (lambda m: print(m, file=sys.stderr))

    state = load_state(args.state)
    start = args.start if args.start is not None else state["last_id"] + 1
    end = args.end if args.end is not None else detect_frontier(log=log)

    if args.survey:
        rng = random.Random(0)
        sample = rng.sample(range(1, end), min(args.survey_sample_size, end - 1))
        ugoira = 0
        existing = 0
        for iid in sample:
            status, body = fetch(ILLUST_URL_FMT % iid, log=log)
            try:
                data = json.loads(body.decode("utf-8", "replace"))
            except ValueError:
                data = {"error": True}
            if not data.get("error"):
                existing += 1
                if (data.get("body") or {}).get("illustType") == 2:
                    ugoira += 1
            time.sleep(0.2)
        print("id range [1, %d]: %d/%d sampled exist, %d of those are ugoira "
              "(%.2f%% of all ids)"
              % (end, existing, len(sample), ugoira, 100 * ugoira / len(sample)))
        return 0

    ids = list(range(start, end + 1))
    if args.order == "shuffle":
        random.Random(args.seed).shuffle(ids)
    ids = ids[:args.limit]

    if not ids:
        log("nothing to seed: id range [%d, %d] is empty" % (start, end))
        return 0

    if args.out:
        with open(args.out, "a", encoding="utf-8") as fh:
            for i in ids:
                fh.write("illust:%d\n" % i)
    else:
        for i in ids:
            print("illust:%d" % i)

    if args.order == "index":
        state["last_id"] = max(ids)
        save_state(args.state, state)

    log("seeded %d id(s): illust:%d .. illust:%d"
       % (len(ids), min(ids), max(ids)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
