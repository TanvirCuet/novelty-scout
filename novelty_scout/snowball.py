"""Stage 2b: snowballing through OpenAlex - references of, and citations to, the strongest papers.
New papers still have to pass the same plan rule and year window as searched ones."""
from . import sources
from .http import HTTPFail, get_json


def _ids_for(seeds, log):
    ids = [s["openalex"] for s in seeds if s.get("openalex")]
    for s in seeds:
        if not s.get("openalex") and s.get("doi"):
            try:
                w = get_json(f"{sources.OA}/doi:{s['doi']}", {"select": "id", **sources._oa_params()})
                ids.append(w["id"].rsplit("/", 1)[-1])
            except HTTPFail:
                pass
    return list(dict.fromkeys(ids))


def snowball(plan, seeds, per_seed=50, log=print):
    ids = _ids_for(seeds, log)
    if not ids:
        return []
    out = []
    yr = f",from_publication_date:{plan['year_from']}-01-01,to_publication_date:{plan['year_to']}-12-31"
    # backward: what the seeds cite
    refs = []
    for i in range(0, len(ids), 50):
        try:
            d = get_json(sources.OA, {"filter": "openalex_id:" + "|".join(ids[i:i + 50]),
                                      "select": "id,referenced_works", "per-page": 50, **sources._oa_params()})
            for w in d.get("results", []):
                refs += [x.rsplit("/", 1)[-1] for x in w.get("referenced_works") or []]
        except HTTPFail as e:
            log(f"  snowball refs failed: {e}")
    refs = list(dict.fromkeys(refs))
    for i in range(0, len(refs), 50):
        try:
            out += sources.openalex_filter("openalex_id:" + "|".join(refs[i:i + 50]) + yr, max_n=50, log=lambda *_: None)
        except HTTPFail as e:
            log(f"  snowball refs failed: {e}")
    nb = len(out)
    # forward: who cites the seeds
    for wid in ids:
        try:
            out += sources.openalex_filter(f"cites:{wid}" + yr, max_n=per_seed, log=lambda *_: None)
        except HTTPFail as e:
            log(f"  snowball citations of {wid} failed: {e}")
    log(f"  snowball: {len(ids)} seeds -> {nb} references + {len(out) - nb} citing papers (before topic filter)")
    for r in out:
        r["origin"] = "snowball"
        r["sources"] = ["openalex-snowball"]
    return out
