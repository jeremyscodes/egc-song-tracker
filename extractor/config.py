"""All constants for the EGC Song Tracker extractor."""

import os

# === YouTube ===
CHANNEL_URL = os.environ.get("YOUTUBE_CHANNEL_URL")
MAX_VIDEOS_PER_RUN = 5
VIDEO_TITLE_FILTER = "vid"  # case-insensitive title match

# Section download windows
SONG_SERVICE_START = "00:00:00"
SONG_SERVICE_END = "00:35:00"
POST_SERVICE_DURATION_SEC = 900  # last 15 minutes

# yt-dlp format: lowest quality >= 360p
YTDLP_FORMAT = "worst[height>=360][ext=mp4]/worst[ext=mp4]/worst"
YTDLP_FORMAT_FALLBACK = "bestvideo+bestaudio/best"

# === Frame extraction ===
FPS = 0.2  # one frame every 5 seconds
FRAME_SCALE = "960:270"  # width:height after crop+scale
HASH_DISTANCE_THRESHOLD = 8  # Hamming distance for dedup

# === Gemini ===
GEMINI_MODEL_VISION = "gemini-2.5-flash"
GEMINI_MODEL_CHUNKING = "gemini-2.5-flash"
GEMINI_CONFIDENCE_THRESHOLD = 0.7
GEMINI_MAX_RETRIES = 3

# Hard cap on total Gemini API calls per job run.
# Expected: ~120 vision calls + ~2 chunking calls per video × 5 videos = ~610 max.
# Cap at 800 to allow headroom but stop runaway loops.
# At gemini-2.0-flash pricing (~$0.000315/image), 800 calls ≈ $0.25 worst case.
GEMINI_MAX_CALLS_PER_RUN = 800

# === Song matching ===
RAPIDFUZZ_THRESHOLD = 60  # minimum token_set_ratio score

# === Firestore ===
FIRESTORE_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT")
COLLECTION_PROCESSED_VIDEOS = "processed_videos"
COLLECTION_SONG_PLAYS = "song_plays"
COLLECTION_SONG_STATS = "song_stats"

# Status values
STATUS_PROCESSING = "processing"
STATUS_COMPLETE = "complete"
STATUS_FAILED = "failed"

# === Paths ===
SONGS_CSV_PATH = os.path.join(os.path.dirname(__file__), "data", "songs.csv")
TMP_DIR = "/tmp"

# === Retry / timeout ===
PROCESSING_TIMEOUT_HOURS = 2  # jobs stuck longer than this are retried
