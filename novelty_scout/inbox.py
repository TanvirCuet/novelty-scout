"""Import PDFs you downloaded yourself.

Put them in <project>/inbox/ with any name, in any order. Each file is matched to a paper by, in order:
  1. the DOI or arXiv id in the file name        (s41598-025-33391-y.pdf, 2301.12345v2.pdf)
  2. the paper's own DOI: PDF metadata (XMP) or page 1 (reference lists are ignored, they cite other papers)
  3. the title on the first pages
A DOI that is not in the project yet is looked up on OpenAlex and added as "added by you".
Matched files are renamed and moved to pdfs/; unmatched files stay in inbox/ and are listed.
Files are only read, never run.
"""
import re
import shutil

from . import clean, sources
from .http import HTTPFail, get_json
from .library import filename

DOI_S = r"10\.\d{4,9}/[^\s\"'<>()\[\]{},;]+"
XMP = re.compile(rb"<x:xmpmeta.*?</x:xmpmeta>", re.S)
ARX = re.compile(r"(?<!\d)(\d{4}\.\d{4,5})(?:v\d+)?(?!\d)")


def _n(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _doi_clean(d):
    return d.rstrip(".").lower()


def read_pdf(path):
    """(metadata title, page-1 text, first-3-pages text, xmp DOIs). Empty strings if pypdf is missing."""
    xmp_dois = []
    try:
        raw = path.read_bytes()
        for blk in XMP.findall(raw[:5_000_000]):
            xmp_dois += [_doi_clean(m) for m in re.findall(DOI_S, blk.decode("utf-8", "ignore"))]
    except OSError:
        pass
    try:
        from pypdf import PdfReader
        rd = PdfReader(str(path))
        title = str((rd.metadata or {}).get("/Title") or "")
        pages = [(rd.pages[i].extract_text() or "") for i in range(min(3, len(rd.pages)))]
        return title, pages[0] if pages else "", " ".join(pages), xmp_dois
    except Exception:                     # no pypdf, or a broken / encrypted PDF
        return "", "", "", xmp_dois


class Matcher:
    def __init__(self, records):
        self.recs = records
        self.by_doi = {r["doi"].lower(): k for k, r in records.items() if r.get("doi")}
        self.by_arx = {r["arxiv"]: k for k, r in records.items() if r.get("arxiv")}
        self.suffix = sorted(((_n(d.split("/", 1)[1]), k) for d, k in self.by_doi.items() if "/" in d),
                             key=lambda x: -len(x[0]))
        self.titles = sorted(((_n(r["title"]), k) for k, r in records.items() if len(_n(r["title"])) > 30),
                             key=lambda x: -len(x[0]))

    def match(self, path):
        """(key or None, how, unknown DOI or '')."""
        stem = _n(path.stem)
        for suf, k in self.suffix:
            if len(suf) >= 8 and suf in stem:
                return k, "DOI in file name", ""
        for a in ARX.findall(path.stem):
            if a in self.by_arx:
                return self.by_arx[a], "arXiv id in file name", ""
        mtitle, page1, first, xmp = read_pdf(path)
        own = xmp + [_doi_clean(d) for d in re.findall(DOI_S, page1)]
        for d in own:
            if d in self.by_doi:
                return self.by_doi[d], "DOI inside the PDF", ""
        nt, nf = _n(mtitle), _n(first)
        for t, k in self.titles:
            if (nt and t == nt) or (nf and t in nf):
                return k, "title inside the PDF", ""
        return None, "", own[0] if own else ""


def lookup_doi(doi):
    try:
        w = get_json(f"{sources.OA}/doi:{doi}", {"select": sources.OA_FIELDS, **sources._oa_params()}, retries=2)
    except HTTPFail:
        return None
    r = sources.oa_record(w)
    r.update(origin="added by you", user_added=True, sources=["you"])
    return r


def run(pr, records, log=print):
    """Returns (matched, added, unmatched names, new raw records)."""
    box = pr.dir / "inbox"
    box.mkdir(parents=True, exist_ok=True)
    files = sorted(f for f in box.iterdir() if f.is_file() and f.suffix.lower() == ".pdf")
    if not files:
        log(f"No PDFs in {box}. Save the papers you download there, then run import again.")
        return 0, 0, [], []
    m = Matcher(records)
    matched, added, unmatched, new_raw = 0, 0, [], []
    for f in files:
        if f.read_bytes()[:5] != b"%PDF-":
            log(f"  skip     {f.name}: not a PDF")
            unmatched.append(f.name)
            continue
        k, how, unknown = m.match(f)
        if not k and unknown:
            r = lookup_doi(unknown)
            if r and r["title"]:
                k = clean.key_of(r)
                r["key"] = k
                records.setdefault(k, r)
                records[k].update(auto_exclude="", screen={"decision": "include", "reason": "added by you", "by": "you"})
                new_raw.append(r)
                how, added = f"new paper, DOI {unknown}", added + 1
        if not k:
            log(f"  no match {f.name}  (left in inbox; rename it to include the DOI, e.g. 10.1186_s12903-024-0001.pdf)")
            unmatched.append(f.name)
            continue
        r = records[k]
        pr.pdfs.mkdir(parents=True, exist_ok=True)
        dest = pr.pdfs / filename(r)
        if r.get("pdf_by") == "auto" and dest.exists():
            log(f"  already  {f.name}: the plugin had downloaded this one; left in inbox")
            unmatched.append(f.name)
            continue
        shutil.move(str(f), str(dest))
        r.update(pdf=str(dest), pdf_by="you")
        r.pop("pdf_fail", None)
        matched += 1
        log(f"  matched  {f.name}  ->  {r['title'][:60]}  [{how}]")
    return matched, added, unmatched, new_raw
