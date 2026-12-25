"""novelty-scout: find, rank and collect the research papers on any topic.

  novelty-scout init     <project> "<topic>"            create the project and a plan.json to edit
  novelty-scout plan     <project>                       check plan.json and show each source's query
  novelty-scout harvest  <project> [--max 1000]          stage 2: search every source, clean, rank
  novelty-scout snowball <project> [--seeds 15]          stage 2b: references + citations of the best papers
  novelty-scout screen   <project> export [--top 300] | apply <file.jsonl> | stats
  novelty-scout rank     <project> [--show 25]           stage 5: re-rank and print the table
  novelty-scout download <project> [--top 40]            stage 6: open-access PDFs + exports
  novelty-scout import   <project>                       stage 6b: PDFs you saved in <project>/inbox/ (any name)
  novelty-scout zotero   <project> [--collection NAME] [--top N] [--yes]   send papers to Zotero (dry run without --yes)
  novelty-scout export   <project>                       papers.csv, library.bib, library.ris, to_download.md
  (papers.csv is rewritten after every step: status per paper + a link to get it yourself)
  novelty-scout status   <project>                       counts for every stage
  novelty-scout list                                     all projects
  novelty-scout demo     [--name demo]                   offline demo of the whole pipeline on synthetic papers
  novelty-scout settings [--open]                        file for optional keys (Zotero, OpenAlex...) - no shell editing
  novelty-scout doctor                                   check the setup (Python, keys, SCImago file, APIs)
"""
import argparse
import collections
import json
import sys

from . import __version__, clean, demo, inbox, library, settings, zotero, plan as planmod, rank, screen, snowball, sources
from .store import Project, home


def _p(*a):
    print(*a, flush=True)


def _raw(pr):
    out = []
    for f in sorted((pr.dir / "raw").glob("*.json")):
        out += json.loads(f.read_text(encoding="utf-8"))
    return out


def _rebuild(pr, plan):
    """Raw harvest -> cleaned, ranked records (screening and download state kept)."""
    recs = clean.clean(_raw(pr), plan, pr.records())
    rk = rank.Ranker(scimago=demo.DEMO_SJR if plan.get("synthetic") else None)
    if not rk.sjr:
        rk.est = rank.estimate_quartiles(recs, log=_p)
    cp = planmod.compile_plan(plan)
    for r in recs.values():
        rk.score(r, planmod.title_hits(cp, r["title"]))
    pr.save_records(recs)
    return recs, rk


def selected(recs, plan, all_unscreened=False):
    """Relevant, good enough venue, not excluded at screening. Best first.
    Once screening has started only screened papers count, unless all_unscreened (used for papers.csv)."""
    screened = any("screen" in r for r in recs.values()) and not all_unscreened
    out = []
    for r in recs.values():
        if r.get("auto_exclude") or not (rank.passes(r, plan) or r.get("user_added")):
            continue
        dec = (r.get("screen") or {}).get("decision")
        if dec == "exclude" or (screened and dec is None):
            continue
        out.append(r)
    return sorted(out, key=lambda r: -r["score"]), screened


def table(rows, n):
    _p(f"{'#':>3}  {'score':>5}  {'tier':<8} {'year':<4} {'cit':>4}  {'venue':<28} title")
    for i, r in enumerate(rows[:n], 1):
        _p(f"{i:>3}  {r['score']:>5}  {r['tier'] + ('*' if r.get('tier_est') else ''):<8} {r.get('year') or '':<4} {r.get('cited_by', 0):>4}  "
           f"{(r.get('venue_label') or '')[:28]:<28} {r['title'][:80]}")
    if any(r.get("tier_est") for r in rows[:n]):
        _p("  * = estimated quartile (no SCImago file): journal's 2-year citation rate vs. the other journals in this search")


def cmd_init(a):
    pr = Project(a.project)
    if pr.exists() and not a.force:
        raise SystemExit(f"{pr.plan_path} exists already (use --force to overwrite).")
    pr.dir.mkdir(parents=True, exist_ok=True)
    pr.plan_path.write_text(json.dumps(planmod.default(a.topic), indent=2) + "\n", encoding="utf-8")
    pr.log(f"init topic={a.topic!r}")
    _p(f"Project folder: {pr.dir}\nEdit {pr.plan_path} (concept groups, exclusions, years), then run: novelty-scout plan {pr.name}")


