"""Stage 6: download open-access PDFs, and write papers.csv, library.bib, library.ris,
to_download.md. Downloaded files are only stored, never opened or run."""
import csv
import os
import re
import time
from urllib.parse import urlparse

from .http import HTTPFail, get, get_json
from .sources import pmcid

MAX_PDF = 60_000_000


def _ascii(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def _last(name):
    """Family name from 'Ana Müller', 'Müller A' or 'Müller, Ana'."""
    name = _ascii(name)
    if "," in name:
        name = name.split(",")[0]
    parts = re.sub(r"[^A-Za-z\s\-]", "", name).split()
    if not parts:
        return "anon"
    if len(parts) > 1 and re.fullmatch(r"[A-Z]{1,3}", parts[-1]):    # 'Surname AB' (PubMed style)
        return parts[0].lower()
    return parts[-1].lower()


def filename(r):
    words = re.sub(r"[^a-z0-9\s]", "", _ascii(r["title"]).lower()).split()[:7]
    first = _last(r["authors"][0]) if r.get("authors") else "anon"
    return f"{r.get('year') or 'nd'}_{first}_{'-'.join(words)}_{r['key']}.pdf"


# hosts that answer scripts with a bot check page instead of the PDF; tried last
SLOW_HOSTS = ("pmc.ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov", "doi.org")


def candidate_urls(r):
    urls = []
    pmc = pmcid(r.get("pmcid"))
    if pmc:              # Europe PMC renders every open-access PMC article as a PDF
        urls.append(f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmc}&blobtype=pdf")
    if r.get("arxiv"):
        urls.append(f"https://arxiv.org/pdf/{r['arxiv']}")
    rest = [u for u in r.get("pdf_urls") or [] if "ptpmcrender" not in u]
    urls += [u for u in rest if urlparse(u).netloc not in SLOW_HOSTS]
    urls += [u for u in rest if urlparse(u).netloc in SLOW_HOSTS]
    email = os.environ.get("NOVELTY_SCOUT_EMAIL")     # Unpaywall asks for a contact email; only used if you set it
    if email and r.get("doi"):
        try:
            d = get_json(f"https://api.unpaywall.org/v2/{r['doi']}", {"email": email}, retries=2, timeout=20)
            for loc in d.get("oa_locations") or []:
                if loc.get("url_for_pdf"):
                    urls.append(loc["url_for_pdf"])
        except HTTPFail:
            pass
    return [u for u in dict.fromkeys(urls) if urlparse(u).scheme in ("http", "https")]


def download_one(r, dest):
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / filename(r)
    if path.exists() and path.stat().st_size > 1000:
        return str(path), ""
    errors = []
    for u in candidate_urls(r)[:5]:
        try:
            data, ctype = get(u, binary=True, retries=1, timeout=30, max_bytes=MAX_PDF,
                              headers={"Accept": "application/pdf,*/*;q=0.5"})
        except HTTPFail as e:
            errors.append(f"{urlparse(u).netloc}: {e}")
            continue
        if data[:5] == b"%PDF-":
            path.write_bytes(data)
            return str(path), ""
        errors.append(f"{urlparse(u).netloc}: not a PDF ({ctype.split(';')[0] or 'unknown'})")
        time.sleep(0.5)
    return "", "; ".join(errors) or "no open-access copy found"


EPMC_XML = "https://www.ebi.ac.uk/europepmc/webservices/rest/{}/fullTextXML"


def _jats_text(xml):
    """JATS full text -> plain markdown (title, abstract, section headings, paragraphs)."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)

    def txt(e):
        return re.sub(r"\s+", " ", "".join(e.itertext())).strip()
    out = []
    t = root.find(".//article-title")
    if t is not None:
        out.append("# " + txt(t))
    for ab in root.iter("abstract"):
        out.append("## Abstract\n\n" + "\n\n".join(txt(p) for p in ab.iter("p")))
    body = root.find(".//body")
    if body is not None:
        for sec in body.iter("sec"):
            h = sec.find("title")
            paras = [txt(p) for p in sec.findall("p")]
            if h is not None or paras:
                out.append(("## " + txt(h) + "\n\n" if h is not None else "") + "\n\n".join(paras))
    return "\n\n".join(o for o in out if o.strip()) + "\n"


def fulltext_one(r, dest):
    """Open-access full text from the Europe PMC API (works where the PDF is blocked for scripts)."""
    pmc = pmcid(r.get("pmcid"))
    if not pmc:
        return ""
    dest.mkdir(parents=True, exist_ok=True)
    stem = dest / filename(r)[:-4]
    md = stem.with_suffix(".md")
    if md.exists():
        return str(md)
    try:
        xml = get(EPMC_XML.format(pmc), retries=2, timeout=40)
        if not xml.lstrip().startswith("<?xml") and "<article" not in xml[:2000]:
            return ""
        stem.with_suffix(".xml").write_text(xml, encoding="utf-8")
        md.write_text(_jats_text(xml), encoding="utf-8")
        return str(md)
    except (HTTPFail, Exception):          # malformed XML is data, never fatal
        return ""


def download(records, keys, dest, log=print, fulltext_dest=None):
    ok = ft = 0
    for i, k in enumerate(keys, 1):
        r = records[k]
        path, err = download_one(r, dest)
        if path:
            r["pdf"], r["pdf_by"], ok = path, "auto", ok + 1
            r.pop("pdf_fail", None)
            state = "pdf     "
        else:
            r["pdf_fail"] = err
            state = "no pdf  "
        if fulltext_dest is not None and not path:
            f = fulltext_one(r, fulltext_dest)
            if f:
                r["fulltext"], ft = f, ft + 1
                state = "text    "
        log(f"  [{i}/{len(keys)}] {state}{r['title'][:72]}")
    return ok, ft


# ------------------------------------------------------------------ exports
STATUS_ORDER = ["PDF downloaded", "PDF added by you", "full text only", "not tried yet",
                "open access - get in browser", "paywalled - library or authors"]


def is_oa(r):
    return bool(r.get("pdf_urls") or r.get("pmcid") or r.get("arxiv"))


def status(r):
    """Where this paper stands in your library (one of STATUS_ORDER)."""
    if r.get("pdf") and os.path.exists(r["pdf"]):
        return "PDF added by you" if r.get("pdf_by") == "you" else "PDF downloaded"
    if r.get("fulltext") and os.path.exists(r["fulltext"]):
        return "full text only"
    if "pdf_fail" not in r:
        return "not tried yet"
    return "open access - get in browser" if is_oa(r) else "paywalled - library or authors"


def get_link(r):
    """Best link for downloading it yourself."""
    if is_oa(r):
        for u in r.get("pdf_urls") or []:
            if "ptpmcrender" not in u:
                return u
        if r.get("arxiv"):
            return f"https://arxiv.org/pdf/{r['arxiv']}"
        if r.get("pmcid"):
            return f"https://europepmc.org/article/PMC/{pmcid(r['pmcid'])}"
    return f"https://doi.org/{r['doi']}" if r.get("doi") else r.get("url", "")


CSV_COLS = ["rank", "status", "get_it_here", "file", "score", "tier", "venue", "year", "cited_by",
            "cites_per_year", "title", "authors", "doi", "screen", "screen_reason", "origin", "key"]


def write_csv(rows, path):
    with path.open("w", newline="", encoding="utf-8-sig") as f:     # utf-8-sig: Excel opens it correctly
        w = csv.writer(f)
        w.writerow(CSV_COLS)
        for i, r in enumerate(rows, 1):
            sc = r.get("screen") or {}
            local = r.get("pdf") or r.get("fulltext") or ""
            w.writerow([i, status(r), get_link(r), os.path.basename(local) if os.path.exists(local) else "",
                        r.get("score"), (r.get("tier") or "") + (" (est.)" if r.get("tier_est") else ""), r.get("venue_label") or r.get("venue"), r.get("year"),
                        r.get("cited_by"), r.get("cites_per_year"), r["title"], "; ".join(r.get("authors", [])[:6]),
                        r.get("doi"), sc.get("decision", ""), sc.get("reason", ""), r.get("origin"), r["key"]])


def _bibkey(r, used):
    w = re.sub(r"[^a-z]", "", (_ascii(r["title"]).lower().split() or ["x"])[0])
    k = f"{_last(r['authors'][0]) if r.get('authors') else 'anon'}{r.get('year') or ''}{w}"
    base, n = k, 1
    while k in used:
        n += 1
        k = f"{base}{chr(96 + n)}"
    used.add(k)
    return k


def _bibesc(s):
    return (s or "").replace("{", "").replace("}", "").replace("&", r"\&").replace("%", r"\%")


def write_bib(rows, path):
    used, out = set(), []
    for r in rows:
        typ = "inproceedings" if r.get("tier", "").startswith("CONF") else (
            "misc" if r.get("tier") == "PREPRINT" else "article")
        f = {"title": "{" + _bibesc(r["title"]) + "}", "author": " and ".join(_bibesc(a) for a in r.get("authors", [])),
             "year": str(r.get("year") or "")}
        f["booktitle" if typ == "inproceedings" else "journal"] = _bibesc(r.get("venue") or "")
        if r.get("doi"):
            f["doi"] = r["doi"]
        if r.get("arxiv"):
            f["eprint"], f["archivePrefix"] = r["arxiv"], "arXiv"
        if r.get("url"):
            f["url"] = r["url"]
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in f.items() if v)
        out.append(f"@{typ}{{{_bibkey(r, used)},\n{body}\n}}")
    path.write_text("\n\n".join(out) + "\n", encoding="utf-8")


def write_ris(rows, path):
    out = []
    for r in rows:
        ty = "CONF" if r.get("tier", "").startswith("CONF") else ("UNPB" if r.get("tier") == "PREPRINT" else "JOUR")
        lines = [f"TY  - {ty}", f"TI  - {r['title']}"] + [f"AU  - {a}" for a in r.get("authors", [])]
        lines += [f"PY  - {r.get('year') or ''}", f"T2  - {r.get('venue') or ''}"]
        if r.get("doi"):
            lines.append(f"DO  - {r['doi']}")
        if r.get("abstract"):
            lines.append(f"AB  - {r['abstract']}")
        if r.get("url"):
            lines.append(f"UR  - {r['url']}")
        out.append("\n".join(lines + ["ER  - "]))
    path.write_text("\n\n".join(out) + "\n", encoding="utf-8")


def write_missing(rows, path):
    """to_download.md: what you still need to fetch yourself, best papers first."""
    oa = [r for r in rows if status(r) == "open access - get in browser"]
    closed = [r for r in rows if status(r) == "paywalled - library or authors"]
    text = [r for r in rows if status(r) == "full text only"]

    def line(r):
        return f"- [{r.get('tier')}] {r.get('year')} — {r['title']} — {r.get('venue_label') or r.get('venue')} — {get_link(r)}"
    lines = ["# Papers to download yourself", "",
             "Save each PDF into the project's `inbox/` folder (any name, any order), then run",
             "`novelty-scout import <project>` - it works out which paper each file is.", "",
             f"## Open access - free, the site only blocks scripts ({len(oa)})", ""] + [line(r) for r in oa]
    lines += ["", f"## Paywalled - university library or ask the authors ({len(closed)})", ""] + [line(r) for r in closed]
    lines += ["", f"## Full text already saved as .md, PDF optional ({len(text)})", ""] + [line(r) for r in text]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(oa) + len(closed)
