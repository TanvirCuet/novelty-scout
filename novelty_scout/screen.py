"""Stage 4: relevance screening by Claude (or you).

export -> screen/batch_NN.jsonl, one line per paper {key, title, year, venue, abstract}
Claude writes decisions as jsonl: {"key": "...", "decision": "include|exclude|maybe", "reason": "..."}
apply  -> stores the decisions on the records.
"""
import json

DECISIONS = ("include", "exclude", "maybe")


def pending(records):
    return [r for r in records.values() if not r.get("auto_exclude") and "screen" not in r]


def export(records, out_dir, batch=40, top=None):
    todo = sorted(pending(records), key=lambda r: -r.get("score", 0))
    if top:
        todo = todo[:top]
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("batch_*.jsonl"):
        f.unlink()
    files = []
    for i in range(0, len(todo), batch):
        f = out_dir / f"batch_{i // batch + 1:02d}.jsonl"
        with f.open("w", encoding="utf-8") as fh:
            for r in todo[i:i + batch]:
                fh.write(json.dumps({"key": r["key"], "title": r["title"], "year": r.get("year"),
                                     "venue": r.get("venue", ""), "abstract": (r.get("abstract") or "")[:1500]},
                                    ensure_ascii=False) + "\n")
        files.append(f)
    return files, len(todo)


def apply(records, path, by="claude"):
    n, bad = 0, []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            k, dec = d["key"], d["decision"].lower()
            if dec not in DECISIONS or k not in records:
                raise ValueError
        except (ValueError, KeyError, AttributeError):
            bad.append(i)
            continue
        records[k]["screen"] = {"decision": dec, "reason": d.get("reason", ""), "by": by}
        n += 1
    return n, bad


def status(r):
    if r.get("auto_exclude"):
        return "auto-excluded"
    return (r.get("screen") or {}).get("decision", "unscreened")
