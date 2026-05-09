"""
EGC Song Tracker — Extractor Job Entry Point.

Job flow:
1. Get processed video IDs from Firestore
2. Fetch channel playlist, filter unprocessed 'vid' videos (cap 5)
3. For each video:
   a. Mark processing
   b. Get duration
   c. Download song service + post-service sections to /tmp
   d. Extract + dedup frames
   e. Classify each frame with Gemini Vision
   f. Match songs with Gemini + RapidFuzz
   g. Save song_plays to Firestore
   h. Mark complete
4. Rebuild song_stats aggregate
"""

import os
import sys

# Ensure extractor root is on path (for config.py) and src/ for modules
_root = os.path.dirname(__file__)
sys.path.insert(0, _root)

from src.firestore_client import (
    get_client,
    get_processed_video_ids,
    mark_processing,
    mark_complete,
    mark_failed,
    save_song_play,
    rebuild_song_stats,
)
from src.youtube import (
    get_channel_videos,
    get_video_duration,
    get_video_metadata,
    download_song_service,
    download_post_service,
)
from src.video_processor import extract_unique_frames
from src.gemini_client import is_lyric_frame
from src.song_matcher import match_songs, load_song_database
from config import GEMINI_MAX_CALLS_PER_RUN


class GeminiCallLimitError(Exception):
    pass


class _CallCounter:
    def __init__(self, limit: int):
        self.count = 0
        self.limit = limit

    def increment(self):
        self.count += 1
        if self.count > self.limit:
            raise GeminiCallLimitError(
                f"Gemini call limit reached ({self.limit}). "
                "Aborting to prevent unexpected charges."
            )


def process_section(local_path: str, section: str, video_url: str,
                    counter: _CallCounter) -> list[dict]:
    """Extract frames, classify with Gemini, return lyric frames."""
    lyric_frames = []
    frame_count = 0
    lyric_count = 0

    print(f"  Extracting frames from {local_path}...")
    for frame_img, timestamp_sec in extract_unique_frames(local_path):
        frame_count += 1
        counter.increment()  # count before calling — raises if over limit
        is_lyric, text = is_lyric_frame(frame_img)
        if is_lyric and text:
            lyric_frames.append({"timestamp_sec": timestamp_sec, "text": text})
            lyric_count += 1

    print(f"  {frame_count} unique frames → {lyric_count} lyric frames (total Gemini calls: {counter.count})")
    return lyric_frames


def run():
    db = get_client()
    counter = _CallCounter(GEMINI_MAX_CALLS_PER_RUN)

    print("=== EGC Song Tracker Extractor ===")
    print(f"Gemini call limit: {GEMINI_MAX_CALLS_PER_RUN}")

    # Step 1: get already-processed IDs
    processed_ids = get_processed_video_ids(db)
    print(f"Already processed: {len(processed_ids)} videos")

    # Step 2: fetch unprocessed videos
    videos = get_channel_videos(processed_ids)
    print(f"Found {len(videos)} unprocessed video(s) to process")

    if not videos:
        print("Nothing to do.")
        return

    # Pre-load song database once
    df = load_song_database()
    print(f"Song database loaded: {len(df)} songs")

    processed_count = 0
    song_count = 0

    for video in videos:
        video_id = video["video_id"]
        video_url = video["url"]
        title = video["title"]
        upload_date = video.get("upload_date", "19700101")

        print(f"\n--- Processing: {title} ---")

        song_service_path = None
        post_service_path = None

        try:
            # Get full metadata for upload_date + duration if missing
            if not upload_date or not video.get("duration_sec"):
                meta = get_video_metadata(video_url)
                upload_date = meta.get("upload_date", upload_date) or upload_date
                duration_sec = meta.get("duration", 0) or 0
            else:
                duration_sec = video["duration_sec"]
                if not duration_sec:
                    duration_sec = get_video_duration(video_url)

            print(f"  Duration: {duration_sec}s ({duration_sec/60:.1f}min), uploaded: {upload_date}")

            # Mark processing
            mark_processing(db, video_id, title, video_url, upload_date, duration_sec)

            # Download sections
            print("  Downloading song service section (0:00-0:35)...")
            song_service_path = download_song_service(video_url, video_id)

            print(f"  Downloading post-service section (last 15 min)...")
            post_service_path = download_post_service(video_url, video_id, duration_sec)

            # Process song service
            print("  --- Song Service ---")
            ss_lyric_frames = process_section(song_service_path, "song_service", video_url, counter)
            counter.increment()  # chunking call
            ss_matches = match_songs(ss_lyric_frames, "song_service", video_url, df)

            # Process post-service
            print("  --- Post-Service ---")
            ps_lyric_frames = process_section(post_service_path, "post_service", video_url, counter)
            counter.increment()  # chunking call
            ps_matches = match_songs(ps_lyric_frames, "post_service", video_url, df)

            # Save to Firestore
            all_matches = ss_matches + ps_matches
            for match in all_matches:
                save_song_play(
                    db=db,
                    video_id=video_id,
                    video_title=title,
                    upload_date=upload_date,
                    section=match["section"],
                    song_number=match["song_number"],
                    song_title=match["song_title"],
                    song_key=match["song_key"],
                    match_score=match["match_score"],
                    timestamp_hms=match["timestamp_hms"],
                    video_url=video_url,
                )

            mark_complete(db, video_id, song_service_start_sec=0,
                          post_service_start_sec=max(0, duration_sec - 900))

            song_count += len(all_matches)
            processed_count += 1
            print(f"  Done: {len(ss_matches)} song service + {len(ps_matches)} post-service songs")

        except GeminiCallLimitError as e:
            print(f"\n  HARD STOP: {e}")
            try:
                mark_failed(db, video_id, str(e))
            except Exception:
                pass
            break  # stop processing further videos

        except Exception as e:
            print(f"  ERROR processing {title}: {e}")
            try:
                mark_failed(db, video_id, str(e))
            except Exception:
                pass

        finally:
            # Always clean up temp files
            for path in [song_service_path, post_service_path]:
                if path and os.path.exists(path):
                    os.remove(path)
                    print(f"  Deleted temp file: {path}")

    # Step 4: rebuild song_stats aggregate
    if processed_count > 0:
        print("\nRebuilding song_stats aggregate...")
        rebuild_song_stats(db)

    print(f"\n=== Done: {processed_count} videos, {song_count} songs matched ===")


if __name__ == "__main__":
    run()
