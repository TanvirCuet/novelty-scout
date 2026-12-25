# novelty-scout

[![tests](https://github.com/TanvirCuet/novelty-scout/actions/workflows/tests.yml/badge.svg)](https://github.com/TanvirCuet/novelty-scout/actions/workflows/tests.yml) ![license: MIT](https://img.shields.io/badge/license-MIT-blue)

A literature scout for any research field, as a Claude Code plugin. You give it a topic. It builds a
search plan with you, finds the recent journal, conference and preprint papers, follows their
citations, screens them for relevance, ranks them by venue quality, downloads the open-access ones,
and gives you a CSV and BibTeX file.

```
/scout "panoramic dental radiographs, deep learning"
```

## Install

In Claude Code:

```
/plugin install novelty-scout --marketplace TanvirCuet/novelty-scout
```

On older versions of Claude Code, use two steps:

```
/plugin marketplace add TanvirCuet/novelty-scout
/plugin install novelty-scout@novelty-scout
```

Then start a new session and run `/scout-setup`. It checks your setup and tells you what would help.
To see every stage before a real search, run `/scout-demo`. It takes about 10 seconds, runs offline
on synthetic papers, and needs no keys.

You need **Python 3.9 or newer** (macOS, Linux, or Windows with Git Bash, which comes with Claude Code).
There are no required packages; `pip install pypdf` is optional and helps `/scout-import`.

## What it does

| Stage | You see |
|---|---|
| 0. Topic | A few questions only if they change the search (your angle, what to leave out). |
| 1. Query plan **(you approve)** | Concept groups (synonyms, abbreviations) and exclusions, including other meanings of an abbreviation ("OPG" is also *osteoprotegerin*). |
| 2. Search + snowball | OpenAlex, Semantic Scholar, arXiv and Europe PMC, then the references and citations of the strongest papers, which finds what keywords missed. |
| 3. Clean | Duplicates merged, preprints linked to their published versions, retractions removed. |
| 4. Screening **(you check a sample)** | Claude reads each title and abstract and decides include, exclude or maybe, with a reason. |
| 5. Ranking | SCImago quartile (Q1-Q4) or conference tier (A/B), citations per year, recency. Preprints are kept separate. |
| 6. Library | Open-access PDFs, full text from Europe PMC when the PDF is blocked, `papers.csv`, `library.bib`, `library.ris`. |
| 6b. Your own downloads | Save PDFs into `inbox/` with any name, run `/scout-import`, and each file is matched to its paper. |
| 6c. Zotero (optional) | `/scout-zotero` sends the papers into a Zotero collection: metadata, abstract and links. It shows a dry run first and never sends the same paper twice. |

Everything lives in `~/Documents/novelty-scout/<project>/`. `papers.csv` is rewritten after every
step, with a `status` column for each paper (PDF downloaded, PDF added by you, full text only,
open access - get in browser, paywalled - library or authors) and a `get_it_here` link.

Commands: `/scout`, `/scout-search`, `/scout-download`, `/scout-import`, `/scout-zotero`, `/scout-status`, `/scout-setup`, `/scout-demo`.
The engine also runs without Claude: `bin/novelty-scout --help`.

Coming next: paper cards (task, method, dataset, metrics, limitations), a field map, and a novelty
finder that checks every candidate gap with a second search before calling it new.

## Journal quality: exact or estimated

- **Exact:** download the SCImago list once from https://www.scimagojr.com/journalrank.php
  ("Download data") into your Downloads folder. novelty-scout reads the journal's *best* quartile
  across its subject categories. The file is SCImago's, so each user downloads it themselves.
- **Estimated (no file):** each journal's 2-year citation rate (from OpenAlex) is compared with the
  median journal in *your* search, so the field's own citation habits set the scale. Estimated tiers
  are marked `Q1*`. Checked against SCImago on three fields (dental imaging, graph theory, perovskite
  solar cells): 90-95% of papers are within one quartile, 7-10% of real Q1/Q2 papers are marked lower
  (so they can be filtered out), and 0-6% of real Q3/Q4 papers get through. For a formal review, use
  the SCImago file.

Conference tiers come from `novelty_scout/data/conferences.json`. It is an approximate starting list
(about 100 venues, loosely following CORE) and leans towards computing, as conferences matter most
there. Add your field's venues in `~/Documents/novelty-scout/conferences.json`, or send a pull request.

## Optional keys

The easiest way: run `bin/novelty-scout settings --open` (or ask Claude to) and paste values into the
file it opens: `~/.config/novelty-scout/settings.env`, or `%APPDATA%\novelty-scout\settings.env` on Windows.
Only you can read it, and novelty-scout never prints its contents. Environment variables with the
same names also work and take priority.

| Variable | Why |
|---|---|
| `OPENALEX_API_KEY` | Free key with its own daily budget and full paging: https://openalex.org/settings/api. Without it, OpenAlex shares a small free budget. |
| `S2_API_KEY` | Fewer Semantic Scholar rate-limit failures. |
| `NOVELTY_SCOUT_EMAIL` | Lets Unpaywall find more open-access copies. It is sent only to Unpaywall. |
| `ZOTERO_API_KEY` + `ZOTERO_USER_ID` | For `/scout-zotero`. Create a key with write access at https://www.zotero.org/settings/keys; the numeric user ID is on the same page. Use `ZOTERO_GROUP_ID` for a group library. |

`/scout-setup` checks each one, and for Zotero it asks Zotero whether the key really has write access.
Don't paste keys into a chat.

## Honest limits

- **Only open-access copies are downloaded.** Many publishers, and the PMC and Europe PMC websites,
  block scripted downloads. novelty-scout does not get around that. Those papers are listed in
  `to_download.md` with a link to open in your browser.
- Venue quality belongs to the journal, not to each paper. A Q1 paper can still be weak.
- A failed source is skipped, never fatal. Semantic Scholar often rate-limits without a key.
- What leaves your computer: search queries and paper identifiers go to the databases above, and PDFs are
  fetched from the sites that host them. If you set an email, it goes to Unpaywall with the DOIs being looked up.
  If you use `/scout-zotero`, paper details go to your Zotero library. Claude reads titles and abstracts
  to screen them. novelty-scout does not upload your PDFs.

## Development

```
python -m unittest discover -s tests
```

Standard library only in the core. CI runs on Windows, macOS and Linux with Python 3.9 and 3.12.
See [CONTRIBUTING.md](CONTRIBUTING.md). Licence: [MIT](LICENSE).
