"""Scores the total on photos of real receipts (CORD).   eval_receipts.py build|test

The first 20 were used while building, the other 80 only for the final score.
Shop names are blurred in this set, so only the total is scored and a missing seller is ignored.
"""
import json, sys
from pathlib import Path

import pyarrow.parquet as pq

import checks, reader


def main(part):
    rows = pq.read_table("data/cord_test.parquet").to_pylist()
    ids = range(20) if part == "build" else range(20, 100)
    cache = Path(f"results/cord_{part}.jsonl")
    done = {r["id"]: r for r in map(json.loads, cache.read_text().splitlines())} if cache.exists() else {}
    c = dict.fromkeys(["receipts", "total_right", "saved_without_asking", "saved_with_a_mistake", "asked", "asked_and_needed"], 0)
    with cache.open("a") as out:
        for i in ids:
            if i not in done:
                done[i] = {"id": i, **reader.read(rows[i]["image"]["bytes"])}
                out.write(json.dumps(done[i]) + "\n"); out.flush()
                print(f"\r{i}", end="", file=sys.stderr)
            t = json.loads(rows[i]["ground_truth"])["gt_parse"].get("total", {})
            t = t[0] if isinstance(t, list) else t
            want = t.get("total_price") or ""
            want = want[-1] if isinstance(want, list) else want
            if not want:
                continue  # no total in the answer key
            why = [w for w in checks.check(done[i]) if w[0] in ("total", "sums", "kind")]
            got = done[i]["fields"]["total"]
            ok = checks.money(got) is not None and checks.money(got) == checks.money(want)
            c["receipts"] += 1; c["total_right"] += ok
            c["asked" if why else "saved_without_asking"] += 1
            c["asked_and_needed" if why else "saved_with_a_mistake"] += not ok
            if not ok or (why and "-v" in sys.argv):
                f = done[i]["fields"]
                print(f"{'ASKED' if why else 'MISSED'} {i} got {got!r} want {want!r} sub {f['subtotal']!r} disc {f['discount']!r} tax {f['tax']!r}", [w[1] for w in why])
    Path(f"results/cord_{part}.json").write_text(json.dumps(c, indent=1))
    print(json.dumps(c), f"{100 * c['total_right'] / c['receipts']:.1f}% of totals right")


if __name__ == "__main__":
    main(sys.argv[1])
