"""Search adapters. Each returns normalised records (see `blank`).

OpenAlex covers journals + conferences + preprints (main source).
Semantic Scholar adds CS/AI conference coverage. arXiv adds preprints. Europe PMC adds
biomedical/clinical journals and PubMed Central open-access PDFs.
"""
import os
import re
import time
import xml.etree.ElementTree as ET

from .http import HTTPFail, get, get_json

PREPRINT_HOSTS = re.compile(r"arxiv|medrxiv|biorxiv|research ?square|ssrn|preprints\.org|techrxiv|chemrxiv", re.I)


def blank(**kw):
    r = {"title": "", "abstract": "", "year": None, "date": "", "authors": [], "venue": "",
         "venue_names": [], "venue_type": "other", "issns": [], "doi": "", "arxiv": "", "pmid": "",
         "pmcid": "", "openalex": "", "s2": "", "cited_by": 0, "pdf_urls": [], "url": "",
         "retracted": False, "sources": []}
    r.update(kw)
    return r


def _doi(x):
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", (x or "").strip(), flags=re.I).lower()


def pmcid(x):
    """'PMC123', '123' or a PMC URL -> 'PMC123' ('' if none)."""
    m = re.search(r"(?:PMC)?(\d{4,})", str(x or "").rsplit("/", 1)[-1] or str(x or ""), re.I)
    return f"PMC{m.group(1)}" if m and x else ""


def _q(term):
    t = term.strip().strip('"')
    return f'"{t}"' if re.search(r"[\s\-]", t) else t


# ---------------------------------------------------------------- OpenAlex
OA = "https://api.openalex.org/works"
OA_FIELDS = ("id,doi,title,publication_year,publication_date,primary_location,best_oa_location,"
             "locations,authorships,cited_by_count,abstract_inverted_index,type,is_retracted,ids")


def oa_boolean(plan):
    s = " AND ".join("(" + " OR ".join(_q(t) for t in g) + ")" for g in plan["concepts"])
    if plan.get("exclude"):
        s += " NOT (" + " OR ".join(_q(t) for t in plan["exclude"]) + ")"
    return s


def _oa_params():
    k = os.environ.get("OPENALEX_API_KEY")
    return {"api_key": k} if k else {}


def oa_abstract(inv):
    if not inv:
        return ""
    pos = {}
    for w, idx in inv.items():
        for i in idx:
            pos[i] = w
    return " ".join(pos[i] for i in sorted(pos))


def oa_record(w):
    pl = w.get("primary_location") or {}
    src = pl.get("source") or {}
    names, issns, pdfs, arx = [], [], [], ""
    for loc in [pl] + (w.get("locations") or []):
        s = loc.get("source") or {}
        for n in (s.get("display_name"), loc.get("raw_source_name")):
            if n and n not in names:
                names.append(n)
        issns += [i for i in (s.get("issn") or []) if i]
        if loc.get("pdf_url"):
            pdfs.append(loc["pdf_url"])
        m = re.search(r"arxiv\.org/(?:abs|pdf)/([^\sv?#]+)", loc.get("landing_page_url") or "")
        if m:
            arx = m.group(1).rstrip(".pdf")
    best = (w.get("best_oa_location") or {}).get("pdf_url")
    if best:
        pdfs.insert(0, best)
    stype = (src.get("type") or "").lower()
    vname = src.get("display_name") or ""
    if w.get("type") == "preprint" or stype == "repository" or PREPRINT_HOSTS.search(vname):
        vtype = "preprint"
    elif stype == "conference":
        vtype = "conference"
    elif stype == "journal":
        vtype = "journal"
    elif stype in ("book series", "ebook platform"):
        vtype = "proceedings"
    else:
        vtype = "other"
    ids = w.get("ids") or {}
    return blank(
        title=w.get("title") or "", abstract=oa_abstract(w.get("abstract_inverted_index")),
        year=w.get("publication_year"), date=w.get("publication_date") or "",
        authors=[(a.get("author") or {}).get("display_name", "") for a in (w.get("authorships") or [])],
        venue=vname, venue_names=names, venue_type=vtype, issns=sorted(set(issns)),
        doi=_doi(w.get("doi")), arxiv=arx,
        pmid=(ids.get("pmid") or "").rsplit("/", 1)[-1],
        pmcid=pmcid(ids.get("pmcid")),
        openalex=(w.get("id") or "").rsplit("/", 1)[-1], cited_by=w.get("cited_by_count") or 0,
        pdf_urls=list(dict.fromkeys(pdfs)), url=pl.get("landing_page_url") or w.get("doi") or "",
        retracted=bool(w.get("is_retracted")), sources=["openalex"])


