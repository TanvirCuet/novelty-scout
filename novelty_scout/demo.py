"""Offline demo: the whole pipeline on made-up papers. No network, no keys.

Every paper, journal and DOI here is SYNTHETIC (DOIs use the unassigned prefix 10.0000). The demo shows
what each stage does: duplicates merged, a preprint linked to its published version, a retraction and
off-topic papers dropped, screening, ranking by tier, the status column, and importing a PDF you saved.
"""
import json

from . import clean, inbox, plan as planmod, rank, screen
from .sources import blank

TOPIC = "SYNTHETIC DEMO - deep learning for widget sensing"
# made-up journals with made-up ISSNs and quartiles (stands in for the SCImago list)
DEMO_SJR = {"00000019": {"title": "Journal of Synthetic Sensing", "quartile": "Q1", "sjr": "", "categories": "", "type": "journal"},
            "00000027": {"title": "Synthetic Widget Letters", "quartile": "Q2", "sjr": "", "categories": "", "type": "journal"},
            "00000035": {"title": "Bulletin of Imaginary Devices", "quartile": "Q3", "sjr": "", "categories": "", "type": "journal"}}

J1 = dict(venue="Journal of Synthetic Sensing", venue_names=["Journal of Synthetic Sensing"], venue_type="journal", issns=["0000-0019"])
J2 = dict(venue="Synthetic Widget Letters", venue_names=["Synthetic Widget Letters"], venue_type="journal", issns=["0000-0027"])
J3 = dict(venue="Bulletin of Imaginary Devices", venue_names=["Bulletin of Imaginary Devices"], venue_type="journal", issns=["0000-0035"])
CONF = dict(venue="Proceedings of the International Conference on Computer Vision", venue_type="conference",
            venue_names=["Proceedings of the International Conference on Computer Vision"])
PRE = dict(venue="arXiv", venue_names=["arXiv"], venue_type="preprint")
ABS = "We train a deep learning model for widget sensing on a synthetic dataset and report synthetic results."


def _r(n, title, year, cites, venue, **kw):
    d = dict(title=f"[SYNTHETIC] {title}", year=year, date=f"{year}-06-01", cited_by=cites,
             authors=[f"Demo Author{n}", "Example Coauthor"], doi=f"10.0000/synthdemo.{n:04d}",
             abstract=kw.pop("abstract", ABS), sources=["demo"], url=f"https://example.org/demo/{n}")
    d.update(venue)
    d.update(kw)
    return blank(**d)


def records():
    return [
        _r(1, "Transformer networks for widget sensing", 2025, 120, J1, pdf_urls=["https://example.org/demo/1.pdf"]),
        _r(101, "Transformer Networks for Widget Sensing", 2024, 10, PRE, doi="", arxiv="2401.00001",
           pdf_urls=["https://arxiv.org/pdf/2401.00001"]),                       # preprint of no. 1 -> merged
        _r(2, "A deep learning benchmark for widget sensing", 2026, 40, CONF),
        _r(3, "Lightweight neural network for on-device widget sensing", 2025, 25, J2),
        _r(4, "Self-supervised deep learning for low-cost widget sensing", 2026, 3, PRE, doi="", arxiv="2601.00004",
           pdf_urls=["https://arxiv.org/pdf/2601.00004"]),
        _r(5, "Deep learning widget sensing in noisy factories", 2024, 8, J3),
        _r(6, "Retracted: deep learning widget sensing results", 2023, 30, J1, retracted=True),
        _r(7, "Classical signal processing for widget sensing", 2025, 15, J2,
           abstract="A filter bank for widget sensing without any learning."),       # no deep-learning term
        _r(8, "Deep learning ranks widget toy popularity", 2025, 50, J1,
           abstract="A neural network predicts which widget toy children prefer; widget sensing is not studied."),
        _r(9, "Early deep learning for widget sensing", 2015, 300, J1),                 # outside the years
        _r(10, "A survey of widget sensing companies using deep learning hype", 2025, 12, J2,
           abstract="We interview managers of widget sensing startups about deep learning marketing."),
        _r(11, "Neural network widget sensing", 2026, 0, J3, abstract=""),           # title only
        _r(12, "Federated deep learning for widget sensing across sites", 2025, 60, J1),
    ]


