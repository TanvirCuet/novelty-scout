"""Send a project's papers to a Zotero collection (Zotero Web API v3).

Needs your own key: create one at https://www.zotero.org/settings/keys with write access, then set
  ZOTERO_API_KEY   the key
  ZOTERO_USER_ID   your numeric user ID (shown on that page)   - or ZOTERO_GROUP_ID for a group library
Sends metadata and links (title, authors, venue, year, DOI, abstract, URL, tags); not the PDF files.
Papers already sent are remembered and never sent twice.
"""
import os
import re
import uuid

from .http import HTTPFail, get_json, send

API = "https://api.zotero.org"
BATCH = 50                       # Zotero's limit per write request


def library():
    """(prefix, key) from the environment, or a SystemExit explaining what to set."""
    key = os.environ.get("ZOTERO_API_KEY")
    uid, gid = os.environ.get("ZOTERO_USER_ID"), os.environ.get("ZOTERO_GROUP_ID")
    if not key or not (uid or gid):
        raise SystemExit("Zotero needs two settings (environment variables, never typed into a chat):\n"
                         "  ZOTERO_API_KEY  - create at https://www.zotero.org/settings/keys (allow write access)\n"
                         "  ZOTERO_USER_ID  - the numeric 'user ID' shown on that same page\n"
                         "                    (or ZOTERO_GROUP_ID for a group library)\n"
                         "then restart Claude Code / your terminal.")
    if not (uid or gid).isdigit():
        raise SystemExit("ZOTERO_USER_ID / ZOTERO_GROUP_ID must be the numeric ID, not the user name.")
    return (f"/groups/{gid}" if gid else f"/users/{uid}"), key


def check(prefix, key):
    """(ok, message) - asks Zotero what this key may do. Never prints the key."""
    try:
        d = get_json(f"{API}/keys/current", headers={"Zotero-API-Key": key, "Zotero-API-Version": "3"}, retries=2)
    except HTTPFail as e:
        return False, f"Zotero rejected the key ({e}) - check it on https://www.zotero.org/settings/keys"
    acc = d.get("access") or {}
    if prefix.startswith("/users/"):
        if str(d.get("userID")) != prefix.split("/")[2]:
            return False, f"the key belongs to user {d.get('userID')}, but ZOTERO_USER_ID is {prefix.split('/')[2]}"
        u = acc.get("user") or {}
        if not u.get("write"):
            return False, ("the key can read but not write. On https://www.zotero.org/settings/keys edit the key, "
                           "tick 'Allow write access' and save")
        return True, f"key works for user {d.get('userID')} with write access"
    g = (acc.get("groups") or {})
    gid = prefix.split("/")[2]
    perm = g.get(gid) or g.get("all") or {}
    return (True, f"key can write to group {gid}") if perm.get("write") else \
        (False, f"the key cannot write to group {gid}; give it write access for that group")


def creator(name):
    name = (name or "").strip()
    parts = name.split()
    if not parts:
        return None
    if "," in name:
        last, first = [x.strip() for x in name.split(",", 1)]
    elif len(parts) > 1 and re.fullmatch(r"[A-Z]{1,3}", parts[-1]):      # 'Surname AB' (PubMed style)
        last, first = " ".join(parts[:-1]), parts[-1]
    elif len(parts) > 1:
        last, first = parts[-1], " ".join(parts[:-1])
    else:
        return {"creatorType": "author", "name": name}
    return {"creatorType": "author", "firstName": first, "lastName": last}


def item(r, collection_key):
    tier = r.get("tier") or ""
    if tier.startswith("CONF") or r.get("venue_type") in ("conference", "proceedings"):
        it = {"itemType": "conferencePaper", "proceedingsTitle": r.get("venue") or ""}
    elif tier == "PREPRINT":
        it = {"itemType": "preprint", "repository": r.get("venue") or ""}
        if r.get("arxiv"):
            it["archiveID"] = f"arXiv:{r['arxiv']}"
    else:
        it = {"itemType": "journalArticle", "publicationTitle": r.get("venue") or ""}
        if r.get("issns"):
            it["ISSN"] = r["issns"][0]
    it.update({
        "title": r["title"],
        "creators": [c for c in (creator(a) for a in r.get("authors") or []) if c],
        "abstractNote": r.get("abstract") or "",
        "date": r.get("date") or str(r.get("year") or ""),
        "url": r.get("url") or "",
        "extra": f"novelty-scout: {r['key']} | tier {tier}{' (est.)' if r.get('tier_est') else ''} | score {r.get('score')}",
        "tags": [{"tag": "novelty-scout"}] + ([{"tag": f"tier:{tier}"}] if tier else []),
        "collections": [collection_key] if collection_key else [],
    })
    if r.get("doi") and not r["doi"].startswith("10.48550"):
        it["DOI"] = r["doi"]
    return it


def collection(prefix, key, name, create=True):
    """Key of the top-level collection with this name; created if missing."""
    hdr = {"Zotero-API-Key": key, "Zotero-API-Version": "3"}
    start = 0
    while True:
        cols = get_json(f"{API}{prefix}/collections/top", {"limit": 100, "start": start}, hdr)
        for c in cols:
            if (c.get("data") or {}).get("name") == name:
                return c["key"]
        if len(cols) < 100:
            break
        start += 100
    if not create:
        return None
    status, _, res = send("POST", f"{API}{prefix}/collections", [{"name": name, "parentCollection": False}],
                          {**hdr, "Zotero-Write-Token": uuid.uuid4().hex})
    ok = (res or {}).get("successful", {}) if isinstance(res, dict) else {}
    if status != 200 or "0" not in ok:
        raise SystemExit(f"Zotero would not create the collection (HTTP {status}): {res}")
    v = ok["0"]
    return v["key"] if isinstance(v, dict) else v


def upload(rows, prefix, key, coll_key, log=print):
    """Sends rows not sent before to this library. Stores the Zotero item key on each record."""
    lib = f"{prefix}"
    todo = [r for r in rows if (r.get("zotero") or {}).get("library") != lib]
    hdr = {"Zotero-API-Key": key, "Zotero-API-Version": "3"}
    sent, failed = 0, []
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        status, _, res = send("POST", f"{API}{prefix}/items", [item(r, coll_key) for r in part],
                              {**hdr, "Zotero-Write-Token": uuid.uuid4().hex})
        if status == 403:
            raise SystemExit("Zotero refused the key (HTTP 403). Check that it has write access to this library.")
        if status != 200 or not isinstance(res, dict):
            raise SystemExit(f"Zotero error HTTP {status}: {str(res)[:300]}")
        for idx, v in (res.get("successful") or {}).items():
            r = part[int(idx)]
            r["zotero"] = {"library": lib, "key": v["key"] if isinstance(v, dict) else v, "collection": coll_key}
            sent += 1
        for idx, v in (res.get("unchanged") or {}).items():
            part[int(idx)]["zotero"] = {"library": lib, "key": v, "collection": coll_key}
        for idx, v in (res.get("failed") or {}).items():
            failed.append((part[int(idx)]["title"], (v or {}).get("message", "")))
        log(f"  sent {min(i + BATCH, len(todo))}/{len(todo)}")
    return sent, len(rows) - len(todo), failed
