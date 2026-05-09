"""Firestore CRUD operations for EGC Song Tracker."""

from datetime import datetime, timezone, timedelta
from typing import Optional
from google.cloud import firestore

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    FIRESTORE_PROJECT,
    COLLECTION_PROCESSED_VIDEOS,
    COLLECTION_SONG_PLAYS,
    COLLECTION_SONG_STATS,
    STATUS_PROCESSING,
    STATUS_COMPLETE,
    STATUS_FAILED,
    PROCESSING_TIMEOUT_HOURS,
)


def get_client() -> firestore.Client:
    return firestore.Client(project=FIRESTORE_PROJECT)


# ─── processed_videos ─────────────────────────────────────────────────────────

def get_processed_video_ids(db: firestore.Client) -> set[str]:
    """Return IDs of videos that are complete or recently processing (< 2hr)."""
    docs = db.collection(COLLECTION_PROCESSED_VIDEOS).stream()
    ids = set()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=PROCESSING_TIMEOUT_HOURS)
    for doc in docs:
        data = doc.to_dict()
        status = data.get("status")
        if status == STATUS_COMPLETE:
            ids.add(doc.id)
        elif status == STATUS_PROCESSING:
            processed_at = data.get("processed_at")
            if processed_at and processed_at > cutoff:
                ids.add(doc.id)
    return ids


def mark_processing(db: firestore.Client, video_id: str, title: str, youtube_url: str,
                    upload_date: str, duration_sec: int) -> None:
    db.collection(COLLECTION_PROCESSED_VIDEOS).document(video_id).set({
        "video_id": video_id,
        "title": title,
        "youtube_url": youtube_url,
        "upload_date": upload_date,
        "duration_sec": duration_sec,
        "processed_at": datetime.now(timezone.utc),
        "status": STATUS_PROCESSING,
        "error_msg": None,
        "song_service_start_sec": 0,
        "post_service_start_sec": None,
    })


def mark_complete(db: firestore.Client, video_id: str,
                  song_service_start_sec: int, post_service_start_sec: int) -> None:
    db.collection(COLLECTION_PROCESSED_VIDEOS).document(video_id).update({
        "status": STATUS_COMPLETE,
        "song_service_start_sec": song_service_start_sec,
        "post_service_start_sec": post_service_start_sec,
    })


def mark_failed(db: firestore.Client, video_id: str, error_msg: str) -> None:
    db.collection(COLLECTION_PROCESSED_VIDEOS).document(video_id).update({
        "status": STATUS_FAILED,
        "error_msg": str(error_msg),
    })


# ─── song_plays ───────────────────────────────────────────────────────────────

def save_song_play(db: firestore.Client, video_id: str, video_title: str,
                   upload_date: str, section: str, song_number: int,
                   song_title: str, song_key: str, match_score: int,
                   timestamp_hms: str, video_url: str) -> None:
    # Build YouTube timestamp URL
    ts_parts = timestamp_hms.split(":")
    ts_sec = int(ts_parts[0]) * 3600 + int(ts_parts[1]) * 60 + int(ts_parts[2])
    sep = "&" if "?" in video_url else "?"
    youtube_ts_url = f"{video_url}{sep}t={ts_sec}"

    # Parse upload_date (YYYYMMDD) to timestamp
    upload_ts = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)

    db.collection(COLLECTION_SONG_PLAYS).add({
        "video_id": video_id,
        "video_title": video_title,
        "upload_date": upload_date,
        "upload_ts": upload_ts,
        "section": section,
        "song_number": song_number,
        "song_title": song_title,
        "song_key": song_key,
        "match_score": match_score,
        "timestamp_hms": timestamp_hms,
        "youtube_ts_url": youtube_ts_url,
    })


# ─── song_stats ───────────────────────────────────────────────────────────────

def rebuild_song_stats(db: firestore.Client) -> None:
    """Full recompute of song_stats from all song_plays documents."""
    print("Rebuilding song_stats from song_plays...")

    plays = db.collection(COLLECTION_SONG_PLAYS).stream()

    # Aggregate: song_number → {title, key, total, plays_by_month, last_played}
    stats: dict = {}
    for doc in plays:
        p = doc.to_dict()
        num = p.get("song_number")
        if num is None:
            continue
        key = str(num)
        upload_ts: Optional[datetime] = p.get("upload_ts")
        month_str = upload_ts.strftime("%Y-%m") if upload_ts else "unknown"

        if key not in stats:
            stats[key] = {
                "song_number": num,
                "song_title": p.get("song_title", ""),
                "song_key": p.get("song_key", ""),
                "total_plays": 0,
                "last_played": None,
                "plays_by_month": {},
            }

        s = stats[key]
        s["total_plays"] += 1
        s["plays_by_month"][month_str] = s["plays_by_month"].get(month_str, 0) + 1

        if upload_ts and (s["last_played"] is None or upload_ts > s["last_played"]):
            s["last_played"] = upload_ts

    # Write to Firestore in batch
    batch = db.batch()
    for key, data in stats.items():
        ref = db.collection(COLLECTION_SONG_STATS).document(key)
        batch.set(ref, data)
    batch.commit()
    print(f"Rebuilt song_stats: {len(stats)} songs.")
