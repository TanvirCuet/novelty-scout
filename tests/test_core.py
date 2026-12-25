import json
import tempfile
import unittest
from pathlib import Path

from novelty_scout import clean, library, plan, rank, screen, sources


def rec(**kw):
    return sources.blank(**kw)


P = dict(plan.default("dental OPG"), concepts=[["panoramic radiograph", "orthopantomogram", "OPG"], ["deep learning"]],
         exclude=["osteoprotegerin"], year_from=2021, year_to=2026)


class PlanMatch(unittest.TestCase):
    cp = plan.compile_plan(P)

    def test_abbrev_case_sensitive_and_exclude(self):
        self.assertTrue(plan.match(self.cp, "Deep learning on OPG images", "deep learning OPG")[0])
        self.assertFalse(plan.match(self.cp, "opg levels", "deep learning opg")[0])          # lower-case abbrev
        self.assertFalse(plan.match(self.cp, "OPG and deep learning", "osteoprotegerin (OPG)")[0])

    def test_hyphen_tolerant_and_title_only(self):
        self.assertTrue(plan.match(self.cp, "Panoramic-radiograph tooth numbering", "")[0])  # no abstract: group 1 only
        self.assertFalse(plan.match(self.cp, "Tooth numbering", "")[0])

    def test_validate(self):
        with self.assertRaises(SystemExit):
            plan.validate(dict(P, concepts=[[]]))


class Clean(unittest.TestCase):
    def test_merge_preprint_with_published(self):
        a = rec(title="Tooth Segmentation on Panoramic Radiographs with Deep Learning", year=2023,
                venue="arXiv", venue_type="preprint", arxiv="2301.1", pdf_urls=["https://arxiv.org/pdf/2301.1"],
                abstract="deep learning panoramic radiograph", sources=["arxiv"])
        b = rec(title="Tooth segmentation on panoramic radiographs with deep learning.", year=2024,
                venue="Journal of Dentistry", venue_type="journal", doi="10.1/x", issns=["0300-5712"], cited_by=9,
                sources=["openalex"])
        out = clean.clean([a, b], P)
        self.assertEqual(len(out), 1)
        r = next(iter(out.values()))
        self.assertEqual((r["venue_type"], r["doi"], r["arxiv"]), ("journal", "10.1/x", "2301.1"))
        self.assertTrue(r["has_preprint"])
        self.assertIn("https://arxiv.org/pdf/2301.1", r["pdf_urls"])
        self.assertEqual(r["auto_exclude"], "")

    def test_retracted_and_year(self):
        r1 = rec(title="Deep learning panoramic radiograph caries study one", year=2022, retracted=True,
                 abstract="deep learning panoramic radiograph")
        r2 = rec(title="Deep learning panoramic radiograph caries study two", year=2015,
                 abstract="deep learning panoramic radiograph")
        out = clean.clean([r1, r2], P)
        self.assertEqual(sorted(r["auto_exclude"][:5] for r in out.values()), ["outsi", "retra"])


class Rank(unittest.TestCase):
    rk = rank.Ranker(scimago={"03005712": {"title": "J Dent", "quartile": "Q1", "sjr": "2", "categories": "", "type": "journal"}})

    def test_tiers(self):
        j = rec(title="t", venue="Journal of Dentistry", venue_type="journal", issns=["0300-5712"], year=2024)
        c = rec(title="t", venue="Lecture Notes in Computer Science", venue_type="proceedings",
                venue_names=["Lecture Notes in Computer Science", "Medical Image Computing and Computer Assisted Intervention - MICCAI 2024"], year=2024)
        p = rec(title="t", venue="arXiv", venue_type="preprint", year=2025)
        self.assertEqual(self.rk.venue(j)[0], "Q1")
        self.assertEqual(self.rk.venue(c), ("CONF-A", "MICCAI"))
        self.assertEqual(self.rk.venue(p)[0], "PREPRINT")
        s = self.rk.score(j)
        self.assertTrue(rank.passes(s, P))
        self.assertAlmostEqual(s["score"], sum(s["score_parts"].values()), places=1)


class ScreenAndExport(unittest.TestCase):
    def test_roundtrip(self):
        recs = clean.clean([rec(title="Deep learning for OPG tooth detection in children", year=2024,
                                abstract="deep learning OPG", authors=["Ana Müller"], doi="10.1/y")], P)
        k = next(iter(recs))
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            files, n = screen.export(recs, d / "s")
            self.assertEqual(n, 1)
            dec = d / "dec.jsonl"
            dec.write_text(json.dumps({"key": k, "decision": "include", "reason": "on topic"}) + "\nnot json\n")
            ok, bad = screen.apply(recs, dec)
            self.assertEqual((ok, bad), (1, [2]))
            rank.Ranker(scimago={}).score(recs[k])
            library.write_bib(list(recs.values()), d / "l.bib")
            self.assertIn("muller2024deep", (d / "l.bib").read_text())
            self.assertTrue(library.filename(recs[k]).startswith("2024_muller_deep-learning"))


