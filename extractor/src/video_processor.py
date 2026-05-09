"""Frame extraction from local video files with ImageHash deduplication."""

import subprocess
from io import BytesIO
from typing import Generator

import imagehash
from PIL import Image

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import FPS, FRAME_SCALE, HASH_DISTANCE_THRESHOLD


def _build_ffmpeg_cmd(local_path: str) -> list[str]:
    """
    ffmpeg command that:
    - Crops to bottom half of frame (lyrics are always lower)
    - Scales to FRAME_SCALE
    - Samples at FPS (0.2 = 1 frame per 5 seconds)
    - Outputs PNG frames to stdout pipe
    """
    crop = "crop=in_w:floor(in_h/2):0:floor(in_h/2)"
    scale = f"scale={FRAME_SCALE}"
    return [
        "ffmpeg",
        "-i", local_path,
        "-vf", f"{crop},{scale},fps={FPS}",
        "-f", "image2pipe",
        "-vcodec", "png",
        "-",
    ]


class _PngStreamReader:
    """
    Reads a continuous stream of PNG frames from an ffmpeg stdout pipe.
    Maintains a persistent buffer between reads so frame boundaries are
    handled correctly regardless of chunk size.
    """
    PNG_END = b"IEND\xaeB`\x82"
    CHUNK = 65536  # 64KB

    def __init__(self, process: subprocess.Popen):
        self.process = process
        self._buf = b""

    def read_frame(self) -> Image.Image | None:
        while True:
            idx = self._buf.find(self.PNG_END)
            if idx != -1:
                end = idx + len(self.PNG_END)
                frame_bytes = self._buf[:end]
                self._buf = self._buf[end:]  # keep remainder for next frame
                try:
                    return Image.open(BytesIO(frame_bytes))
                except Exception:
                    # Corrupt frame — skip and keep reading
                    continue

            chunk = self.process.stdout.read(self.CHUNK)
            if not chunk:
                return None  # pipe closed, no more frames
            self._buf += chunk


def extract_unique_frames(local_path: str) -> Generator[tuple[Image.Image, float], None, None]:
    """
    Yield (PIL Image, timestamp_sec) for each unique frame extracted from local_path.
    Deduplication uses ImageHash average_hash with Hamming distance threshold.
    timestamp_sec is estimated from frame index and FPS.
    """
    cmd = _build_ffmpeg_cmd(local_path)
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    reader = _PngStreamReader(process)

    seen_hashes: list[imagehash.ImageHash] = []
    frame_index = 0

    try:
        while True:
            frame_img = reader.read_frame()
            if frame_img is None:
                break

            gray = frame_img.convert("L")
            h = imagehash.average_hash(gray)

            is_dup = any(abs(h - seen) <= HASH_DISTANCE_THRESHOLD for seen in seen_hashes)
            if not is_dup:
                seen_hashes.append(h)
                timestamp_sec = frame_index / FPS
                yield frame_img, timestamp_sec

            frame_index += 1
    finally:
        process.terminate()
        process.wait()
