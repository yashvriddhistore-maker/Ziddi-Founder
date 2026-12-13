"""Stage 5: Locked Slow-Tempo Voiceover, Story-Synced Visuals (Stock/AI/Layered), and Subtle SFX Bank."""

from __future__ import annotations

import asyncio
import math
import random
import re
import shutil
import struct
import subprocess
import wave
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

from config import ASSETS_DIR, AppConfig, SFX_DIR, VIDEO_FORMATS, find_ffmpeg


# ---------------------------------------------------------------------------
# Subtle Non-Intrusive SFX Bank (Refined & Respectful)
# ---------------------------------------------------------------------------

def ensure_sfx_bank() -> Dict[str, Path]:
    """Generate subtle, refined WAV SFX once inside assets/sfx/."""
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    whoosh_p = SFX_DIR / "soft_whoosh.wav"
    pulse_p = SFX_DIR / "chapter_pulse.wav"
    amb_p = SFX_DIR / "calm_ambience.wav"

    sr = 44100

    if not whoosh_p.exists():
        dur = 0.48
        n = int(sr * dur)
        rng = random.Random(42)
        lp = 0.0
        with wave.open(str(whoosh_p), "w") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(n):
                t = i / sr
                env = math.sin(math.pi * (t / dur)) ** 2
                # Warm low-pass filtered air swell (non-intrusive)
                white = rng.uniform(-1.0, 1.0)
                lp = 0.94 * lp + 0.06 * white
                val = int(max(-1.0, min(1.0, lp * env * 0.45)) * 32767)
                buf.extend(struct.pack("<hh", val, val))
            wf.writeframes(bytes(buf))

    if not pulse_p.exists():
        dur = 0.85
        n = int(sr * dur)
        with wave.open(str(pulse_p), "w") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(n):
                t = i / sr
                env = min(1.0, t / 0.08) * math.exp(-3.4 * t)
                sig = (0.65 * math.sin(2 * math.pi * 72.0 * t) + 0.35 * math.sin(2 * math.pi * 108.0 * t)) * env * 0.42
                val = int(max(-1.0, min(1.0, sig)) * 32767)
                buf.extend(struct.pack("<hh", val, val))
            wf.writeframes(bytes(buf))

    if not amb_p.exists():
        dur = 20.0
        n = int(sr * dur)
        with wave.open(str(amb_p), "w") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(n):
                t = i / sr
                fade = min(1.0, t / 1.5) * min(1.0, (dur - t) / 1.5)
                lfo = 0.86 + 0.14 * math.sin(2 * math.pi * 0.18 * t)
                # Warm meditative tanpura-style ambient bed (C-G-C-E)
                sig = (
                    0.36 * math.sin(2 * math.pi * 130.81 * t)
                    + 0.24 * math.sin(2 * math.pi * 196.00 * t)
                    + 0.16 * math.sin(2 * math.pi * 261.63 * t)
                    + 0.08 * math.sin(2 * math.pi * 329.63 * t + 0.3)
                ) * 0.24 * fade * lfo
                val = int(max(-1.0, min(1.0, sig)) * 32767)
                buf.extend(struct.pack("<hh", val, val))
            wf.writeframes(bytes(buf))

    return {"soft_whoosh": whoosh_p, "chapter_pulse": pulse_p, "calm_ambience": amb_p}


# ---------------------------------------------------------------------------
# Voiceover (Locked Slow Tempo with Natural Pauses)
# ---------------------------------------------------------------------------

