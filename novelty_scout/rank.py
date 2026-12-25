"""Stage 5: venue quality (SCImago quartile for journals, tier list for conferences) and a score.

Score (0-100) = venue (0-45) + citations per year (0-30) + recency (0-15) + topic in title (0-10).
Every part is stored on the record, so the ranking can be explained.
"""
import csv
import datetime as dt
import io
import json
import math
import os
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"
LEVEL = {"Q1": 1, "CONF-A": 1, "Q2": 2, "CONF-B": 2, "Q3": 3, "Q4": 4, "CONF": 4,
         "JOURNAL": 5, "OTHER": 5, "PREPRINT": 6}
VENUE_PTS = {1: 45, 2: 34, 3: 20, 4: 11, 5: 5, 6: 8}
EST_FACTORS = (1.4, 0.85, 0.45)     # x median 2-year citedness -> Q1 / Q2 / Q3 cut-offs (see estimate_quartiles)
MIN_LEVEL = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4, "any": 9}


def scimago_file():
    env = os.environ.get("NOVELTY_SCOUT_SCIMAGO")
    if env:
        return None if env.lower() == "none" else Path(env)
    cands = []
    from .store import home
    for d in (home(), Path.home() / "Downloads"):
        if d.exists():
            cands += list(d.glob("scimago*.csv"))
    return max(cands, key=lambda f: f.stat().st_mtime) if cands else None


def load_scimago(path=None):
    """{ISSN without dash: {"title", "quartile", "sjr", "categories"}}, or {} when no file."""
    path = Path(path) if path else scimago_file()
    if not path or not path.exists():
        return {}
    raw = path.read_bytes().decode("utf-8-sig", errors="replace")
    if raw.lstrip().startswith("<"):
        return {}
    out = {}
    for r in csv.DictReader(io.StringIO(raw), delimiter=";"):
        q = (r.get("SJR Best Quartile") or "").strip()
        info = {"title": r.get("Title", ""), "quartile": q if q in ("Q1", "Q2", "Q3", "Q4") else "",
                "sjr": r.get("SJR", ""), "categories": r.get("Categories", ""), "type": r.get("Type", "")}
        for issn in re.findall(r"[0-9]{7}[0-9Xx]", (r.get("Issn") or "").replace("-", "")):
            out[issn.upper()] = info
    return out


def load_conferences():
    confs = json.loads((DATA / "conferences.json").read_text(encoding="utf-8"))["conferences"]
    from .store import home
    user = home() / "conferences.json"
    if user.exists():
        mine = json.loads(user.read_text(encoding="utf-8")).get("conferences", [])
        names = {c["acronym"].lower() for c in mine}
        confs = mine + [c for c in confs if c["acronym"].lower() not in names]
    rules = []
    for c in confs:
        pats = [r"(?-i:(?<![A-Za-z])" + re.escape(c["acronym"]) + r"(?![A-Za-z]))"]   # acronyms: exact case
        pats += [re.escape(n) for n in c.get("names", [])]
        rules.append((re.compile("|".join(pats), re.I), c["acronym"], c["tier"]))
    return rules


def _issn(i):
    return i.replace("-", "").upper()