def openalex(plan, max_n=1000, log=print, filter_extra=""):
    """Year by year, so recent papers are not crowded out by older, more cited ones."""
    q = f"title_and_abstract.search:{oa_boolean(plan)},is_paratext:false"
    years = list(range(int(plan["year_from"]), int(plan["year_to"]) + 1))
    quota = max(50, max_n // len(years))
    out, total = [], 0
    for y in years:
        got, n = openalex_filter(f"{q},publication_year:{y}{filter_extra}", max_n=quota, log=None, with_count=True)
        out += got
        total += n
    log(f"  openalex: {total} matches (kept up to {quota} per year, most cited first)"
        + ("" if os.environ.get("OPENALEX_API_KEY") else "  [no OPENALEX_API_KEY: shared free budget]"))
    return out


def openalex_filter(flt, max_n=1000, log=print, sort="cited_by_count:desc", with_count=False):
    """Cursor paging needs an API key; without one use page= paging (OpenAlex allows that)."""
    keyed = bool(os.environ.get("OPENALEX_API_KEY"))
    out, cursor, page, count = [], "*", 1, 0
    while len(out) < max_n:
        p = {"filter": flt, "per-page": min(200, max(25, max_n)), "select": OA_FIELDS, "sort": sort}
        p.update({"cursor": cursor} if keyed else {"page": page})
        p.update(_oa_params())
        d = get_json(OA, p)
        res = d.get("results") or []
        if page == 1:
            count = d["meta"].get("count", 0)
            if log:
                log(f"  openalex: {count} matches")
        out += [oa_record(w) for w in res]
        page += 1
        cursor = d["meta"].get("next_cursor")
        if not res or len(out) >= count or (keyed and not cursor) or (not keyed and page * p["per-page"] > 10000):
            break
    out = out[:max_n]
    return (out, count) if with_count else out


# ---------------------------------------------------------------- Semantic Scholar
S2 = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
S2_FIELDS = ("paperId,externalIds,title,abstract,year,publicationDate,venue,publicationVenue,"
             "citationCount,openAccessPdf,authors,publicationTypes")


def s2_boolean(plan):
    s = " + ".join("(" + " | ".join(_q(t) for t in g) + ")" for g in plan["concepts"])
    for t in plan.get("exclude", []):
        s += f" -{_q(t)}"
    return s


def s2_record(p):
    ext = p.get("externalIds") or {}
    pv = p.get("publicationVenue") or {}
    names = [n for n in [p.get("venue"), pv.get("name")] + (pv.get("alternate_names") or []) if n]
    types = p.get("publicationTypes") or []
    vtype = (pv.get("type") or "").lower()
    if not names or PREPRINT_HOSTS.search(" ".join(names[:2])):
        vtype = "preprint" if ext.get("ArXiv") else "other"
    elif vtype not in ("journal", "conference"):
        vtype = "conference" if "Conference" in types else ("journal" if "JournalArticle" in types else "other")
    issns = [i for i in [pv.get("issn")] + (pv.get("alternate_issns") or []) if i]
    oa = (p.get("openAccessPdf") or {}).get("url")
    return blank(
        title=p.get("title") or "", abstract=p.get("abstract") or "", year=p.get("year"),
        date=p.get("publicationDate") or "", authors=[a.get("name", "") for a in (p.get("authors") or [])],
        venue=names[0] if names else "", venue_names=list(dict.fromkeys(names)), venue_type=vtype,
        issns=issns, doi=_doi(ext.get("DOI")), arxiv=ext.get("ArXiv") or "", pmid=str(ext.get("PubMed") or ""),
        pmcid=("PMC" + str(ext["PubMedCentral"])) if ext.get("PubMedCentral") else "",
        s2=p.get("paperId") or "", cited_by=p.get("citationCount") or 0, pdf_urls=[oa] if oa else [],
        url=f"https://www.semanticscholar.org/paper/{p.get('paperId')}", sources=["s2"])


def s2(plan, max_n=1000, log=print):
    hdr = {"x-api-key": os.environ["S2_API_KEY"]} if os.environ.get("S2_API_KEY") else {}
    out, token = [], None
    while len(out) < max_n:
        prm = {"query": s2_boolean(plan), "year": f"{plan['year_from']}-{plan['year_to']}", "fields": S2_FIELDS}
        if token:
            prm["token"] = token
        d = get_json(S2, prm, hdr, retries=5)
        if token is None:
            log(f"  s2: {d.get('total', 0)} matches")
        out += [s2_record(p) for p in d.get("data") or []]
        token = d.get("token")
        if not token:
            break
        time.sleep(1.1)
    return out[:max_n]


# ---------------------------------------------------------------- arXiv
ARX = "https://export.arxiv.org/api/query"
NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}


def arxiv_query(plan):
    def grp(g):
        return "(" + " OR ".join(f"ti:{_q(t)} OR abs:{_q(t)}" for t in g) + ")"
    s = " AND ".join(grp(g) for g in plan["concepts"])
    if plan.get("arxiv_categories"):
        s += " AND (" + " OR ".join(f"cat:{c}" for c in plan["arxiv_categories"]) + ")"
    for t in plan.get("exclude", []):
        s += f" ANDNOT abs:{_q(t)}"
    return s


