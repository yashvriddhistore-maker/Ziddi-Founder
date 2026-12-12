"""Local Offline Hindi & English Voice Cloning (XTTS-v2) for OM SHREE Studio."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional

from config import ROOT_DIR

_MODEL_CACHE = None
_MODEL_NAME = "tts_models/multilingual/multi-dataset/xtts_v2"


def get_reference_wav() -> Path:
    ref = ROOT_DIR / "assets" / "narrator" / "voice_sample_ref.wav"
    if ref.exists():
        return ref
    raise FileNotFoundError(f"Narrator voice reference WAV not found: {ref}")


def is_local_clone_available() -> bool:
    try:
        import TTS  # noqa: F401
        import soundfile  # noqa: F401
        return get_reference_wav().exists()
    except Exception:
        return False


def _split_sentences(text: str, max_chars: int = 135) -> List[str]:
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
    chunks = _split_sentences(text, max_chars=135)

    sr = 24000
    pause = np.zeros(int(sr * 0.22), dtype=np.float32)
    segments = []
    for idx, chunk in enumerate(chunks):
        wav = tts.tts(text=chunk, speaker_wav=str(ref), language=lang_code, speed=speed)
        segments.append(np.asarray(wav, dtype=np.float32))
        if idx < len(chunks) - 1:
            segments.append(pause)

    combined = np.concatenate(segments) if segments else np.zeros(sr, dtype=np.float32)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), combined, sr)
    return out_wav
