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

Frontier detection: doubling search (1, 2, 4, 8, ...) against
`/ajax/illust/<id>` until a probe returns pixiv's own "not yet issued"
signature (`error: true` with an EMPTY message -- confirmed live, distinct
from a deleted work's non-empty Japanese message), then a binary search
between the last-good and first-not-yet-issued probe for a tighter bound,
plus a safety margin for activity between detection and a real run -- the
same "recent-activity feed as a frontier proxy" shape this warrior's
tieba-items/bowlroll-items siblings use, just implemented as direct
doubling-search probes here since pixiv's own "new illustrations" feed
endpoints kept returning "invalid request" during development (undocumented
required parameters) and a plain existence probe needed no guessing.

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


def detect_frontier(log=print, margin=2_000_000, seed=1, max_doublings=40):
    """Doubling search then binary search for the current illustration id
    ceiling (see module docstring)."""
    lo = seed
    if not illust_exists(lo, log=log):
        # Even the seed doesn't exist -- pixiv is unreachable or ids start
        # higher than expected; report honestly rather than guessing.
        raise RuntimeError("seed id %d does not exist; cannot detect frontier" % lo)
    hi = lo
    for _ in range(max_doublings):
        hi *= 2
        if not illust_exists(hi, log=log):
            break
    else:
        raise RuntimeError("frontier not found after %d doublings from seed %d"
                           % (max_doublings, seed))

    while hi - lo > 1:
        mid = (lo + hi) // 2
        if illust_exists(mid, log=log):
            lo = mid
        else:
            hi = mid

    frontier = lo + margin
    log("detected illustration id frontier: last-confirmed %d (+%d margin) = %d"
       % (lo, margin, frontier))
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
