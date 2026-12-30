"""Scores the reader on FATURA invoices.   eval_invoices.py build|test|fresh|final [invoices per layout]

20 of the 50 layouts were used while building. The other 30 were kept for the final score ("test").
Faults found there were fixed, so "fresh" and then "final" take other invoices from those 30 layouts.
FATURA's subtotal, tax and total are random and don't add up, so the sums rule is left out here.
"""
import json, random, re, sys, zipfile
from pathlib import Path

import checks, reader

BUILD = sorted(random.Random(1).sample(range(1, 51), 20))
P = "invoices_dataset_final/"


def truth(note: dict) -> dict:
    get = lambda k: (note[k].get("text") or "") if isinstance(note.get(k), dict) else ""
    after = lambda s: re.split(r"date\s*:", s, flags=re.I)[-1].strip()
    total = re.sub(r"^.*:", "", get("TOTAL") or get("AMOUNT_DUE")).strip()
    number = re.sub(r"^\s*invoice\s*(number|id|#|no\.?)?\s*[:#]?\s*", "", get("NUMBER"), flags=re.I)
    return {"seller": get("SELLER_NAME").strip(), "invoice_number": number.strip(), "date": after(get("DATE")), "total": total}


def right(field, got, want):
    if field == "total":
        return checks.money(got) is not None and checks.money(got) == checks.money(want)
    if field == "date":
        return checks.parse_date(got)[0] == checks.parse_date(want)[0] is not None
    return checks.squash(got) == checks.squash(want)


def pick(layout, part, each):
    """Invoice numbers for one layout. Each later round leaves out the three per layout that every earlier one used."""
    used = set()
    for n, name in enumerate(["test", "fresh", "final"]):
        left = [i for i in range(200) if i not in used]
        if part in (name, "build"):
            return random.Random(layout + 3000 * n).sample(left, each)
        used |= set(random.Random(layout + 3000 * n).sample(left, 3))


def main(part, each):
    layouts = BUILD if part == "build" else [t for t in range(1, 51) if t not in BUILD]
    z, cache = zipfile.ZipFile("data/FATURA.zip"), Path(f"results/fatura_{part}.jsonl")
    done = {r["id"]: r for r in map(json.loads, cache.read_text().splitlines())} if cache.exists() else {}
    ids = [f"Template{t}_Instance{i}" for t in layouts for i in pick(t, part, each)]
    with cache.open("a") as out:
        for n, i in enumerate(ids):
            if i not in done:
                done[i] = {"id": i, **reader.read(z.read(f"{P}images/{i}.jpg"))}; del done[i]["words"]
                out.write(json.dumps(done[i]) + "\n"); out.flush()
                print(f"\r{n + 1}/{len(ids)}", end="", file=sys.stderr)
    tally = {f: [0, 0] for f in checks.NAMES}
    sure = sure_wrong = asked_needed = asked = 0
    printed = [0, 0]  # only the fields that are on the page
    for i in ids:
        want = truth(json.loads(z.read(f"{P}Annotations/Original_Format/{i}.json")))
        why = [w for w in checks.check(done[i]) if w[0] != "sums"]
        got = done[i]["fields"]
        # nothing in the answer key: right only if the reader also left it empty
        marks = {f: right(f, got[f], w) if w else not got[f] for f, w in want.items() if w or f != "seller"}
        for f, ok in marks.items():
            tally[f][0] += ok; tally[f][1] += 1
            printed[0] += ok and bool(want[f]); printed[1] += bool(want[f])
        wrong = [f"{f}: got {got[f]!r}, want {want[f]!r}" for f, ok in marks.items() if not ok]
        if why:
            asked += 1; asked_needed += bool(wrong) or not all(want.values())
        else:
            sure += 1; sure_wrong += bool(wrong)
        if wrong or (why and "-v" in sys.argv):
            print(f"\n{'ASKED' if why else 'MISSED'} {i} {wrong} {[w[1] for w in why]}", end="")
    a, b = map(sum, zip(*tally.values()))
    result = {"layouts": len(layouts), "invoices": len(ids), "fields_right": a, "fields_scored": b, "printed_right": printed[0], "printed": printed[1],
              "by_field": tally, "saved_without_asking": sure, "saved_with_a_mistake": sure_wrong,
              "asked": asked, "asked_and_needed": asked_needed}
    Path(f"results/fatura_{part}.json").write_text(json.dumps(result, indent=1))
    print("\n" + json.dumps(result), f"\n{100 * a / b:.1f}% of fields right")


if __name__ == "__main__":
    n = [a for a in sys.argv[2:] if a.isdigit()]
    main(sys.argv[1], int(n[0]) if n else 1)
