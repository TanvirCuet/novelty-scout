"""The query plan: what the topic means, written once and used by every source.

plan.json
{
  "topic": "dental OPG",
  "angle": "deep learning on panoramic radiographs",      # optional, free text
  "concepts": [                                            # AND between groups, OR inside a group
     ["panoramic radiograph", "orthopantomogram", "orthopantomography", "OPG", "dental panoramic"],
     ["deep learning", "neural network", "convolutional", "transformer", "artificial intelligence"]
  ],
  "exclude": ["osteoprotegerin", "RANKL"],                 # drop papers that mention these
  "year_from": 2021, "year_to": 2026,
  "min_tier": "Q2",                                         # Q1 | Q2 | Q3 | Q4 | any
  "include_preprints": true,
  "sources": ["openalex", "s2", "arxiv", "europepmc"],
  "arxiv_categories": ["cs.CV", "eess.IV"],                 # optional: limit arXiv to these
  "seed_dois": [],                                          # papers you already know are key
  "criteria": {"include": ["primary research on panoramic radiographs"],   # for relevance screening
               "exclude": ["CBCT-only studies", "osteoprotegerin biology"]}
}
"""
import datetime as dt
import json
import re

TIERS = ["Q1", "Q2", "Q3", "Q4", "any"]
ALL_SOURCES = ["openalex", "s2", "arxiv", "europepmc"]


def default(topic):
    y = dt.date.today().year
    return {"topic": topic, "angle": "", "concepts": [[topic]], "exclude": [],
            "year_from": y - 5, "year_to": y, "min_tier": "Q2", "include_preprints": True,
            "sources": list(ALL_SOURCES), "arxiv_categories": [], "seed_dois": [],
            "criteria": {"include": [], "exclude": []}}


def validate(p):
    errs = []
    c = p.get("concepts")
    if not isinstance(c, list) or not c or not all(isinstance(g, list) and g and all(
            isinstance(t, str) and t.strip() for t in g) for g in c):
        errs.append("concepts must be a non-empty list of non-empty lists of terms")
    if p.get("min_tier", "Q2") not in TIERS:
        errs.append(f"min_tier must be one of {TIERS}")
    bad = [s for s in p.get("sources", []) if s not in ALL_SOURCES]
    if bad:
        errs.append(f"unknown sources {bad}; choose from {ALL_SOURCES}")
    if int(p.get("year_from", 0)) > int(p.get("year_to", 9999)):
        errs.append("year_from is after year_to")
    if errs:
        raise SystemExit("plan.json problems:\n  - " + "\n  - ".join(errs))
    return p


def load(path):
    return validate(json.loads(path.read_text(encoding="utf-8")))


# ---- local matching (same rule for every source, so results are comparable) -------------------

def _is_abbrev(term):
    return len(term) <= 6 and term.isupper()


def term_re(term):
    """Word-bounded, hyphen/space tolerant; short ALL-CAPS abbreviations match case-sensitively."""
    t = term.strip().strip('"')
    body = r"[\s\-]+".join(re.escape(w) for w in t.split())
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", 0 if _is_abbrev(t) else re.I)


def compile_plan(p):
    return {"groups": [[term_re(t) for t in g] for g in p["concepts"]],
            "exclude": [(t, term_re(t)) for t in p.get("exclude", [])]}


def match(cp, title, abstract):
    """(ok, reason). Without an abstract only the first concept group must appear in the title."""
    text = f"{title or ''} \n {abstract or ''}"
    for term, rx in cp["exclude"]:
        if rx.search(text):
            return False, f"mentions excluded term '{term}'"
    groups = cp["groups"] if abstract else cp["groups"][:1]
    for i, g in enumerate(groups, 1):
        if not any(rx.search(text) for rx in g):
            return False, f"no term from concept group {i}"
    return True, ""


def title_hits(cp, title):
    return sum(1 for g in cp["groups"] for rx in g if rx.search(title or ""))
