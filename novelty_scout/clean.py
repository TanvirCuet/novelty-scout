"""Stage 3: merge duplicates across sources, link preprints to their published version,
flag retractions, and apply the plan's local relevance rule."""
import hashlib
import re
import unicodedata

from . import plan as planmod
from .sources import pmcid

LIST_FIELDS = ("authors", "venue_names", "issns", "pdf_urls", "sources")
ID_FIELDS = ("doi", "arxiv", "pmid", "pmcid", "openalex", "s2")


def norm_title(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def key_of(rec):
    return hashlib.sha1(norm_title(rec["title"]).encode()).hexdigest()[:10]


def _merge(group):
    pub = [r for r in group if r["venue_type"] != "preprint"]
    base = dict(max(pub or group, key=lambda r: (bool(r["venue"]), len(r["venue_names"]), r["cited_by"])))
    for f in LIST_FIELDS:
        seen = []
        for r in ([base] + group):
            for v in r.get(f) or []:
                if v and v not in seen:
                    seen.append(v)
        base[f] = seen
    base["authors"] = max((r["authors"] for r in group), key=len)
    base["abstract"] = max((r["abstract"] or "" for r in group), key=len)
    base["cited_by"] = max(r["cited_by"] or 0 for r in group)
    base["retracted"] = any(r["retracted"] for r in group)
    for f in ID_FIELDS:
        if not base.get(f):
            base[f] = next((r[f] for r in group if r.get(f)), "")
    if not base.get("year"):
        base["year"] = next((r["year"] for r in group if r.get("year")), None)
    if pub and len(pub) < len(group):
        base["has_preprint"] = True
    # arXiv DOIs (10.48550) are the preprint's; prefer the published DOI if there is one
    if base["doi"].startswith("10.48550"):
        base["doi"] = next((r["doi"] for r in pub if r["doi"] and not r["doi"].startswith("10.48550")), base["doi"])
    base["pmcid"] = pmcid(base.get("pmcid"))
    return base


def dedupe(recs):
    """Union-find over shared DOI / arXiv id / PMID / normalised title."""
    parent = list(range(len(recs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for i, r in enumerate(recs):
        keys = [f"{f}:{r[f].lower()}" for f in ("doi", "arxiv", "pmid") if r.get(f)]
        nt = norm_title(r["title"])
        if len(nt) > 25:
            keys.append("t:" + nt)
        for k in keys:
            if k in seen:
                parent[find(i)] = find(seen[k])
            else:
                seen[k] = i
    groups = {}
    for i in range(len(recs)):
        groups.setdefault(find(i), []).append(recs[i])
    return [_merge(g) for g in groups.values()]


def clean(raw, plan, old=None):
    """raw records -> {key: record}. Keeps earlier screening/download state from `old`."""
    old = old or {}
    cp = planmod.compile_plan(plan)
    out = {}
    for r in dedupe([r for r in raw if r.get("title")]):
        k = key_of(r)
        prev = old.get(k, {})
        for f in ("screen", "pdf", "pdf_by", "pdf_fail", "fulltext", "origin", "first_seen"):
            if f in prev:
                r[f] = prev[f]
        r["key"] = k
        r.setdefault("origin", "search")
        ok, why = planmod.match(cp, r["title"], r["abstract"])
        if r["retracted"]:
            ok, why = False, "retracted"
        y = r.get("year")
        if y and not (plan["year_from"] <= y <= plan["year_to"]):
            ok, why = False, f"outside {plan['year_from']}-{plan['year_to']}"
        if r.get("user_added"):            # your own papers are always kept
            ok, why = True, ""
        r["auto_exclude"] = "" if ok else why
        out[k] = r
    return out
