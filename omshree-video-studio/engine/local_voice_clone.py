"""Local Offline Hindi & English Voice Cloning (XTTS-v2) for OM SHREE Studio."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional

from config import ROOT_DIR

_MODEL_CACHE = None
_MODEL_NAME = "tts_models/multilingual/multi-dataset/xtts_v2"


VOICES_DIR = ROOT_DIR / "assets" / "narrator" / "voices"


def get_reference_wav() -> Path:
    ref = ROOT_DIR / "assets" / "narrator" / "voice_sample_ref.wav"
    if ref.exists():
        return ref
    raise FileNotFoundError(f"Narrator voice reference WAV not found: {ref}")


def list_voice_samples() -> List[dict]:
    """List default Rahul Vats voice + any custom male/female voice samples in assets/narrator/voices/."""
    items: List[dict] = []
    default_ref = ROOT_DIR / "assets" / "narrator" / "voice_sample_ref.wav"
    if default_ref.exists():
        items.append({"key": "cloned", "label": "🎙️ Rahul Vats (Default Cloned Voice)", "path": str(default_ref)})
    if VOICES_DIR.exists():
        for wav in sorted(VOICES_DIR.glob("*.wav")):
            if wav.stat().st_size > 2000:
                nice = wav.stem.replace("_", " ").replace("-", " ").title()
                items.append({"key": f"voice:{wav.stem}", "label": f"🎙️ {nice} (Cloned Sample)", "path": str(wav)})
    return items


def resolve_voice_sample(voice_mode: str) -> Optional[Path]:
    """Resolve voice_mode ('cloned' or 'voice:<stem>') to its reference .wav path."""
    vm = (voice_mode or "").strip()
    if vm.startswith("voice:"):
        stem = Path(vm.split(":", 1)[1]).stem
        cand = VOICES_DIR / f"{stem}.wav"
        if cand.exists():
            return cand
    if vm == "cloned":
        try:
            return get_reference_wav()
        except FileNotFoundError:
            pass
    return None


def is_local_clone_available() -> bool:
    try:
        import TTS  # noqa: F401
        import soundfile  # noqa: F401
        return get_reference_wav().exists()
    except Exception:
        return False


_HI_PHONETIC_MAP = [
    (r"\(sample test\)", ""),
    (r"\bsample test\b", ""),
    (r"\bom\s*shree\b", "ओम श्री"),
    (r"\bmaha\s*meru\b", "महा मेरु"),
    (r"\bshree\s*yantra\b", "श्री यंत्र"),
    (r"\bshri\s*yantra\b", "श्री यंत्र"),
    (r"\bshree\s*vidya\b", "श्री विद्या"),
    (r"\bshri\s*vidya\b", "श्री विद्या"),
    (r"\bsacred\s*geometry\b", "पवित्र ज्यामिति"),
    (r"\bshuddh\s*tamba\b", "शुद्ध तांबा"),
    (r"\bsudh\s*tambae?\b", "शुद्ध तांबे"),
    (r"\bnepali\s*rudraksha\b", "नेपाली रुद्राक्ष"),
    (r"\bauthentic\b", "प्रामाणिक"),
    (r"\brudraksha\b", "रुद्राक्ष"),
    (r"\byantra\b", "यंत्र"),
    (r"\bshree\b", "श्री"),
    (r"\bshri\b", "श्री"),
    (r"\bmaha\b", "महा"),
    (r"\bmeru\b", "मेरु"),
    (r"\bvedic\b", "वैदिक"),
    (r"\bparampara\b", "परंपरा"),
    (r"\bshastra\b", "शास्त्र"),
    (r"\bgranth\b", "ग्रंथ"),
    (r"\bvidya\b", "विद्या"),
    (r"\bsadhna\b", "साधना"),
    (r"\bsahna\b", "साधना"),
    (r"\btamba\b", "तांबा"),
    (r"\bpanchdhatu\b", "पंचधातु"),
    (r"\bmoti\b", "मोती"),
    (r"\bpearl\b", "मोती"),
    (r"\bnepal\b", "नेपाल"),
    (r"\bindonesia\b", "इंडोनेशिया"),
    (r"\bshiv\s*puran\b", "शिव पुराण"),
    (r"\bmukhi\b", "मुखी"),
    (r"\bmahatva\b", "महत्व"),
    (r"\bka\b", "का"),
    (r"\bki\b", "की"),
    (r"\bke\b", "के"),
    (r"\baur\b", "और"),
    (r"\bse\b", "से"),
    (r"\bme\b", "में"),
    (r"\bpar\b", "पर"),
    (r"\bbna\b", "बना"),
    (r"\bbana\b", "बना"),
    (r"\bshuddh\b", "शुद्ध"),
    (r"\bguide\b", "मार्गदर्शन"),
    (r"\bvideo\b", "वीडियो"),
    (r"\blink\b", "लिंक"),
    (r"\bdescription\b", "विवरण"),
    (r"\bchannel\b", "चैनल"),
    (r"\bsubscribe\b", "सब्सक्राइब"),
]

_HI_DIGITS = {
    "1": "एक", "2": "दो", "3": "तीन", "4": "चार", "5": "पांच",
    "6": "छह", "7": "सात", "8": "आठ", "9": "नौ", "10": "दस",
    "11": "ग्यारह", "12": "बारह", "14": "चौदह", "21": "इक्कीस", "108": "एक सौ आठ",
}


def _normalize_hindi_for_xtts(text: str) -> str:
    """Convert mixed Romanized/English terms, symbols, and digits to clean Devanagari for accurate XTTS-v2 Hindi pronunciation."""
    t = text
    for pat, repl in _HI_PHONETIC_MAP:
        t = re.sub(pat, repl, t, flags=re.IGNORECASE)
    # Replace standalone small numbers with spoken Hindi words
    t = re.sub(r"\b(" + "|".join(_HI_DIGITS.keys()) + r")\b", lambda m: _HI_DIGITS[m.group(1)], t)
    # Clean punctuation that causes XTTS-v2 stutters
    t = t.replace("—", ", ").replace("–", ", ").replace(":", ", ").replace(";", ", ")
    t = t.replace("(", " ").replace(")", " ").replace("/", " या ").replace("•", ", ")
    t = re.sub(r"[A-Za-z]+", "", t)  # Drop leftover stray Latin tokens that break Hindi phonemizer
    t = re.sub(r"\s*,\s*,+", ", ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,।")
    if t and not t.endswith(("।", ".", "?", "!")):
        t += "।"
    return t


def _split_sentences(text: str, max_chars: int = 120) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    parts = [p.strip() for p in re.split(r"(?<=[।.?!])\s+", cleaned) if p.strip()]
    chunks: List[str] = []
    buf = ""
    for part in parts:
        if buf and len(buf) + len(part) + 1 > max_chars:
            chunks.append(buf)
            buf = part
        else:
            buf = f"{buf} {part}".strip() if buf else part
    if buf:
        chunks.append(buf)
    return chunks or [cleaned]


def _get_model():
    global _MODEL_CACHE
    if _MODEL_CACHE is not None:
        return _MODEL_CACHE

    os.environ.setdefault("COQUI_TOS_AGREED", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import soundfile as sf  # type: ignore
    import torch  # type: ignore
    import torchaudio  # type: ignore

    def _sf_load(uri, *_args, **_kwargs):
        data, sr = sf.read(str(uri), dtype="float32", always_2d=True)
        return torch.from_numpy(data.T.copy()), sr

    torchaudio.load = _sf_load

    from TTS.tts.layers.xtts.gpt_inference import GPT2InferenceModel  # type: ignore

    if not getattr(GPT2InferenceModel, "_agy_cache_patched", False):
        _orig_fwd = GPT2InferenceModel.forward

        def _patched_fwd(self, *args, **kwargs):
            if kwargs.get("past_key_values") is None and "cache" in kwargs:
                kwargs["past_key_values"] = kwargs.pop("cache")
            return _orig_fwd(self, *args, **kwargs)

        GPT2InferenceModel.forward = _patched_fwd
        GPT2InferenceModel._agy_cache_patched = True

    from TTS.api import TTS  # type: ignore

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[OM SHREE Clone] Loading XTTS-v2 on {device.upper()}...")
    _MODEL_CACHE = TTS(_MODEL_NAME).to(device)
    return _MODEL_CACHE


def synthesize_cloned_speech(
    text: str,
    out_wav: Path,
    language: str = "hi",
    speaker_wav: Optional[Path] = None,
    speed: float = 0.98,
) -> Path:
    import numpy as np  # type: ignore
    import soundfile as sf  # type: ignore

    ref = speaker_wav or get_reference_wav()
    tts = _get_model()
    lang_code = "hi" if language.startswith("hi") else "en"
    clean_text = _normalize_hindi_for_xtts(text) if lang_code == "hi" else text
    chunks = _split_sentences(clean_text, max_chars=120)

    sr = 24000
    segments = []
    for idx, chunk in enumerate(chunks):
        # Expressive pacing & natural pause variation (fixes flat monotone delivery!)
        c_low = chunk.lower()
        if chunk.endswith("?") or "क्या " in chunk or "क्यों " in chunk:
            c_speed, pause_sec = min(1.06, speed + 0.06), 0.55
        elif any(k in chunk for k in ("ध्यान रखें", "याद रखें", "सबसे ", "असली ", "कभी ")) or chunk.endswith("!"):
            c_speed, pause_sec = max(0.88, speed - 0.07), 0.62
        elif len(chunk) < 48:
            c_speed, pause_sec = min(1.04, speed + 0.04), 0.42
        else:
            c_speed = max(0.92, speed - 0.03) if (idx % 2 == 0) else min(1.02, speed + 0.02)
            pause_sec = 0.36

        try:
            wav = tts.tts(
                text=chunk,
                speaker_wav=str(ref),
                language=lang_code,
                speed=c_speed,
            )
            segments.append(np.asarray(wav, dtype=np.float32))
        except Exception:
            # Safe sub-chunk retry so a single long sentence NEVER causes a silent voice switch!
            for sub in _split_sentences(chunk, max_chars=70):
                wav = tts.tts(text=sub, speaker_wav=str(ref), language=lang_code, speed=c_speed)
                segments.append(np.asarray(wav, dtype=np.float32))
        if idx < len(chunks) - 1:
            segments.append(np.zeros(int(sr * pause_sec), dtype=np.float32))

    combined = np.concatenate(segments) if segments else np.zeros(sr, dtype=np.float32)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), combined, sr)
    return out_wav