class Names(unittest.TestCase):
    def test_family_name(self):
        self.assertEqual([library._last(n) for n in ["Ana Müller", "Golkarieh A", "Zhang YH", "Lee, Kim", ""]],
                         ["muller", "golkarieh", "zhang", "lee", "anon"])


if __name__ == "__main__":
    unittest.main()


try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except ImportError:
    HAVE_PYPDF = False


@unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
class Import(unittest.TestCase):
    def test_match_by_filename_metadata_and_unmatched(self):
        from pypdf import PdfWriter
        from novelty_scout import inbox
        from novelty_scout.store import Project
        import os
        recs = clean.clean([
            rec(title="Deep learning for OPG tooth detection in children", year=2024, abstract="deep learning OPG",
                doi="10.1186/s12903-024-04567-8"),
            rec(title="Transformer segmentation of panoramic radiographs for caries", year=2025,
                abstract="deep learning panoramic radiograph", doi="10.1016/j.jdent.2025.1")], P)

        def pdf(path, title=""):
            w = PdfWriter()
            w.add_blank_page(100, 100)
            if title:
                w.add_metadata({"/Title": title})
            with open(path, "wb") as f:
                w.write(f)
        with tempfile.TemporaryDirectory() as d:
            os.environ["NOVELTY_SCOUT_HOME"] = d
            pr = Project("t")
            (pr.dir / "inbox").mkdir(parents=True)
            pdf(pr.dir / "inbox" / "s12903-024-04567-8.pdf")
            pdf(pr.dir / "inbox" / "download (3).pdf", "Transformer segmentation of panoramic radiographs for caries")
            pdf(pr.dir / "inbox" / "random.pdf")
            m, added, un, _ = inbox.run(pr, recs, log=lambda *_: None)
            del os.environ["NOVELTY_SCOUT_HOME"]
            self.assertEqual((m, added, un), (2, 0, ["random.pdf"]))
            self.assertTrue(all(r["pdf_by"] == "you" and library.status(r) == "PDF added by you" for r in recs.values()))


class Estimate(unittest.TestCase):
    def test_median_relative_cutoffs_offline(self):
        import os
        from novelty_scout.store import home
        recs = {}
        for i, v in enumerate([10, 4, 3, 2, 1, 0.5]):
            r = rec(title=f"journal paper {i}", venue=f"J{i}", venue_type="journal", issns=[f"1000-000{i}"])
            r["key"], r["auto_exclude"] = str(i), ""
            recs[str(i)] = r
        with tempfile.TemporaryDirectory() as d:
            os.environ["NOVELTY_SCOUT_HOME"] = d
            cache = home() / ".cache" / "openalex_sources.json"
            cache.parent.mkdir(parents=True)
            cache.write_text(json.dumps({f"1000000{i}": v for i, v in enumerate([10, 4, 3, 2, 1, 0.5])}))
            est = rank.estimate_quartiles(recs, log=lambda *_: None)
            del os.environ["NOVELTY_SCOUT_HOME"]
        # median = 3 -> cut-offs 4.2 / 2.55 / 1.35
        self.assertEqual([est[f"1000000{i}"] for i in range(6)], ["Q1", "Q2", "Q2", "Q3", "Q4", "Q4"])
        r = rank.Ranker(scimago={}, estimated=est).score(recs["0"])
        self.assertTrue(r["tier_est"])
        self.assertEqual(r["tier"], "Q1")


