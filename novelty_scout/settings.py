"""Optional keys from a settings file, so nobody has to edit shell profiles.

File: ~/.config/novelty-scout/settings.env  (Windows: %APPDATA%\\novelty-scout\\settings.env)
      or NOVELTY_SCOUT_SETTINGS=<path>. One KEY=value per line; '#' starts a comment.
Environment variables win over the file. Only the names in KEYS are read.
"""
import os
import sys
from pathlib import Path

KEYS = {
    "ZOTERO_API_KEY": "Zotero key with write access - https://www.zotero.org/settings/keys",
    "ZOTERO_USER_ID": "the numeric 'user ID' shown on that same Zotero page",
    "ZOTERO_GROUP_ID": "only for a Zotero group library (leave empty otherwise)",
    "OPENALEX_API_KEY": "free key, own daily budget - https://openalex.org/settings/api",
    "S2_API_KEY": "Semantic Scholar key - https://www.semanticscholar.org/product/api#api-key",
    "NOVELTY_SCOUT_EMAIL": "your email, sent only to Unpaywall to find more open-access PDFs",
}


def path():
    if os.environ.get("NOVELTY_SCOUT_SETTINGS"):
        return Path(os.environ["NOVELTY_SCOUT_SETTINGS"])
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "novelty-scout" / "settings.env"
    return Path.home() / ".config" / "novelty-scout" / "settings.env"


def parse(text):
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[len("export "):].strip()
        v = v.strip().strip('"').strip("'").strip()
        if k in KEYS and v:
            out[k] = v
    return out


def load():
    """Put file values into os.environ (not overriding real environment variables). Returns {name: source}."""
    src = {k: "environment" for k in KEYS if os.environ.get(k)}
    p = path()
    if p.exists():
        for k, v in parse(p.read_text(encoding="utf-8-sig")).items():
            if not os.environ.get(k):
                os.environ[k] = v
                src[k] = "settings file"
    return src


def create():
    """Write a commented template (owner-only permissions). Never overwrites an existing file."""
    p = path()
    if p.exists():
        return p, False
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# novelty-scout settings. Paste each value after the = sign, save, and close.",
             "# Everything is optional. Keep this file private; never paste keys into a chat.", ""]
    for k, why in KEYS.items():
        lines += [f"# {why}", f"{k}=", ""]
    p.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p, True
