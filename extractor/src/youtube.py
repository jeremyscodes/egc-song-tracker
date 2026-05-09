"""YouTube interaction via yt-dlp: channel listing, duration, section download."""

import json
import os
import subprocess

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    CHANNEL_URL,
    VIDEO_TITLE_FILTER,
    YTDLP_FORMAT,
    YTDLP_FORMAT_FALLBACK,
    POST_SERVICE_DURATION_SEC,
    TMP_DIR,
)

# Passed to every yt-dlp call: downloads the EJS challenge solver from GitHub
# so YouTube's signature/n-challenge is solved without a browser.
_YTDLP_BASE_ARGS = ["--remote-components", "ejs:github"]


def seconds_to_hms(sec: int) -> str:
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02}:{m:02}:{s:02}"


def get_channel_videos(processed_ids: set[str]) -> list[dict]:
    """
    Fetch flat playlist from channel, filter to 'vid' videos not yet processed.
    Returns list of dicts with: video_id, url, title, upload_date, duration_sec.
    Fetches more than MAX_VIDEOS_PER_RUN so that unavailable/upcoming videos
    don't exhaust the cap before we find enough real ones.
    """
    from config import MAX_VIDEOS_PER_RUN

    print(f"Fetching channel playlist: {CHANNEL_URL}")
    result = subprocess.run(
        ["yt-dlp", "--dump-json", "--flat-playlist", CHANNEL_URL] + _YTDLP_BASE_ARGS,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp flat-playlist failed: {result.stderr.strip()}")

    candidates = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if data.get("_type") != "url":
            continue
        title = data.get("title", "")
        if VIDEO_TITLE_FILTER not in title.lower():
            continue
        if data.get("is_live"):
            continue
        video_id = data.get("id") or data.get("url", "").split("v=")[-1]
        if video_id in processed_ids:
            continue
        candidates.append({
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": title,
            "upload_date": data.get("upload_date", ""),
            "duration_sec": data.get("duration") or 0,
        })
        # Fetch 3× the cap so failures don't drain the queue
        if len(candidates) >= MAX_VIDEOS_PER_RUN * 3:
            break

    # Sort newest first (upload_date is YYYYMMDD string — sorts lexicographically)
    candidates.sort(key=lambda v: v["upload_date"] or "", reverse=True)
    return candidates[:MAX_VIDEOS_PER_RUN]


def get_video_duration(video_url: str) -> int:
    """Return video duration in seconds using yt-dlp --print duration."""
    result = subprocess.run(
        ["yt-dlp", "--print", "duration", "--no-download", video_url] + _YTDLP_BASE_ARGS,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp duration check failed: {result.stderr.strip()}")
    return int(result.stdout.strip())


def get_video_metadata(video_url: str) -> dict:
    """Return full video metadata dict via yt-dlp --dump-json."""
    result = subprocess.run(
        ["yt-dlp", "--dump-json", "--no-playlist", video_url] + _YTDLP_BASE_ARGS,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp metadata failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def download_section(video_url: str, start_hms: str, end_hms: str,
                     output_path: str) -> None:
    """
    Download a time-bounded section of a video to output_path.
    Falls back to YTDLP_FORMAT_FALLBACK on first failure.
    """
    section_spec = f"*{start_hms}-{end_hms}"

    for attempt, fmt in enumerate([YTDLP_FORMAT, YTDLP_FORMAT_FALLBACK]):
        cmd = [
            "yt-dlp",
            "--download-sections", section_spec,
            "-f", fmt,
            "--no-playlist",
            "-o", output_path,
            "--force-overwrites",
            video_url,
        ] + _YTDLP_BASE_ARGS
        print(f"Downloading section {start_hms}-{end_hms} (attempt {attempt + 1}, fmt={fmt})")
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=600,
        )
        if result.returncode == 0 and os.path.exists(output_path):
            print(f"Downloaded to {output_path} ({os.path.getsize(output_path) // 1024}KB)")
            return
        print(f"Download attempt {attempt + 1} failed: {result.stderr.strip()[:300]}")

    raise RuntimeError(f"All download attempts failed for {video_url} [{start_hms}-{end_hms}]")


def download_song_service(video_url: str, video_id: str) -> str:
    """Download first 35 min (song service) to /tmp. Returns local file path."""
    out = os.path.join(TMP_DIR, f"song_service_{video_id}.mp4")
    download_section(video_url, "00:00:00", "00:35:00", out)
    return out


def download_post_service(video_url: str, video_id: str, duration_sec: int) -> str:
    """Download last 15 min (post-service) to /tmp. Returns local file path."""
    start_sec = max(0, duration_sec - POST_SERVICE_DURATION_SEC)
    start_hms = seconds_to_hms(start_sec)
    end_hms = seconds_to_hms(duration_sec)
    out = os.path.join(TMP_DIR, f"post_service_{video_id}.mp4")
    download_section(video_url, start_hms, end_hms, out)
    return out