class Zotero(unittest.TestCase):
    def test_creators_and_item_types(self):
        from novelty_scout import zotero
        self.assertEqual(zotero.creator("Golkarieh A"), {"creatorType": "author", "firstName": "A", "lastName": "Golkarieh"})
        self.assertEqual(zotero.creator("Ana Maria Müller")["lastName"], "Müller")
        self.assertEqual(zotero.creator("Lee, Kim")["firstName"], "Kim")
        self.assertEqual(zotero.creator("WHO"), {"creatorType": "author", "name": "WHO"})
        j = dict(rec(title="T", doi="10.1/x", issns=["0300-5712"], venue="J Dent"), key="k", tier="Q1")
        c = dict(rec(title="T", venue="MICCAI"), key="k", tier="CONF-A")
        p = dict(rec(title="T", venue="arXiv", arxiv="2401.1", doi="10.48550/arxiv.2401.1"), key="k", tier="PREPRINT")
        self.assertEqual([zotero.item(x, "C")["itemType"] for x in (j, c, p)], ["journalArticle", "conferencePaper", "preprint"])
        self.assertEqual(zotero.item(j, "C")["collections"], ["C"])
        self.assertNotIn("DOI", zotero.item(p, "C"))              # arXiv DOI is the preprint's, not useful
        self.assertEqual(zotero.item(p, "C")["archiveID"], "arXiv:2401.1")

    def test_upload_against_fake_server(self):
        from unittest import mock
        from novelty_scout import zotero
        calls = []

        def fake_send(method, url, body=None, headers=None, **kw):
            calls.append((url, body, headers))
            self.assertIn("Zotero-Write-Token", headers)
            if url.endswith("/collections"):
                return 200, {}, {"successful": {"0": {"key": "COLL1"}}, "unchanged": {}, "failed": {}}
            ok = {str(i): {"key": f"I{i}"} for i in range(len(body)) if body[i]["title"] != "bad"}
            bad = {str(i): {"code": 400, "message": "invalid"} for i in range(len(body)) if body[i]["title"] == "bad"}
            return 200, {}, {"successful": ok, "unchanged": {}, "failed": bad}
        rows = [dict(rec(title=t), key=t, tier="Q1") for t in ["a", "b", "bad"]] + \
               [dict(rec(title=f"x{i}"), key=f"x{i}", tier="Q2") for i in range(60)]
        with mock.patch.object(zotero, "send", fake_send), mock.patch.object(zotero, "get_json", lambda *a, **k: []):
            ck = zotero.collection("/users/1", "K", "My topic")
            sent, skipped, failed = zotero.upload(rows, "/users/1", "K", ck, log=lambda *_: None)
            first_batches = len([c for c in calls if c[0].endswith("/items")])
            again = zotero.upload(rows, "/users/1", "K", ck, log=lambda *_: None)
        self.assertEqual(ck, "COLL1")
        self.assertEqual((sent, skipped, len(failed)), (62, 0, 1))
        self.assertEqual(first_batches, 2)                                         # 63 items -> 2 batches of <= 50
        self.assertEqual(len(calls[-1][1]), 1)                                     # 2nd upload resends only the failed one
        self.assertEqual(again[0], 0)                                              # nothing sent twice...
        self.assertEqual(again[1], 62)                                             # ...except the failed one is retried
        self.assertEqual(len(again[2]), 1)

    def test_missing_settings_explained(self):
        from unittest import mock
        from novelty_scout import zotero
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(SystemExit) as e:
                zotero.library()
        self.assertIn("zotero.org/settings/keys", str(e.exception))


class Demo(unittest.TestCase):
    def test_demo_runs_offline_and_spares_real_projects(self):
        import os
        from unittest import mock
        from novelty_scout import cli, demo, http
        from novelty_scout.store import Project

        def no_net(*a, **k):
            raise AssertionError("the demo must not use the network")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(http, "get", no_net), \
                mock.patch.object(http, "send", no_net), mock.patch("builtins.print"):
            os.environ["NOVELTY_SCOUT_HOME"] = d
            try:
                recs = demo.run(Project("demo"), cli._export, log=lambda *_: None)
                kept = [r for r in recs.values() if not r["auto_exclude"]]
                self.assertEqual(len(recs), 12)                 # 13 records, preprint merged
                self.assertEqual(len(kept), 8)
                self.assertTrue(any(r.get("pdf_by") == "you" for r in recs.values()))
                self.assertTrue((Path(d) / "demo" / "papers.csv").exists())
                real = Project("real")
                real.dir.mkdir(parents=True)
                real.plan_path.write_text(json.dumps(plan.default("x")), encoding="utf-8")
                with self.assertRaises(SystemExit):
                    demo.run(real, cli._export, log=lambda *_: None)
            finally:
                del os.environ["NOVELTY_SCOUT_HOME"]


class Settings(unittest.TestCase):
    def test_file_values_and_priority(self):
        import os
        from unittest import mock
        from novelty_scout import settings
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.env"
            with mock.patch.dict("os.environ", {"NOVELTY_SCOUT_SETTINGS": str(f), "S2_API_KEY": "from-env"}, clear=True):
                p, made = settings.create()
                self.assertTrue(made and p == f)
                self.assertEqual(settings.create()[1], False)                 # never overwrites
                if os.name != "nt":
                    self.assertEqual(oct(f.stat().st_mode)[-3:], "600")
                f.write_text('# c\nZOTERO_API_KEY = "abc"\nexport ZOTERO_USER_ID=123\nS2_API_KEY=from-file\nEVIL=x\nOPENALEX_API_KEY=\n')
                src = settings.load()
                self.assertEqual((os.environ["ZOTERO_API_KEY"], os.environ["ZOTERO_USER_ID"]), ("abc", "123"))
                self.assertEqual(os.environ["S2_API_KEY"], "from-env")          # environment wins
                self.assertNotIn("EVIL", os.environ)
                self.assertEqual(src["ZOTERO_API_KEY"], "settings file")
                self.assertNotIn("OPENALEX_API_KEY", os.environ)              # empty value ignored
