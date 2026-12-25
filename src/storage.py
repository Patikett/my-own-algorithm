import re, sqlite3, urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _norm_url(url: str) -> str:
    u = (url or "").strip()
    if not u.startswith("http"):
        return u
    p = urllib.parse.urlsplit(u)
    qs = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if not k.lower().startswith(("utm_", "at_", "maca", "fbclid", "gclid", "oc"))]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rstrip("/"), urllib.parse.urlencode(qs), ""))


def _norm_title(title: str) -> str:
    t = re.sub(r"\s+-\s+[^-]{2,30}$", "", (title or "").strip())
    return re.sub(r"[^a-záéíóöőúüű0-9]+", " ", t.lower()).strip()


class FeedStorage:
    def __init__(self, db_path: str = "data/feed_history.db"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS seen_items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, seen_at TEXT NOT NULL, "
            "category TEXT NOT NULL, source_label TEXT NOT NULL, title TEXT NOT NULL, "
            "url TEXT NOT NULL UNIQUE, summary TEXT, score REAL)"
        )
        self.conn.commit()
        self._recent_titles = self._load_recent_titles()

    def _load_recent_titles(self) -> set[str]:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        rows = self.conn.execute("SELECT title FROM seen_items WHERE seen_at >= ?", (cutoff,)).fetchall()
        return {_norm_title(r[0]) for r in rows if r and r[0]}

    def is_seen(self, url: str, title: str = "") -> bool:
        nu = _norm_url(url)
        if not nu:
            return True
        if self.conn.execute("SELECT 1 FROM seen_items WHERE url = ? OR url = ? LIMIT 1", (nu, url.strip())).fetchone() is not None:
            return True
        nt = _norm_title(title)
        return bool(nt and len(nt) >= 18 and nt in self._recent_titles)

    def save_items(self, items: list[dict]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        for it in items:
            if it.get("url"):
                self.conn.execute(
                    "INSERT OR IGNORE INTO seen_items (seen_at, category, source_label, title, url, summary, score) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (now, it.get("category", ""), it.get("source_label", ""), it.get("title", ""), _norm_url(it["url"]), it.get("summary", ""), float(it.get("score", 5.0))),
                )
                nt = _norm_title(it.get("title", ""))
                if nt:
                    self._recent_titles.add(nt)
        self.conn.commit()