def cmd_plan(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    _p(f"topic: {p['topic']}   years: {p['year_from']}-{p['year_to']}   min tier: {p['min_tier']}   "
       f"preprints: {p.get('include_preprints', True)}")
    for i, g in enumerate(p["concepts"], 1):
        _p(f"  concept {i} (any of): {', '.join(g)}")
    if p.get("exclude"):
        _p(f"  exclude: {', '.join(p['exclude'])}")
    _p("\nQueries sent to each source:")
    _p(f"  openalex : {sources.oa_boolean(p)}")
    _p(f"  s2       : {sources.s2_boolean(p)}")
    _p(f"  arxiv    : {sources.arxiv_query(p)}")
    _p(f"  europepmc: {sources.epmc_query(p)}")
    sj = rank.scimago_file()
    _p(f"\nSCImago list: {sj if sj else 'NOT FOUND - journals will show as unranked. Download it once from https://www.scimagojr.com/journalrank.php (Download data) into ~/Downloads.'}")


def cmd_harvest(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    if a.sources:
        p["sources"] = a.sources.split(",")
        planmod.validate(p)
    _p(f"Searching {', '.join(p['sources'])} for '{p['topic']}' ({p['year_from']}-{p['year_to']}) ...")
    raw, report = sources.harvest(p, max_n=a.max, log=_p)
    (pr.dir / "raw").mkdir(exist_ok=True)
    for name, n in report.items():
        if isinstance(n, int):          # a failed source keeps its previous results
            mine = [r for r in raw if r["sources"] == [name]]
            (pr.dir / "raw" / f"search_{name}.json").write_text(json.dumps(mine, ensure_ascii=False), encoding="utf-8")
    recs, _ = _rebuild(pr, p)
    pr.log(f"harvest {report} -> {len(recs)} unique")
    _summary(recs, p)
    _export(pr, recs, p)


def cmd_snowball(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    recs = pr.records()
    if not recs:
        raise SystemExit("Run harvest first.")
    seeds, _ = selected(recs, p)
    seeds = [r for r in seeds if r["tier"] != "PREPRINT"][:a.seeds]
    seeds += [{"doi": d.lower()} for d in p.get("seed_dois", [])]
    _p(f"Snowballing from {len(seeds)} seed papers ...")
    new = snowball.snowball(p, seeds, per_seed=a.per_seed, log=_p)
    (pr.dir / "raw").mkdir(exist_ok=True)
    (pr.dir / "raw" / "snowball.json").write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
    before = set(recs)
    recs, _ = _rebuild(pr, p)
    added = [k for k in recs if k not in before and not recs[k]["auto_exclude"]]
    pr.log(f"snowball seeds={len(seeds)} new_relevant={len(added)}")
    _p(f"  {len(added)} new relevant papers that the keyword search had missed.")
    _summary(recs, p)
    _export(pr, recs, p)


def cmd_screen(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    recs = pr.records()
    if a.action == "export":
        files, n = screen.export(recs, pr.screen_dir, batch=a.batch, top=a.top)
        _p(f"{n} papers to screen in {len(files)} batches:")
        for f in files:
            _p(f"  {f}")
        _p("Write decisions to <batch>.decisions.jsonl, one line each:\n"
           '  {"key": "...", "decision": "include|exclude|maybe", "reason": "..."}\n'
           f"then: novelty-scout screen {pr.name} apply <file>")
    elif a.action == "apply":
        from pathlib import Path
        total = 0
        for f in a.files:
            n, bad = screen.apply(recs, Path(f), by=a.by)
            total += n
            if bad:
                _p(f"  {f}: skipped malformed lines {bad}")
        pr.save_records(recs)
        pr.log(f"screen apply {total} decisions")
        _p(f"Applied {total} decisions.")
        _screen_stats(recs)
        _export(pr, recs, p)
    else:
        _screen_stats(recs)


def _screen_stats(recs):
    c = collections.Counter(screen.status(r) for r in recs.values())
    _p("Screening: " + ", ".join(f"{k} {v}" for k, v in sorted(c.items())))


def cmd_rank(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    recs, _ = _rebuild(pr, p)
    rows, screened = selected(recs, p)
    if not screened:
        _p("(not screened yet - showing every paper that matched the plan)")
    table(rows, a.show)
    _summary(recs, p)
    _export(pr, recs, p)


def cmd_download(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    if a.min_tier:
        p["min_tier"] = a.min_tier
    recs = pr.records()
    rows, screened = selected(recs, p)
    if not screened:
        _p("Note: not screened yet, so off-topic papers may be included. Screening first is better.")
    keys = [r["key"] for r in rows[:a.top]]
    _p(f"Downloading open-access PDFs for the top {len(keys)} papers into {pr.pdfs} ...")
    ok, ft = library.download(recs, keys, pr.pdfs, log=_p, fulltext_dest=pr.dir / "fulltext")
    pr.save_records(recs)
    pr.log(f"download top={len(keys)} pdf={ok} fulltext={ft}")
    _p(f"Saved {ok} PDFs and {ft} full texts (Europe PMC) for {len(keys)} papers; "
       f"{len(keys) - ok - ft} have neither (see to_download.md).")
    _export(pr, recs, p)


def _export(pr, recs, p):
    every, _ = selected(recs, p, all_unscreened=True)
    library.write_csv(every, pr.dir / "papers.csv")
    rows, _ = selected(recs, p)
    library.write_bib(rows, pr.dir / "library.bib")
    library.write_ris(rows, pr.dir / "library.ris")
    todo = library.write_missing(rows, pr.dir / "to_download.md")
    for old in ("ranked.csv", "not_open_access.md"):          # names used by v0.1
        if (pr.dir / old).exists():
            (pr.dir / old).unlink()
    c = collections.Counter(library.status(r) for r in every)
    _p(f"\npapers.csv: {len(every)} papers  ->  " + ", ".join(f"{k} {c[k]}" for k in library.STATUS_ORDER if c[k]))
    _p(f"  folder: {pr.dir}   (to_download.md lists the {todo} you can fetch yourself; save them in inbox/)")


def cmd_import(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    recs = pr.records()
    _p(f"Importing PDFs from {pr.dir / 'inbox'} ...")
    matched, added, unmatched, new_raw = inbox.run(pr, recs, log=_p)
    if new_raw:
        raw_f = pr.dir / "raw" / "user_added.json"
        raw_f.parent.mkdir(exist_ok=True)
        old = json.loads(raw_f.read_text(encoding="utf-8")) if raw_f.exists() else []
        raw_f.write_text(json.dumps(old + new_raw, ensure_ascii=False), encoding="utf-8")
    pr.save_records(recs)
    if new_raw:
        recs, _ = _rebuild(pr, p)
    pr.log(f"import matched={matched} added={added} unmatched={len(unmatched)}")
    _p(f"\nImported {matched} PDFs ({added} of them new papers); {len(unmatched)} left in inbox.")
    _export(pr, recs, p)


def cmd_export(a):
    pr = Project(a.project).require()
    _export(pr, pr.records(), planmod.load(pr.plan_path))


def _summary(recs, p):
    rows, _ = selected(recs, p)
    relevant = [r for r in recs.values() if not r["auto_exclude"]]
    why = collections.Counter(r["auto_exclude"].split(" '")[0] for r in recs.values() if r["auto_exclude"])
    tiers = collections.Counter(r["tier"] for r in relevant)
    order = ["Q1", "CONF-A", "Q2", "CONF-B", "Q3", "Q4", "CONF", "JOURNAL", "OTHER", "PREPRINT"]
    _p(f"\n{len(recs)} unique papers; {len(relevant)} match the plan"
       + (f" (dropped: {', '.join(f'{k} {v}' for k, v in why.most_common())})" if why else ""))
    _p("  by tier: " + ", ".join(f"{t} {tiers[t]}" for t in order if tiers[t]))
    _p(f"  passing min tier {p['min_tier']}{' + preprints' if p.get('include_preprints', True) else ''}: {len(rows)}")


def cmd_status(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    recs = pr.records()
    _p(f"Project {pr.name}: {pr.dir}")
    if not recs:
        _p("  no papers yet - run harvest")
        return
    _summary(recs, p)
    _screen_stats(recs)
    _p(f"  PDFs saved: {sum(1 for r in recs.values() if r.get('pdf'))}, "
       f"full texts: {sum(1 for r in recs.values() if r.get('fulltext'))}")


def cmd_doctor(a):
    """Check the setup and say what would improve results. Never prints key values."""
    import os
    import platform
    from .http import HTTPFail, get
    ok = lambda b: "ok  " if b else "--  "
    _p(f"novelty-scout {__version__} on {platform.system()} {platform.release()}, Python {platform.python_version()}")
    _p(f"{ok(sys.version_info >= (3, 9))}Python 3.9+")
    h = home()
    try:
        h.mkdir(parents=True, exist_ok=True)
        (h / ".write_test").write_text("x", encoding="utf-8")
        (h / ".write_test").unlink()
        _p(f"ok  projects folder {h}")
    except OSError as e:
        _p(f"--  cannot write to {h} ({e}); set NOVELTY_SCOUT_HOME to another folder")
    try:
        import pypdf  # noqa: F401
        _p("ok  pypdf (import can read titles and DOIs inside PDFs)")
    except ImportError:
        _p("--  pypdf not installed: `import` matches only by file name. Install: pip install pypdf")
    sj = rank.scimago_file()
    _p(f"{ok(sj)}SCImago journal ranks: " + (str(sj) if sj else
       "not found - quartiles will be ESTIMATED. For exact ones download the list once from "
       "https://www.scimagojr.com/journalrank.php ('Download data') into your Downloads folder."))
    src = getattr(a, "key_sources", {})
    _p(f"    settings file: {settings.path()}" + ("" if settings.path().exists() else "  (none yet - create with: novelty-scout settings --open)"))
    zk = os.environ.get("ZOTERO_API_KEY") and (os.environ.get("ZOTERO_USER_ID") or os.environ.get("ZOTERO_GROUP_ID"))
    if zk:
        good, msg = zotero.check(*zotero.library())
        _p(f"{ok(good)}Zotero upload: {msg} (settings from {src.get('ZOTERO_API_KEY', '?')})")
    else:
        _p(f"{ok(zk)}Zotero upload: " + (
       "not set up (optional) - run `novelty-scout settings --open` and fill in ZOTERO_API_KEY + ZOTERO_USER_ID"))
    for var, why in [("OPENALEX_API_KEY", "free key, own daily budget and full paging: https://openalex.org/settings/api"),
                     ("S2_API_KEY", "fewer rate-limit failures: https://www.semanticscholar.org/product/api#api-key"),
                     ("NOVELTY_SCOUT_EMAIL", "lets Unpaywall find more open-access PDFs (sent only to Unpaywall)")]:
        _p(f"{ok(os.environ.get(var))}{var}: " + (f"set (from {src.get(var, '?')})" if os.environ.get(var) else f"not set (optional) - {why}"))
    for name, url in [("OpenAlex", "https://api.openalex.org/works?per-page=1&select=id"),
                      ("Semantic Scholar", "https://api.semanticscholar.org/graph/v1/paper/search?query=test&limit=1"),
                      ("arXiv", "https://export.arxiv.org/api/query?search_query=all:test&max_results=1"),
                      ("Europe PMC", "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=test&format=json&pageSize=1")]:
        try:
            get(url, retries=1, timeout=15)
            _p(f"ok  {name} reachable")
        except HTTPFail as e:
            why = "busy / rate-limited right now (normal without a key)" if "429" in str(e) else str(e)
            _p(f"--  {name}: {why} - it is skipped when it fails; the other sources still work")


def cmd_demo(a):
    pr = Project(a.name)
    _p(f"Running the offline demo in {pr.dir} (synthetic papers, no network)\n")
    demo.run(pr, _export, log=_p)


def cmd_zotero(a):
    pr = Project(a.project).require()
    p = planmod.load(pr.plan_path)
    recs = pr.records()
    rows, screened = selected(recs, p)
    if a.top:
        rows = rows[:a.top]
    name = a.collection or f"novelty-scout: {p['topic']}"
    kinds = collections.Counter(zotero.item(r, None)["itemType"] for r in rows)
    new = [r for r in rows if not r.get("zotero")]
    _p(f"{len(rows)} papers for Zotero collection '{name}' ({', '.join(f'{v} {k}' for k, v in kinds.items())}); "
       f"{len(rows) - len(new)} already sent before.")
    if not screened:
        _p("Note: not screened yet - off-topic papers may be included.")
    if not a.yes:
        if new:
            ex = zotero.item(new[0], "<collection>")
            _p(f"Example item: {ex['itemType']} | {ex['title'][:70]} | {len(ex['creators'])} authors | DOI {ex.get('DOI', '-')}")
        _p("Dry run - nothing sent. Add --yes to send them (metadata and links, not the PDF files).")
        return
    prefix, key = zotero.library()
    good, msg = zotero.check(prefix, key)
    if not good:
        raise SystemExit(f"Not sent: {msg}.")
    try:
        ck = zotero.collection(prefix, key, name)
        sent, skipped, failed = zotero.upload(rows, prefix, key, ck, log=_p)
    finally:
        pr.save_records(recs)
    pr.log(f"zotero collection={name!r} sent={sent} skipped={skipped} failed={len(failed)}")
    _p(f"Sent {sent} papers to '{name}' ({skipped} were there already).")
    for t, m in failed[:10]:
        _p(f"  failed: {t[:70]} - {m}")


def cmd_settings(a):
    import os
    import subprocess
    p, made = settings.create()
    _p(("Created" if made else "Your settings file is") + f": {p}")
    _p("Paste your keys after the = signs, save and close. Nothing in it is ever printed.")
    if a.open:
        cmd = {"darwin": ["open", "-e", str(p)], "win32": ["notepad", str(p)]}.get(sys.platform, ["xdg-open", str(p)])
        try:
            subprocess.Popen(cmd)
            _p("Opened it in your text editor.")
        except OSError:
            _p("Open that file in any text editor.")


def cmd_list(a):
    h = home()
    for d in sorted(h.glob("*/plan.json")) if h.exists() else []:
        t = json.loads(d.read_text(encoding="utf-8")).get("topic", "")
        _p(f"  {d.parent.name:<30} {t}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="novelty-scout", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"novelty-scout {__version__}")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("init"); s.add_argument("project"); s.add_argument("topic"); s.add_argument("--force", action="store_true"); s.set_defaults(f=cmd_init)
    s = sp.add_parser("plan"); s.add_argument("project"); s.set_defaults(f=cmd_plan)
    s = sp.add_parser("harvest"); s.add_argument("project"); s.add_argument("--max", type=int, default=1000, help="per source"); s.add_argument("--sources"); s.set_defaults(f=cmd_harvest)
    s = sp.add_parser("snowball"); s.add_argument("project"); s.add_argument("--seeds", type=int, default=15); s.add_argument("--per-seed", type=int, default=50); s.set_defaults(f=cmd_snowball)
    s = sp.add_parser("screen"); s.add_argument("project"); s.add_argument("action", choices=["export", "apply", "stats"])
    s.add_argument("files", nargs="*"); s.add_argument("--top", type=int); s.add_argument("--batch", type=int, default=40); s.add_argument("--by", default="claude"); s.set_defaults(f=cmd_screen)
    s = sp.add_parser("rank"); s.add_argument("project"); s.add_argument("--show", type=int, default=25); s.set_defaults(f=cmd_rank)
    s = sp.add_parser("download"); s.add_argument("project"); s.add_argument("--top", type=int, default=40); s.add_argument("--min-tier", choices=planmod.TIERS); s.set_defaults(f=cmd_download)
    s = sp.add_parser("import"); s.add_argument("project"); s.set_defaults(f=cmd_import)
    s = sp.add_parser("export"); s.add_argument("project"); s.set_defaults(f=cmd_export)
    s = sp.add_parser("zotero"); s.add_argument("project"); s.add_argument("--collection"); s.add_argument("--top", type=int)
    s.add_argument("--yes", action="store_true", help="really send (default is a dry run)"); s.set_defaults(f=cmd_zotero)
    s = sp.add_parser("status"); s.add_argument("project"); s.set_defaults(f=cmd_status)
    s = sp.add_parser("list"); s.set_defaults(f=cmd_list)
    s = sp.add_parser("doctor", help="check the setup"); s.set_defaults(f=cmd_doctor)
    s = sp.add_parser("settings", help="create/open the settings file for optional keys"); s.add_argument("--open", action="store_true"); s.set_defaults(f=cmd_settings)
    s = sp.add_parser("demo", help="offline demo on synthetic papers"); s.add_argument("--name", default="demo"); s.set_defaults(f=cmd_demo)
    a = ap.parse_args(argv)
    a.key_sources = settings.load()
    if a.cmd == "screen" and a.action == "apply" and not a.files:
        ap.error("screen apply needs one or more decision files")
    try:
        a.f(a)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
