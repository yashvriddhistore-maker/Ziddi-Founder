"""Free Royalty-Free HD Stock Video Fetcher (Pexels API -> Mixkit Public Free HD -> Local Stock Library)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional

import requests  # type: ignore

from config import ASSETS_DIR

_STORAGE_ROOT = os.getenv("STORAGE_DIR", "").strip()
STOCK_VIDEOS_DIR = (Path(_STORAGE_ROOT) / "stock_videos") if _STORAGE_ROOT else (ASSETS_DIR / "stock_videos")
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# Topic-to-Mixkit slug mapping for spiritual / Vedic / gemstone / temple stock footage
_MIXKIT_SLUGS = {
    "yantra": ["golden", "candle", "temple", "meditation"],
    "shree": ["golden", "candle", "temple", "meditation"],
    "rudraksha": ["meditation", "mountains", "candle", "forest"],
    "moti": ["ocean", "water", "moon", "meditation"],
    "pearl": ["ocean", "water", "moon", "meditation"],
    "default": ["candle", "meditation", "mountains", "golden"],
}


def fetch_mixkit_clip(slug: str, dest: Path, pick_index: int = 0) -> Optional[Path]:
    """Download a royalty-free HD MP4 clip from Mixkit's public free-stock-video catalog."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 80_000:
        return dest

    url = f"https://mixkit.co/free-stock-video/{slug.strip('/')}/"
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=20)
        if not resp.ok:
            return None
        urls = list(dict.fromkeys(re.findall(r"https://assets\.mixkit\.co/videos/[^\"'\s<>]+\.mp4", resp.text)))
        # Prefer HD / medium clips (avoid tiny 100kb thumbnails if larger exists)
        hd = [u for u in urls if "hd" in u.lower() or "medium" in u.lower() or "preview" in u.lower()]
        pool = hd or urls
        if not pool:
            return None
        chosen = pool[pick_index % len(pool)]
        dl = requests.get(chosen, headers=_HEADERS, timeout=45, stream=True)
        dl.raise_for_status()
        tmp = dest.with_suffix(".tmp.mp4")
        with open(tmp, "wb") as fp:
            for chunk in dl.iter_content(65536):
                if chunk:
                    fp.write(chunk)
        if tmp.exists() and tmp.stat().st_size > 80_000:
            tmp.replace(dest)
            return dest
        tmp.unlink(missing_ok=True)
    except Exception:
        pass
    return None


def ensure_stock_video_pack(topic_hint: str = "", count: int = 4, shuffle_seed: int = 0) -> List[Path]:
    """Ensure at least `count` real moving HD stock video (.mp4) clips exist locally for the topic.
    When shuffle_seed > 0 (user clicked Regenerate), pick different clip indices so visuals visibly refresh!
    """
    STOCK_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    hint = (topic_hint or "").lower()
    slugs = list(_MIXKIT_SLUGS["default"])
    for key, s_list in _MIXKIT_SLUGS.items():
        if key != "default" and key in hint:
            slugs = list(s_list)
            break

    # Rotate slug order & pick index when shuffle_seed > 0 so Regenerate fetches genuinely new clips!
    offset = (shuffle_seed % 11) if shuffle_seed else 0
    if offset:
        slugs = slugs[offset % len(slugs):] + slugs[:offset % len(slugs)]

    clips: List[Path] = []
    for idx in range(count):
        slug = slugs[idx % len(slugs)]
        pick_i = idx + offset
        fname = f"stock_{slug}_p{pick_i:02d}.mp4" if offset else f"stock_{slug}_{idx + 1:02d}.mp4"
        dest = STOCK_VIDEOS_DIR / fname
        got = fetch_mixkit_clip(slug, dest, pick_index=pick_i)
        if got and got.exists():
            clips.append(got)

    # Fallback: use any existing .mp4 in assets/stock_videos/ (rotated by offset)
    if len(clips) < count:
        existing = sorted([p for p in STOCK_VIDEOS_DIR.glob("*.mp4") if p.stat().st_size > 80_000])
        if existing and offset:
            existing = existing[offset % len(existing):] + existing[:offset % len(existing)]
        for p in existing:
            if p not in clips:
                clips.append(p)
    return clips[:count] if len(clips) >= count else [clips[i % len(clips)] for i in range(count)] if clips else []


if __name__ == "__main__":
    got = ensure_stock_video_pack("Shree Yantra Maha Meru", count=4)
    for p in got:
        print("STOCK_CLIP:", p.name, round(p.stat().st_size / 1024, 1), "KB")
