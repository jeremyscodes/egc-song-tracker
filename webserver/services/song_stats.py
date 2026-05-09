"""Firestore query and aggregation logic for the web server."""

from datetime import datetime, timezone, timedelta
from typing import Optional

from google.cloud import firestore


FIRESTORE_PROJECT = __import__("os").environ.get("GOOGLE_CLOUD_PROJECT")
_db: Optional[firestore.Client] = None


def get_db() -> firestore.Client:
    global _db
    if _db is None:
        _db = firestore.Client(project=FIRESTORE_PROJECT)
    return _db


def _period_cutoff(period: str) -> Optional[datetime]:
    now = datetime.now(timezone.utc)
    if period == "4w":
        return now - timedelta(weeks=4)
    if period == "12w":
        return now - timedelta(weeks=12)
    if period == "1y":
        return now - timedelta(days=365)
    return None  # "all"


def get_song_stats(period: str = "all", sort: str = "plays") -> list[dict]:
    """
    Return sorted list of song stats for the given period.
    period: "all" | "4w" | "12w" | "1y"
    sort: "plays" | "title" | "key"
    """
    db = get_db()
    cutoff = _period_cutoff(period)

    if cutoff is None:
        # All time: read pre-aggregated song_stats
        docs = db.collection("song_stats").stream()
        rows = []
        for doc in docs:
            d = doc.to_dict()
            if d.get("total_plays", 0) > 0:
                rows.append(d)
    else:
        # Filtered: query song_plays and aggregate in Python
        query = (
            db.collection("song_plays")
            .where("upload_ts", ">=", cutoff)
            .stream()
        )
        agg: dict[str, dict] = {}
        for doc in query:
            p = doc.to_dict()
            key = str(p.get("song_number", ""))
            if not key:
                continue
            if key not in agg:
                agg[key] = {
                    "song_number": p.get("song_number"),
                    "song_title": p.get("song_title", ""),
                    "song_key": p.get("song_key", ""),
                    "total_plays": 0,
                    "last_played": None,
                }
            agg[key]["total_plays"] += 1
            ts = p.get("upload_ts")
            if ts and (agg[key]["last_played"] is None or ts > agg[key]["last_played"]):
                agg[key]["last_played"] = ts
        rows = list(agg.values())

    # Sort
    if sort == "title":
        rows.sort(key=lambda r: r.get("song_title", "").lower())
    elif sort == "key":
        rows.sort(key=lambda r: r.get("song_key", "").lower())
    else:  # plays (default)
        rows.sort(key=lambda r: r.get("total_plays", 0), reverse=True)

    # Add rank
    for i, row in enumerate(rows):
        row["rank"] = i + 1

    return rows


def get_songs_by_key(period: str = "all") -> list[dict]:
    """Return songs grouped by musical key, sorted by play count within each key."""
    rows = get_song_stats(period=period, sort="plays")

    keys: dict[str, list] = {}
    for row in rows:
        k = row.get("song_key", "Unknown") or "Unknown"
        keys.setdefault(k, []).append(row)

    # Sort keys by total plays in that key
    groups = []
    for key_name, songs in keys.items():
        total = sum(s.get("total_plays", 0) for s in songs)
        groups.append({"key": key_name, "total_plays": total, "songs": songs})

    groups.sort(key=lambda g: g["total_plays"], reverse=True)
    return groups


def search_songs(query: str, period: str = "all") -> list[dict]:
    """Filter song_stats by title substring (case-insensitive)."""
    rows = get_song_stats(period=period, sort="plays")
    q = query.lower().strip()
    return [r for r in rows if q in r.get("song_title", "").lower()]
