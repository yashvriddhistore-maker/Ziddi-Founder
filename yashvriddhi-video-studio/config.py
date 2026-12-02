"""Cloud-ready configuration for Yashvriddhi Video Automation Studio."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Tuple

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False


ROOT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = ROOT_DIR / "assets"
NARRATOR_DIR = ASSETS_DIR / "narrator"
SFX_DIR = ASSETS_DIR / "sfx"

# Brand aesthetic from spec: dark_slate_matte_black, saffron, antique_gold
PALETTE = {
    "bg_dark": "#0F1419",
    "slate": "#1A222C",
    "saffron": "#E67E22",
    "antique_gold": "#D4AF37",
    "ivory": "#F5F2EB",
}

VIDEO_FORMATS: Dict[str, Dict[str, Any]] = {
    "short": {
        "label": "Short (45–60s · 9:16)",
        "aspect": "9:16",
        "resolution": (1080, 1920),
        "min_sec": 45,
        "max_sec": 60,
        "max_talking_points": 2,
    },
    "detailed": {
        "label": "Detailed (2:15–3:00 · 16:9)",
        "aspect": "16:9",
        "resolution": (1920, 1080),
        "min_sec": 135,
        "max_sec": 180,
        "max_talking_points": 4,
    },
}

PIPELINE_STAGES = [
    {"id": "topic_input", "title": "1. Topic Input", "editable": True, "automated": False},
    {"id": "summary_and_chapter_outline", "title": "2. Summary & Chapter Outline", "editable": True, "automated": True},
    {"id": "script", "title": "3. AIDA Script", "editable": True, "automated": True},
    {"id": "storyboard", "title": "4. Storyboard (Story · VFX · SFX)", "editable": True, "automated": True},
    {"id": "voiceover_and_visuals", "title": "5. Voiceover & Visuals", "editable": True, "automated": True},
    {"id": "assembled_video_preview", "title": "6. Assembled Video Preview", "editable": True, "automated": True},
    {"id": "automated_proofreading", "title": "7. Automated Proofreading", "editable": True, "automated": True},
    {"id": "human_final_approval", "title": "8. Human Final Approval (OK)", "editable": True, "automated": False, "gates_auto_posting": True},
    {"id": "auto_posting", "title": "9. Auto-Posting", "editable": False, "automated": True, "requires_approval": True},
]


def find_ffmpeg() -> str:
    path_ffmpeg = shutil.which("ffmpeg")
    if path_ffmpeg:
        return path_ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError("FFmpeg not found. Install system ffmpeg or imageio-ffmpeg.") from exc


def subtitle_font_name() -> str:
    """Use Nirmala UI on Windows, Noto Sans Devanagari on Linux/Docker."""
    if os.name == "nt":
        return "Nirmala UI"
    return "Noto Sans Devanagari"


@dataclass
class NarratorProfile:
    name: str = "Rahul Vats"
    hindi_name: str = "राहुल वत्स"
    role: str = "Yashvriddhi Sanatan & Vedic Heritage Guide"
    voice_locked: bool = True
    voice_hi: str = "hi-IN-MadhurNeural"
    voice_en: str = "en-IN-PrabhatNeural"
    # Slow, calm tempo with measured pauses per spec
    tempo_rate: str = "-6%"
    pitch: str = "-2Hz"
    portrait_rel: str = "assets/narrator/narrator_portrait.png"

    @property
    def portrait_path(self) -> Path:
        p = Path(self.portrait_rel)
        return p if p.is_absolute() else (ROOT_DIR / p)

    def voice_for(self, lang: str) -> str:
        return self.voice_hi if lang.startswith("hi") else self.voice_en

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "hindi_name": self.hindi_name,
            "role": self.role,
            "voice_locked": self.voice_locked,
            "voice_hi": self.voice_hi,
            "voice_en": self.voice_en,
            "tempo_rate": self.tempo_rate,
            "pitch": self.pitch,
            "portrait_exists": self.portrait_path.exists(),
        }


@dataclass
class AppConfig:
    port: int = 8080
    storage_dir: Path = field(default_factory=lambda: ROOT_DIR / "storage")
    public_base_url: str = ""
    brand_name: str = "Yashvriddhi"
    whatsapp_number: str = "919876543210"
    instagram_url: str = ""
    gemini_api_key: str = ""
    openai_api_key: str = ""
    pexels_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    social_post_webhook_url: str = ""
    narrator: NarratorProfile = field(default_factory=NarratorProfile)

    @property
    def outputs_dir(self) -> Path:
        d = self.storage_dir / "outputs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def db_path(self) -> Path:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        return self.storage_dir / "yashvriddhi.db"

    def landing_url_for(self, slug: str) -> str:
        base = self.public_base_url.rstrip("/") if self.public_base_url else ""
        return f"{base}/go/{slug}" if base else f"/go/{slug}"

    @classmethod
    def from_env(cls) -> "AppConfig":
        load_dotenv(ROOT_DIR / ".env")
        storage_raw = os.getenv("STORAGE_DIR", "").strip()
        storage = Path(storage_raw) if storage_raw else (ROOT_DIR / "storage")
        if not storage.is_absolute():
            storage = (ROOT_DIR / storage).resolve()

        narrator = NarratorProfile()
        prof_path = NARRATOR_DIR / "narrator_profile.json"
        if prof_path.exists():
            data = json.loads(prof_path.read_text(encoding="utf-8"))
            narrator = NarratorProfile(
                name=data.get("name", narrator.name),
                hindi_name=data.get("hindi_name", narrator.hindi_name),
                role=data.get("role", narrator.role),
                voice_locked=bool(data.get("voice_locked", True)),
                voice_hi=data.get("voice_hi", narrator.voice_hi),
                voice_en=data.get("voice_en", narrator.voice_en),
                tempo_rate=data.get("tempo_rate", narrator.tempo_rate),
                pitch=data.get("pitch", narrator.pitch),
                portrait_rel=data.get("portrait_rel", narrator.portrait_rel),
            )

        return cls(
            port=int(os.getenv("PORT", "8080")),
            storage_dir=storage,
            public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip(),
            brand_name=os.getenv("BRAND_NAME", "Yashvriddhi").strip(),
            whatsapp_number=os.getenv("WHATSAPP_NUMBER", "919876543210").strip(),
            instagram_url=os.getenv("INSTAGRAM_URL", "").strip(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
            elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", "").strip(),
            elevenlabs_voice_id=os.getenv("ELEVENLABS_VOICE_ID", "").strip(),
            social_post_webhook_url=os.getenv("SOCIAL_POST_WEBHOOK_URL", "").strip(),
            narrator=narrator,
        )