PLAN = {"concepts": [["widget sensing", "widget sensor"], ["deep learning", "neural network", "transformer"]],
        "exclude": ["widget toy"], "year_from": 2021, "year_to": 2026, "synthetic": True,
        "criteria": {"include": ["primary research applying deep learning to widget sensing"],
                     "exclude": ["surveys of companies or markets", "widget toys"]}}

DECISIONS = {"A survey of widget sensing companies using deep learning hype":
             ("exclude", "market survey of companies, not widget sensing research"),
             "Neural network widget sensing": ("maybe", "no abstract; title suggests on topic")}

# a tiny valid PDF, standing in for a paper you downloaded in your browser
MINI_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")


def is_demo(pr):
    return pr.plan_path.exists() and json.loads(pr.plan_path.read_text(encoding="utf-8")).get("synthetic")


def run(pr, export, log=print):
    if pr.exists() and not is_demo(pr):
        raise SystemExit(f"'{pr.name}' is a real project; the demo will not touch it. Use another name: novelty-scout demo --name demo2")
    pr.dir.mkdir(parents=True, exist_ok=True)
    for sub in ("raw", "screen", "inbox", "pdfs"):
        (pr.dir / sub).mkdir(exist_ok=True)
    for old in list((pr.dir / "inbox").glob("*")) + list((pr.dir / "pdfs").glob("*")):
        old.unlink()
    p = dict(planmod.default(TOPIC), **PLAN, sources=["openalex"])
    pr.plan_path.write_text(json.dumps(p, indent=2) + "\n", encoding="utf-8")
    raw = records()
    (pr.dir / "raw" / "search_demo.json").write_text(json.dumps(raw), encoding="utf-8")
    log(f"[1] Query plan: {p['concepts']}, excluding {p['exclude']}")
    log(f"[2] 'Search' found {len(raw)} synthetic records (one is a preprint of another)")

    recs = clean.clean(raw, p)
    rk = rank.Ranker(scimago=DEMO_SJR)
    cp = planmod.compile_plan(p)
    for r in recs.values():
        rk.score(r, planmod.title_hits(cp, r["title"]))
    dropped = {r["title"][12:60]: r["auto_exclude"] for r in recs.values() if r["auto_exclude"]}
    log(f"[3] Clean: {len(raw)} records -> {len(recs)} unique (the preprint was merged into its journal version); "
        "dropped automatically:")
    for t, why in dropped.items():
        log(f"      - {t}...  ({why})")

    files, n = screen.export(recs, pr.screen_dir)
    dec = pr.screen_dir / "batch_01.decisions.jsonl"
    with dec.open("w", encoding="utf-8") as f:
        for line in files[0].read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            d, why = DECISIONS.get(rec["title"].replace("[SYNTHETIC] ", "", 1),
                                   ("include", "deep learning applied to widget sensing"))
            f.write(json.dumps({"key": rec["key"], "decision": d, "reason": why}) + "\n")
    screen.apply(recs, dec, by="demo")
    log(f"[4] Screening: {n} papers reviewed (in real use Claude reads each abstract); 1 excluded, 1 maybe")

    for r in recs.values():                       # no network in the demo: pretend the download step ran
        if not r["auto_exclude"]:
            r["pdf_fail"] = "demo: no downloads"
    target = next(r for r in recs.values() if r["doi"] == "10.0000/synthdemo.0012")
    (pr.dir / "inbox" / "synthdemo.0012 (downloaded in browser).pdf").write_bytes(MINI_PDF)
    pr.save_records(recs)
    m, _, _, _ = inbox.run(pr, recs, log=lambda *_: None)
    pr.save_records(recs)
    log(f"[6b] You saved a PDF as 'synthdemo.0012 (downloaded in browser).pdf' in inbox/ -> import matched {m}: {target['title'][12:70]}")
    log("[5] Ranked (tier from the made-up journal list):")
    rows = sorted((r for r in recs.values() if not r["auto_exclude"] and (r.get("screen") or {}).get("decision") != "exclude"),
                  key=lambda r: -r["score"])
    for i, r in enumerate(rows, 1):
        cut = "" if rank.passes(r, p) else "   <- below the Q2 cut-off, left out of papers.csv"
        log(f"      {i}. {r['score']:>5}  {r['tier']:<8} {r['year']}  {r['title'][12:70]}{cut}")
    export(pr, recs, p)
    log("\nDemo done. Open papers.csv to see the status column. Every paper and DOI here is made up.")
    return recs
