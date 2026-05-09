"""Gemini Vision API: classify frames as lyric/non-lyric and extract text."""

import json
import time
from typing import Optional

from google import genai
from google.genai import types
from PIL import Image

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    GEMINI_MODEL_VISION,
    GEMINI_CONFIDENCE_THRESHOLD,
    GEMINI_MAX_RETRIES,
)

_VISION_PROMPT = """\
You are analyzing a frame from a church service video.
Determine if any text overlay shows SONG LYRICS.

LYRICS: poetic hymn/worship lines, bottom-center overlay, clean legible font.
NOT LYRICS: "John 3:16", sermon points, speaker names, announcements, blank.

Respond JSON only (no markdown):
{"is_lyrics": true|false, "text": "exact text or null", "confidence": 0.0-1.0}"""


def _get_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY environment variable is not set.")
    return genai.Client(api_key=api_key)


def classify_frame(frame_img: Image.Image) -> Optional[dict]:
    """
    Send a PIL Image to Gemini Vision for lyric classification + OCR.
    Returns {"is_lyrics": bool, "text": str|None, "confidence": float}
    or None on total failure after retries.
    """
    client = _get_client()

    for attempt in range(GEMINI_MAX_RETRIES):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL_VISION,
                contents=[_VISION_PROMPT, frame_img],
            )
            raw = (response.text or "").strip()

            # Strip markdown code fences if present
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
                raw = raw.strip()

            result = json.loads(raw)

            if "is_lyrics" not in result or "confidence" not in result:
                raise ValueError(f"Missing fields in response: {result}")

            return result

        except Exception as e:
            wait = 2 ** attempt
            print(f"Gemini Vision attempt {attempt + 1} failed: {e}. Retrying in {wait}s...")
            time.sleep(wait)

    print("Gemini Vision failed after all retries.")
    return None


def is_lyric_frame(frame_img: Image.Image) -> tuple[bool, Optional[str]]:
    """
    Classify a frame. Returns (is_lyrics, text).
    text is None if not lyrics or classification failed.
    """
    result = classify_frame(frame_img)
    if result is None:
        return False, None

    if result.get("confidence", 0) < GEMINI_CONFIDENCE_THRESHOLD:
        return False, None

    if result.get("is_lyrics"):
        return True, result.get("text")

    return False, None