def arxiv(plan, max_n=500, log=print):
    out, start, q = [], 0, arxiv_query(plan)
    while len(out) < max_n:
        x = get(ARX, {"search_query": q, "start": start, "max_results": 100,
                      "sortBy": "submittedDate", "sortOrder": "descending"})
        root = ET.fromstring(x)
        if start == 0:
            tot = root.find("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
            log(f"  arxiv: {tot.text if tot is not None else '?'} matches")
        entries = root.findall("a:entry", NS)
        if not entries:
            break
        old = False
        for e in entries:
            pub = (e.findtext("a:published", "", NS) or "")[:10]
            y = int(pub[:4]) if pub[:4].isdigit() else None
            if y and y < plan["year_from"]:
                old = True
                continue
            if y and y > plan["year_to"]:
                continue
            aid = re.sub(r"v\d+$", "", (e.findtext("a:id", "", NS) or "").rsplit("/abs/", 1)[-1])
            jref = e.findtext("x:journal_ref", "", NS) or ""
            out.append(blank(
                title=re.sub(r"\s+", " ", e.findtext("a:title", "", NS)).strip(),
                abstract=re.sub(r"\s+", " ", e.findtext("a:summary", "", NS)).strip(), year=y, date=pub,
                authors=[a.findtext("a:name", "", NS) for a in e.findall("a:author", NS)],
                venue=jref or "arXiv", venue_names=[jref] if jref else ["arXiv"], venue_type="preprint",
                doi=_doi(e.findtext("x:doi", "", NS)), arxiv=aid,
                pdf_urls=[f"https://arxiv.org/pdf/{aid}"], url=f"https://arxiv.org/abs/{aid}", sources=["arxiv"]))
        if old or len(entries) < 100:
            break
        start += 100
        time.sleep(3.1)        # arXiv asks for at most one request every 3 seconds
    return out[:max_n]


# ---------------------------------------------------------------- Europe PMC
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def epmc_query(plan):
    def term(t):
        t = _q(t)
        return f"TITLE:{t} OR ABSTRACT:{t}"
    s = " AND ".join("(" + " OR ".join(term(t) for t in g) + ")" for g in plan["concepts"])
    if plan.get("exclude"):
        s += " AND NOT (" + " OR ".join(term(t) for t in plan["exclude"]) + ")"
    return s + f" AND PUB_YEAR:[{plan['year_from']} TO {plan['year_to']}]"


def epmc_record(r):
    j = (r.get("journalInfo") or {}).get("journal") or {}
    ptypes = ((r.get("pubTypeList") or {}).get("pubType")) or []
    pdfs = [u.get("url") for u in ((r.get("fullTextUrlList") or {}).get("fullTextUrl") or [])
            if u.get("documentStyle") == "pdf" and u.get("availabilityCode") in ("OA", "F")]
    pmcid = r.get("pmcid") or ""
    if pmcid and r.get("isOpenAccess") == "Y":
        pdfs.insert(0, f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf")
    pre = r.get("source") == "PPR"
    venue = j.get("title") or ((r.get("bookOrReportDetails") or {}).get("publisher") if pre else "") or ""
    y = r.get("pubYear")
    return blank(
        title=(r.get("title") or "").rstrip("."), abstract=re.sub(r"<[^>]+>", " ", r.get("abstractText") or "").strip(),
        year=int(y) if str(y).isdigit() else None, date=r.get("firstPublicationDate") or "",
        authors=[a.strip() for a in (r.get("authorString") or "").rstrip(".").split(",") if a.strip()],
        venue=venue, venue_names=[n for n in [venue, j.get("isoabbreviation")] if n],
        venue_type="preprint" if pre else "journal",
        issns=[i for i in (j.get("issn"), j.get("essn")) if i], doi=_doi(r.get("doi")),
        pmid=r.get("pmid") or "", pmcid=pmcid, cited_by=r.get("citedByCount") or 0,
        pdf_urls=list(dict.fromkeys(pdfs)),
        url=f"https://europepmc.org/article/{r.get('source')}/{r.get('id')}",
        retracted=any("retract" in t.lower() for t in ptypes), sources=["europepmc"])


def europepmc(plan, max_n=1000, log=print):
    out, cursor, q = [], "*", epmc_query(plan)
    while len(out) < max_n:
        d = get_json(EPMC, {"query": q, "format": "json", "resultType": "core", "pageSize": 500,
                            "cursorMark": cursor, "sort": "CITED desc"})
        if cursor == "*":
            log(f"  europepmc: {d.get('hitCount', 0)} matches")
        res = (d.get("resultList") or {}).get("result") or []
        out += [epmc_record(r) for r in res]
        nxt = d.get("nextCursorMark")
        if not res or not nxt or nxt == cursor:
            break
        cursor = nxt
    return out[:max_n]


REGISTRY = {"openalex": openalex, "s2": s2, "arxiv": arxiv, "europepmc": europepmc}


def harvest(plan, max_n=1000, log=print):
    """Run every source in the plan. A failing source is reported and skipped, never fatal."""
    out, report = [], {}
    for name in plan.get("sources") or list(REGISTRY):
        try:
            recs = REGISTRY[name](plan, max_n=max_n, log=log)
            report[name] = len(recs)
            out += recs
        except (HTTPFail, ET.ParseError, KeyError, ValueError) as e:
            report[name] = f"failed: {e}"
            log(f"  {name}: FAILED ({e}); continuing without it")
    return out, report