def estimate_quartiles(recs, log=print):
    """No SCImago file: estimate journal quartiles from OpenAlex's 2-year mean citedness, *relative to the
    other journals in this search* (so the field's own citation habits set the scale). Returns
    {issn: "Q1".."Q4"}. Results are cached in <home>/.cache/openalex_sources.json."""
    from . import sources
    from .http import HTTPFail, get_json
    from .store import home
    cache_f = home() / ".cache" / "openalex_sources.json"
    cache = json.loads(cache_f.read_text(encoding="utf-8")) if cache_f.exists() else {}
    journals = {}                                   # venue name -> its ISSNs
    for r in recs.values():
        if r.get("venue_type") == "journal" and r.get("issns") and not r.get("auto_exclude"):
            journals.setdefault(r.get("venue") or r["issns"][0], set()).update(_issn(i) for i in r["issns"])
    todo = sorted({i for v in journals.values() for i in v if i not in cache})
    for k in range(0, len(todo), 50):
        part = todo[k:k + 50]
        try:
            d = get_json(sources.OA.replace("/works", "/sources"),
                         {"filter": "issn:" + "|".join(f"{i[:4]}-{i[4:]}" for i in part), "per-page": 100,
                          "select": "issn,summary_stats", **sources._oa_params()})
        except HTTPFail as e:
            log(f"  journal estimate: OpenAlex lookup failed ({e})")
            break
        for src in d.get("results", []):
            v = (src.get("summary_stats") or {}).get("2yr_mean_citedness")
            for i in src.get("issn") or []:
                cache[_issn(i)] = v
        for i in part:
            cache.setdefault(i, None)
    cache_f.parent.mkdir(parents=True, exist_ok=True)
    cache_f.write_text(json.dumps(cache), encoding="utf-8")
    scores = []
    for iss in journals.values():
        vals = [cache.get(i) for i in iss if cache.get(i) is not None]
        if vals:
            scores.append((max(vals), iss))
    if len(scores) < 5:
        return {}
    # Cut-offs scale with this search's median journal, so each field's citation habits set the scale.
    # Factors calibrated against SCImago best quartiles on three fields (dental imaging, graph theory,
    # perovskite solar cells): ~90-95% of papers within one quartile, 7-10% of real Q1/Q2 marked lower.
    med = sorted(x for x, _ in scores)[len(scores) // 2]
    cuts = [f * med for f in EST_FACTORS]
    out = {}
    for x, iss in scores:
        q = "Q1" if x >= cuts[0] else "Q2" if x >= cuts[1] else "Q3" if x >= cuts[2] else "Q4"
        for i in iss:
            out[i] = q
    return out


class Ranker:
    def __init__(self, scimago=None, estimated=None):
        self.sjr = load_scimago() if scimago is None else scimago
        self.est = estimated or {}
        self.conf = load_conferences()
        self.year = dt.date.today().year

    def venue(self, r):
        """(tier, label). Conference list first: proceedings often sit inside book series like LNCS."""
        names = " | ".join(r.get("venue_names") or [r.get("venue", "")])
        if r["venue_type"] in ("conference", "proceedings", "other") or "proceedings" in names.lower() or "conference" in names.lower():
            for rx, acr, tier in self.conf:
                if rx.search(names):
                    return f"CONF-{tier}", acr
        if r["venue_type"] == "preprint":
            return "PREPRINT", (r.get("venue") or "preprint")[:40]
        r["tier_est"] = False
        for i in r.get("issns") or []:
            info = self.sjr.get(_issn(i))
            if info and info["quartile"]:
                return info["quartile"], info["title"]
        for i in r.get("issns") or []:
            if _issn(i) in self.est:
                r["tier_est"] = True
                return self.est[_issn(i)], r.get("venue", "")
        if r["venue_type"] == "conference":
            return "CONF", r.get("venue", "")
        if r["venue_type"] == "journal":
            return "JOURNAL", r.get("venue", "")
        return "OTHER", r.get("venue", "")

    def score(self, r, title_hits=0):
        tier, label = self.venue(r)
        lvl = LEVEL[tier]
        age = max(1, self.year - (r.get("year") or self.year) + 1)
        cpy = (r.get("cited_by") or 0) / age
        s_v = VENUE_PTS[lvl]
        s_c = min(30.0, 12 * math.log10(1 + cpy))
        s_r = max(0.0, 15 - 3 * (age - 1))
        s_t = min(10, 5 * title_hits)
        r.update(tier=tier, level=lvl, venue_label=label, cites_per_year=round(cpy, 1),
                 score=round(s_v + s_c + s_r + s_t, 1),
                 score_parts={"venue": s_v, "citations": round(s_c, 1), "recency": s_r, "title": s_t})
        return r


def passes(r, plan):
    if r["tier"] == "PREPRINT":
        return bool(plan.get("include_preprints", True))
    return r["level"] <= MIN_LEVEL[plan.get("min_tier", "Q2")]