def probe_audio_duration(path: Path, ffmpeg_exe: str) -> float:
    proc = subprocess.run([ffmpeg_exe, "-i", str(path)], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return 12.0


async def _edge_tts_save(text: str, voice: str, rate: str, pitch: str, out_mp3: Path, retries: int = 3) -> None:
    import edge_tts  # type: ignore

    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
            await comm.save(str(out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                return
        except Exception as exc:
            last_exc = exc
        if attempt < retries:
            await asyncio.sleep(1.4 * attempt)
    if last_exc:
        raise last_exc


def _offline_calm_wav(duration: float, out_wav: Path) -> None:
    sr = 44100
    n = int(max(3.5, duration) * sr)
    with wave.open(str(out_wav), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 0.3) * min(1.0, (duration - t) / 0.35)
            sig = 0.06 * env * math.sin(2 * math.pi * 196.0 * t)
            buf.extend(struct.pack("<h", int(max(-1.0, min(1.0, sig)) * 32767)))
        wf.writeframes(bytes(buf))


def generate_voiceovers(
    scenes: List[Dict[str, Any]],
    audio_dir: Path,
    language: str,
    cfg: AppConfig,
    offline_mode: bool = False,
    voice_mode: str = "fast",
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> List[Tuple[Path, float]]:
    """Generate slow-tempo locked narrator audio (supports local XTTS-v2 cloned voice or fast neural TTS)."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = find_ffmpeg()
    voice = cfg.narrator.voice_for(language)
    rate = cfg.narrator.tempo_rate
    pitch = cfg.narrator.pitch
    results: List[Tuple[Path, float]] = []

    for idx, scene in enumerate(scenes, start=1):
        text = (scene.get("narration") or scene.get("subtitle") or "").strip()
        clone_wav = audio_dir / f"scene_{idx:02d}_clone.wav"
        raw_mp3 = audio_dir / f"scene_{idx:02d}_raw.mp3"
        raw_wav = audio_dir / f"scene_{idx:02d}_raw.wav"
        norm_wav = audio_dir / f"scene_{idx:02d}.wav"

        # Reuse locked/custom Part 1 audio if already prepared on disk
        if norm_wav.exists() and norm_wav.stat().st_size > 2000:
            dur = max(3.5, probe_audio_duration(norm_wav, ffmpeg_exe))
            results.append((norm_wav, dur))
            if progress_cb:
                progress_cb(idx, len(scenes))
            continue

        src: Path | None = None
        if voice_mode == "cloned" or voice_mode.startswith("voice:"):
            if clone_wav.exists() and clone_wav.stat().st_size > 1000:
                src = clone_wav
            else:
                try:
                    from engine.local_voice_clone import resolve_voice_sample, synthesize_cloned_speech

                    spk_wav = resolve_voice_sample(voice_mode)
                    synthesize_cloned_speech(text=text, out_wav=clone_wav, language=language, speaker_wav=spk_wav)
                    src = clone_wav
                except Exception as exc:
                    print(f"[Voice] Local clone failed on scene {idx} ({exc}); falling back to neural voice.")

        if src is None and raw_mp3.exists() and raw_mp3.stat().st_size > 1000:
            src = raw_mp3
        elif src is None and not offline_mode and cfg.elevenlabs_api_key and cfg.elevenlabs_voice_id:
            try:
                import requests  # type: ignore

                resp = requests.post(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{cfg.elevenlabs_voice_id}",
                    headers={"xi-api-key": cfg.elevenlabs_api_key, "Content-Type": "application/json"},
                    json={"text": text, "model_id": "eleven_multilingual_v2", "voice_settings": {"stability": 0.65, "similarity_boost": 0.8}},
                    timeout=60,
                )
                resp.raise_for_status()
                raw_mp3.write_bytes(resp.content)
                src = raw_mp3
            except Exception as exc:
                print(f"[Voice] ElevenLabs failed on scene {idx}: {exc}")

        if src is None and not offline_mode:
            try:
                asyncio.run(_edge_tts_save(text, voice, rate, pitch, raw_mp3))
                src = raw_mp3
            except Exception as exc:
                print(f"[Voice] edge-tts fallback on scene {idx}: {exc}")

        if src is None:
            est = float(scene.get("target_duration_sec", 14))
            _offline_calm_wav(est, raw_wav)
            src = raw_wav

        # Natural 0.65s calm pause + subtle warm room tone
        subprocess.run(
            [
                ffmpeg_exe,
                "-y",
                "-i",
                str(src),
                "-af",
                "aecho=0.8:0.88:24:0.10,apad=pad_dur=0.65",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(norm_wav),
            ],
            check=True,
            capture_output=True,
        )
        dur = max(3.5, probe_audio_duration(norm_wav, ffmpeg_exe))
        results.append((norm_wav, dur))
        if progress_cb:
            progress_cb(idx, len(scenes))

    return results


# ---------------------------------------------------------------------------
# Story-Synced Visuals (Pexels Stock API -> Gemini Imagen -> Layered OM SHREE Art)
# ---------------------------------------------------------------------------

def _fit_cover(img: Image.Image, res: Tuple[int, int]) -> Image.Image:
    tw, th = res
    iw, ih = img.size
    scale = max(tw / iw, th / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    r = img.resize((nw, nh), Image.Resampling.LANCZOS)
    return r.crop(((nw - tw) // 2, (nh - th) // 2, (nw + tw) // 2, (nh + th) // 2)).convert("RGB")


def _fetch_pexels_photo(query: str, out_path: Path, res: Tuple[int, int], api_key: str) -> bool:
    import requests  # type: ignore

    orientation = "portrait" if res[1] > res[0] else "landscape"
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": api_key},
            params={"query": query, "per_page": 1, "orientation": orientation},
            timeout=15,
        )
        r.raise_for_status()
        photos = r.json().get("photos") or []
        if not photos:
            return False
        img_url = photos[0]["src"]["large2x"]
        img_resp = requests.get(img_url, timeout=20)
        img_resp.raise_for_status()
        _fit_cover(Image.open(BytesIO(img_resp.content)), res).save(out_path)
        return True
    except Exception:
        return False


def _render_layered_omshree_scene(scene: Dict[str, Any], out_path: Path, res: Tuple[int, int], seed: int) -> None:
    """Render Dark Slate / Matte Black + Saffron + Antique Gold layered depth visual (foreground/midground/background)."""
    w, h = res
    rng = random.Random(seed * 9973)

    # Background: Dark slate / matte black subtle vertical gradient
    img = Image.new("RGB", (w, h), (15, 20, 25))
    px = img.load()
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(14 + 14 * t)
        g = int(18 + 14 * t)
        b = int(24 + 16 * (1 - t))
        for x in range(w):
            px[x, y] = (r, g, b)

    canvas = img.convert("RGBA")

    # Midground: Warm saffron + antique gold rim-light halo
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy = w // 2, int(h * 0.44)
    rad = int(min(w, h) * 0.38)
    saffron = (230, 126, 34)
    gold = (212, 175, 55)
    gd.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(*saffron, 42))
    gd.ellipse((cx - int(rad * 0.65), cy - int(rad * 0.65), cx + int(rad * 0.65), cy + int(rad * 0.65)), fill=(*gold, 52))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(32, min(w, h) // 20)))
    canvas = Image.alpha_composite(canvas, glow)

    # Distant Himalayan / sacred silhouette horizon for depth separation
    horizon = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    hd = ImageDraw.Draw(horizon)
    base_y = int(h * 0.72)
    pts = [(0, h), (0, base_y)]
    steps = 8
    for i in range(1, steps):
        mx = int(w * i / steps)
        my = base_y - rng.randint(25, int(h * 0.14))
        pts.append((mx, my))
    pts.extend([(w, base_y), (w, h)])
    hd.polygon(pts, fill=(10, 14, 19, 210))
    canvas = Image.alpha_composite(canvas, horizon)

    # Sacred geometric antique-gold rings + refined center emblem
    d = ImageDraw.Draw(canvas)
    for mult, alpha in [(0.27, 70), (0.22, 120), (0.16, 170)]:
        rr = int(min(w, h) * mult)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(*gold, alpha), width=2)

    # Foreground: Subtle antique-gold floating energy particles (restraint rule)
    for _ in range(95):
        sx, sy = rng.randint(0, w - 1), rng.randint(0, h - 1)
        sr = rng.choice([1, 1, 2, 2, 3])
        col = (*gold, rng.randint(85, 210)) if rng.random() > 0.35 else (*saffron, rng.randint(70, 175))
        d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=col)

    # Bottom contrast scrim for safe-zone subtitles
    scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    start_y = int(h * 0.64)
    for y in range(start_y, h):
        a = int(205 * ((y - start_y) / max(1, h - start_y)))
        sd.line((0, y, w, y), fill=(9, 12, 16, a))
    canvas = Image.alpha_composite(canvas, scrim)
    canvas.convert("RGB").save(out_path, quality=94)


def _fetch_pexels_video(query: str, out_path: Path, res: Tuple[int, int], api_key: str, shuffle_seed: int = 0) -> bool:
    """Download a moving HD stock video clip (.mp4) from Pexels Videos API."""
    import requests  # type: ignore

    orientation = "portrait" if res[1] > res[0] else "landscape"
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": api_key},
            params={"query": query, "per_page": 10, "orientation": orientation},
            timeout=15,
        )
        r.raise_for_status()
        videos = r.json().get("videos") or []
        if videos and shuffle_seed:
            shift = shuffle_seed % len(videos)
            videos = videos[shift:] + videos[:shift]
        for vid in videos:
            files = sorted(
                [f for f in (vid.get("video_files") or []) if f.get("file_type") == "video/mp4" and f.get("link")],
                key=lambda f: abs((f.get("width") or 1280) - res[0]),
            )
            if not files:
                continue
            resp = requests.get(files[0]["link"], timeout=30, stream=True)
            resp.raise_for_status()
            with open(out_path, "wb") as fp:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fp.write(chunk)
            if out_path.exists() and out_path.stat().st_size > 50_000:
                return True
        return False
    except Exception:
        return False


def _pick_library_media(topic_hint: str, count: int) -> List[Path]:
    """Select ONLY strictly topic-relevant visuals from assets/media_library (NEVER mix Yantra/Moti into Rudraksha!)."""
    lib_dir = ASSETS_DIR / "media_library"
    if not lib_dir.exists():
        return []

    all_files = sorted(
        [p for p in lib_dir.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".mp4")]
    )
    if not all_files:
        return []

    hint = (topic_hint or "").lower()
    is_yantra = any(k in hint for k in ("yantra", "यंत्र", "shree yantra", "shri yantra", "श्रीयंत्र", "meru", "मेरु", "vidya", "विद्या"))
    is_pearl = any(k in hint for k in ("moti", "मोती", "pearl", "kark", "कर्क", "cancer", "moon", "चंद्र"))
    is_rudraksha = any(k in hint for k in ("rudraksha", "रुद्राक्ष", "mukhi", "मुखी"))

    # Strict exclusion keywords so off-topic items NEVER leak into a video!
    excluded_tokens: List[str] = []
    if is_rudraksha and not is_yantra:
        excluded_tokens.extend(["yantra", "meru"])
    if is_rudraksha and not is_pearl:
        excluded_tokens.extend(["pearl", "moti", "cancer"])
    if is_yantra and not is_pearl:
        excluded_tokens.extend(["pearl", "moti", "cancer", "rudraksha"])
    if is_pearl and not is_yantra:
        excluded_tokens.extend(["yantra", "meru"])

    safe_files = [
        p for p in all_files
        if not any(tok in p.name.lower() for tok in excluded_tokens)
    ]
    if not safe_files:
        return []

    if is_yantra:
        preferred = ["scene_03_yantra_intro.png", "shree_meru_yantra_poster.png", "scene_05_yantra_transition.png", "scene_01_genesis.png", "scene_02_sage.png", "05_spiritual_outro.jpg"]
    elif is_pearl:
        preferred = ["02_natural_pearl.jpg", "04_pearl_ring.jpg", "01_cancer_cosmic.jpg", "05_spiritual_outro.jpg", "scene_02_sage.png"]
    else:
        # Rudraksha / general divine: strictly neutral divine scenes only (NO yantra, NO pearl!)
        preferred = ["scene_01_genesis.png", "scene_02_sage.png", "05_spiritual_outro.jpg"]

    by_name = {p.name.lower(): p for p in safe_files}
    ordered: List[Path] = []
    for name in preferred:
        p = by_name.get(name.lower())
        if p and p not in ordered:
            ordered.append(p)
    for p in safe_files:
        if p not in ordered:
            ordered.append(p)

    return [ordered[i % len(ordered)] for i in range(count)] if ordered else []


def _prepare_real_image(src_path: Path, out_path: Path, res: Tuple[int, int]) -> bool:
    """Fit a real high-res image to exact frame size + subtle bottom scrim for crisp Devanagari subtitles."""
    try:
        base = _fit_cover(Image.open(src_path), res).convert("RGBA")
        w, h = res
        scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        start_y = int(h * 0.68)
        for y in range(start_y, h):
            a = int(165 * ((y - start_y) / max(1, h - start_y)))
            sd.line((0, y, w, y), fill=(8, 10, 14, a))
        out = Image.alpha_composite(base, scrim).convert("RGB")
        out.save(out_path, quality=94)
        return True
    except Exception:
        return False


def _prepare_varied_product_frame(src_path: Path, out_path: Path, res: Tuple[int, int], style_idx: int = 0) -> bool:
    """Create varied, high-trust editorial product frames (full-bleed, gold-bordered showcase card, or soft spotlight) — NEVER a cheap repeating circle!"""
    try:
        w, h = res
        raw_im = Image.open(src_path).convert("RGB")
        mode = style_idx % 3

        if mode == 0:
            # Style 0: Clean full-bleed cover with subtle warm contrast scrim at bottom
            base = _fit_cover(raw_im, res).convert("RGBA")
        elif mode == 1:
            # Style 1: Deep blurred backdrop + crisp rounded antique-gold bordered showcase frame
            bg = _fit_cover(raw_im, res).filter(ImageFilter.GaussianBlur(radius=max(18, min(w, h) // 36))).convert("RGBA")
            dark = Image.new("RGBA", (w, h), (12, 16, 22, 165))
            base = Image.alpha_composite(bg, dark)
            # Fit product cleanly inside a generous rounded card (no harsh circle!)
            card_w = int(w * (0.78 if h > w else 0.56))
            card_h = int(h * (0.48 if h > w else 0.68))
            card_im = _fit_cover(raw_im, (card_w, card_h)).convert("RGBA")
            mask = Image.new("L", (card_w, card_h), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, card_w - 1, card_h - 1), radius=28, fill=255)
            cx = (w - card_w) // 2
            cy = int(h * 0.16) if h > w else int((h - card_h) * 0.42)
            base.paste(card_im, (cx, cy), mask)
            ImageDraw.Draw(base).rounded_rectangle(
                (cx - 2, cy - 2, cx + card_w + 2, cy + card_h + 2),
                radius=30,
                outline=(212, 175, 55, 225),
                width=4,
            )
        else:
            # Style 2: Soft feathered spotlight cutout on deep divine warm-slate canvas
            bg = Image.new("RGBA", (w, h), (14, 18, 24, 255))
            glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow)
            rad = int(min(w, h) * 0.44)
            gd.ellipse((w // 2 - rad, int(h * 0.44) - rad, w // 2 + rad, int(h * 0.44) + rad), fill=(212, 175, 55, 55))
            glow = glow.filter(ImageFilter.GaussianBlur(radius=42))
            base = Image.alpha_composite(bg, glow)
            # Feathered soft-edge product showcase
            box_w = int(w * (0.82 if h > w else 0.62))
            box_h = int(h * (0.50 if h > w else 0.72))
            prod = _fit_cover(raw_im, (box_w, box_h)).convert("RGBA")
            fmask = Image.new("L", (box_w, box_h), 0)
            ImageDraw.Draw(fmask).rounded_rectangle((18, 18, box_w - 19, box_h - 19), radius=48, fill=255)
            fmask = fmask.filter(ImageFilter.GaussianBlur(radius=14))
            px = (w - box_w) // 2
            py = int(h * 0.14) if h > w else int((h - box_h) * 0.40)
            base.paste(prod, (px, py), fmask)

        # Subtle bottom scrim for crisp Hindi subtitles
        scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        start_y = int(h * 0.68)
        for y in range(start_y, h):
            a = int(175 * ((y - start_y) / max(1, h - start_y)))
            sd.line((0, y, w, y), fill=(8, 10, 14, a))
        out = Image.alpha_composite(base, scrim).convert("RGB")
        out.save(out_path, quality=94)
        return True
    except Exception:
        return False


def generate_visuals(
    scenes: List[Dict[str, Any]],
    images_dir: Path,
    format_key: str,
    cfg: AppConfig,
    offline_mode: bool = False,
    topic_hint: str = "",
    progress_cb: Optional[Callable[[int, int], None]] = None,
    shuffle_seed: int = 0,
    cta_url: str = "",
) -> List[Path]:
    images_dir.mkdir(parents=True, exist_ok=True)
    res = VIDEO_FORMATS[format_key]["resolution"]
    paths: List[Path] = []
    library_picks = _pick_library_media(topic_hint, len(scenes))
    if library_picks and shuffle_seed:
        shift = shuffle_seed % len(library_picks)
        library_picks = library_picks[shift:] + library_picks[:shift]

    # 0) Extract real product photos from the user's Landing Page URL if provided!
    lp_photos: List[Path] = []
    if not offline_mode and cta_url:
        try:
            from engine.topic_researcher import extract_landing_page_images

            lp_dir = images_dir / "_lp_products"
            existing_lp = sorted(lp_dir.glob("lp_product_*.png")) if lp_dir.exists() else []
            lp_photos = existing_lp or extract_landing_page_images(cta_url, lp_dir, max_images=6)
            if lp_photos and shuffle_seed:
                sh = shuffle_seed % len(lp_photos)
                lp_photos = lp_photos[sh:] + lp_photos[:sh]
        except Exception:
            lp_photos = []

    # Fetch / reuse real moving HD stock video clips (.mp4) as primary visual layer
    # Skip Mixkit scraping if Pexels API key is configured (avoids redundant slow downloads)
    stock_clips: List[Path] = []
    try:
        from engine.stock_video_fetcher import STOCK_VIDEOS_DIR, ensure_stock_video_pack

        if not offline_mode and not cfg.pexels_api_key:
            stock_clips = ensure_stock_video_pack(topic_hint, count=len(scenes), shuffle_seed=shuffle_seed)
        else:
            for sv_dir in (STOCK_VIDEOS_DIR, ASSETS_DIR / "stock_videos"):
                if sv_dir.exists():
                    found = sorted([p for p in sv_dir.glob("*.mp4") if p.stat().st_size > 80_000])
                    if found:
                        if shuffle_seed:
                            sh = shuffle_seed % len(found)
                            found = found[sh:] + found[:sh]
                        stock_clips = [found[i % len(found)] for i in range(len(scenes))]
                        break
    except Exception:
        stock_clips = []

    for idx, scene in enumerate(scenes, start=1):
        out_png = images_dir / f"scene_{idx:02d}.png"
        out_mp4 = images_dir / f"scene_{idx:02d}.mp4"
        query = scene.get("stock_query") or scene.get("visual_prompt") or topic_hint or "sacred temple golden light"

        # 0) Reuse locked / custom-uploaded Part 2 scene visual if already present
        if out_png.exists() and out_png.stat().st_size > 5_000:
            paths.append(out_png)
            if progress_cb:
                progress_cb(idx, len(scenes))
            continue
        if out_mp4.exists() and out_mp4.stat().st_size > 20_000:
            paths.append(out_mp4)
            if progress_cb:
                progress_cb(idx, len(scenes))
            continue

        # 0B) Interleave real Landing Page product photos on alternating scenes (varied editorial frames, NO cheap circles!)
        if lp_photos and (idx % 2 == 1 or not stock_clips):
            lp_src = lp_photos[(idx // 2 + shuffle_seed) % len(lp_photos)]
            if _prepare_varied_product_frame(lp_src, out_png, res, style_idx=idx + shuffle_seed):
                paths.append(out_png)
                if progress_cb:
                    progress_cb(idx, len(scenes))
                continue

        # 1) Moving HD stock video clip via Pexels API if configured
        if not offline_mode and cfg.pexels_api_key:
            if _fetch_pexels_video(query, out_mp4, res, cfg.pexels_api_key, shuffle_seed=shuffle_seed + idx):
                paths.append(out_mp4)
                if progress_cb:
                    progress_cb(idx, len(scenes))
                continue

        # 2) Real moving HD stock video (.mp4) from Mixkit / local stock_videos pack
        if idx - 1 < len(stock_clips) and stock_clips[idx - 1].exists():
            shutil.copy2(stock_clips[idx - 1], out_mp4)
            paths.append(out_mp4)
            if progress_cb:
                progress_cb(idx, len(scenes))
            continue

        # 3) Topic-matched real high-res media from assets/media_library
        if idx - 1 < len(library_picks):
            lib_src = library_picks[idx - 1]
            if lib_src.suffix.lower() == ".mp4":
                shutil.copy2(lib_src, out_mp4)
                paths.append(out_mp4)
                if progress_cb:
                    progress_cb(idx, len(scenes))
                continue
            if _prepare_real_image(lib_src, out_png, res):
                paths.append(out_png)
                if progress_cb:
                    progress_cb(idx, len(scenes))
                continue

        # 4) Layered OM SHREE art fallback (only if library is empty)
        _render_layered_omshree_scene(scene, out_png, res, seed=idx + shuffle_seed)
        paths.append(out_png)
        if progress_cb:
            progress_cb(idx, len(scenes))

    return paths
