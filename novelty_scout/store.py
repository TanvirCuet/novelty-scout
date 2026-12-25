"""Project folders: ~/Documents/novelty-scout/<project>/ (override with NOVELTY_SCOUT_HOME)."""
import datetime as dt
import json
import os
import re
from pathlib import Path


def home():
    return Path(os.environ.get("NOVELTY_SCOUT_HOME") or Path.home() / "Documents" / "novelty-scout")


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s:
        raise SystemExit("project name must contain letters or digits")
    return s


class Project:
    def __init__(self, name):
        self.name = slug(name)
        self.dir = home() / self.name
        self.plan_path = self.dir / "plan.json"
        self.rec_path = self.dir / "records.json"
        self.pdfs = self.dir / "pdfs"
        self.screen_dir = self.dir / "screen"

    def exists(self):
        return self.plan_path.exists()

    def require(self):
        if not self.exists():
            raise SystemExit(f"No project '{self.name}'. Start it with: novelty-scout init {self.name} \"<topic>\"")
        return self

    def records(self):
        if not self.rec_path.exists():
            return {}
        return json.loads(self.rec_path.read_text(encoding="utf-8")).get("records", {})

    def save_records(self, recs):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.rec_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"updated": dt.datetime.now().isoformat(timespec="seconds"),
                                   "records": recs}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.rec_path)

    def log(self, msg):
        self.dir.mkdir(parents=True, exist_ok=True)
        with (self.dir / "log.txt").open("a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().isoformat(timespec='seconds')}  {msg}\n")
