"""
Two-phase song matching:
1. Gemini groups lyric frames into individual songs.
2. RapidFuzz token_set_ratio matches each song against the CSV database.
"""

import json
import os
import re
import time
from typing import Optional

from google import genai
import pandas as pd
from rapidfuzz import fuzz

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    GEMINI_MODEL_CHUNKING,
    RAPIDFUZZ_THRESHOLD,
    SONGS_CSV_PATH,
    GEMINI_MAX_RETRIES,
)

_CHUNKING_PROMPT = """\
You are given a list of lyric fragments extracted from a church service video, in JSON format.
Each entry has: {"timestamp_sec": <number>, "text": "<lyric text>"}.

Group these fragments into individual songs. Songs change when lyrics shift to a completely different song.
Return a JSON array (no markdown) where each element is:
{"song_index": <1-based int>, "start_timestamp_sec": <number>, "representative_lyrics": "<combined lyric text for this song>"}

Input:
{input_json}"""


def _get_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY not set")
    return genai.Client(api_key=api_key)


def _clean(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^\w\s]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def load_song_database(csv_path: str = SONGS_CSV_PATH) -> pd.DataFrame:
    df = pd.read_csv(csv_path, sep=";", names=["number", "title", "key", "lyrics"])
    df["title"] = df["title"].astype(str).str.strip()
    df["key"] = df["key"].astype(str).str.strip()
    df["lyrics_clean"] = df["lyrics"].astype(str).apply(_clean)
    df["title_clean"] = df["title"].astype(str).apply(_clean)
    return df


def chunk_lyrics_with_gemini(lyric_frames: list[dict]) -> list[dict]:
    """
    Takes list of {"timestamp_sec": float, "text": str}.
    Returns list of {"song_index": int, "start_timestamp_sec": float, "representative_lyrics": str}.
    """
    if not lyric_frames:
        return []

    client = _get_client()
    input_json = json.dumps(lyric_frames, ensure_ascii=False, indent=2)
    prompt = _CHUNKING_PROMPT.replace("{input_json}", input_json)

    for attempt in range(GEMINI_MAX_RETRIES):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL_CHUNKING,
                contents=prompt,
            )
            raw = (response.text or "").strip()

            # Strip markdown fences
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
                raw = raw.strip()

            chunks = json.loads(raw)
            if not isinstance(chunks, list):
                raise ValueError("Expected a JSON array from Gemini")
            return chunks

        except Exception as e:
            wait = 2 ** attempt
            print(f"Gemini chunking attempt {attempt + 1} failed: {e}. Retrying in {wait}s...")
            time.sleep(wait)

    print("Gemini chunking failed. Treating all frames as one song.")
    return [{
        "song_index": 1,
        "start_timestamp_sec": lyric_frames[0]["timestamp_sec"] if lyric_frames else 0,
        "representative_lyrics": " ".join(f["text"] for f in lyric_frames),
    }]


def match_songs(lyric_frames: list[dict], section: str,
                video_url: str, df: Optional[pd.DataFrame] = None) -> list[dict]:
    """
    Full pipeline: chunk with Gemini → match each chunk with RapidFuzz.

    lyric_frames: [{"timestamp_sec": float, "text": str}, ...]
    section: "song_service" | "post_service"
    video_url: used to build youtube_ts_url

    Returns list of matched song dicts (ready for Firestore save_song_play).
    """
    if df is None:
        df = load_song_database()

    chunks = chunk_lyrics_with_gemini(lyric_frames)
    print(f"  Gemini returned {len(chunks)} song chunks for {section}")

    results = []
    for chunk in chunks:
        lyrics_text = chunk.get("representative_lyrics", "")
        start_sec = chunk.get("start_timestamp_sec", 0)
        song_index = chunk.get("song_index", 0)

        lyrics_clean = _clean(lyrics_text)

        best_row = None
        best_score = -1

        for _, row in df.iterrows():
            # Primary: match against lyrics
            score = fuzz.token_set_ratio(lyrics_clean, row["lyrics_clean"])
            # Secondary boost: also check title match
            title_score = fuzz.token_set_ratio(lyrics_clean, row["title_clean"])
            combined = max(score, title_score * 0.8)  # title match weighted slightly lower
            if combined > best_score:
                best_score = combined
                best_row = row

        if best_score < RAPIDFUZZ_THRESHOLD or best_row is None:
            print(f"  Song {song_index}: no match above threshold (best={best_score:.0f})")
            continue

        # Build timestamp HMS
        h = int(start_sec) // 3600
        m = (int(start_sec) % 3600) // 60
        s = int(start_sec) % 60
        ts_hms = f"{h:02}:{m:02}:{s:02}"

        print(f"  Song {song_index}: '{best_row['title']}' (score={best_score:.0f}, ts={ts_hms})")

        results.append({
            "section": section,
            "song_number": int(best_row["number"]),
            "song_title": best_row["title"],
            "song_key": best_row["key"],
            "match_score": int(best_score),
            "timestamp_hms": ts_hms,
            "start_timestamp_sec": start_sec,
        })

    return results
