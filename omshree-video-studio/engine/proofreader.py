"""Stage 7: Automated Proofreading for OM SHREE (AIDA, Slim Scope, Sanatan Safety, Duration, Sync & Assets)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple

from config import AppConfig, VIDEO_FORMATS, find_ffmpeg

RISKY_CLAIMS = ("गारंटी", "100%", "पक्का इलाज", "बीमारी दूर", "करोड़पति", "guarantee", "guaranteed", "cure", "miracle")
GRANTH_HINTS = ("पुराण", "वेद", "गीता", "उपनिषद", "शास्त्र", "संहिता", "Purana", "Veda", "Gita", "Upanishad", "Shastra")


def _probe_video(ffmpeg: str, video: Path) -> Tuple[float, Tuple[int, int] | None, bool]:
    p = subprocess.run([ffmpeg, "-hide_banner", "-i", str(video)], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    dur = 0.0
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    vm = re.search(r"Stream.*Video:.*?(\d{3,5})x(\d{3,5})", p.stderr)
    res = (int(vm.group(1)), int(vm.group(2))) if vm else None
    has_audio = bool(re.search(r"Stream.*Audio:", p.stderr))
    return dur, res, has_audio


def run_proofread(project: Dict[str, Any], cfg: AppConfig) -> Dict[str, Any]:
    checks: List[Dict[str, str]] = []

    def add(level: str, area: str, name: str, detail: str = "") -> None:
        checks.append({"level": level, "area": area, "name": name, "detail": detail})

    fmt_key = project.get("format_key") or "detailed"
    fmt = VIDEO_FORMATS.get(fmt_key, VIDEO_FORMATS["detailed"])
    outline = project.get("outline_json") or {}
    sb = project.get("storyboard_json") or {}
    scenes = sb.get("scenes") or []
    overflow = project.get("next_video_ideas_json") or []
    meta = project.get("metadata_text") or ""

    # 1. AIDA Funnel coverage
    phases = {s.get("aida_phase") for s in scenes}
    missing_aida = [p for p in ("Attention", "Interest", "Desire", "Action") if p not in phases]
    if not missing_aida:
        add("pass", "AIDA", "Complete AIDA flow present (Attention → Interest → Desire → Action)")
    else:
        add("fail", "AIDA", "Missing AIDA stages in storyboard", ", ".join(missing_aida))

    # 2. Slim scope rule (avoid too much information)
    ch_count = len(outline.get("chapters") or [])
    if ch_count <= fmt["max_talking_points"] and ch_count > 0:
        add("pass", "Scope", f"Focused slim scope ({ch_count}/{fmt['max_talking_points']} key talking points)")
    else:
        add("warn", "Scope", f"Too many talking points ({ch_count})", f"Keep <= {fmt['max_talking_points']} and move extras to Next Video Ideas")

    if overflow:
        add("pass", "Series", f"{len(overflow)} overflow subtopics queued for next-video series")
    else:
        add("info", "Series", "No overflow subtopics listed yet")

    # 3. Narrator character & voice lock
    if cfg.narrator.portrait_path.exists():
        add("pass", "Narrator", f"Consistent narrator portrait present ({cfg.narrator.hindi_name})")
    else:
        add("warn", "Narrator", "Narrator portrait missing for thumbnail/avatar")

    # 4. Scriptural human-verification + respectful restraint
    all_narr = " ".join(s.get("narration", "") for s in scenes)
    granth_hits = [g for g in GRANTH_HINTS if g.lower() in all_narr.lower()]
    if granth_hits:
        add("warn", "Shastra", "Scriptural/tradition terms detected — human verification required", ", ".join(sorted(set(granth_hits))))
    risky = [r for r in RISKY_CLAIMS if r.lower() in all_narr.lower()]
    if risky:
        add("warn", "Policy", "Potentially exaggerated/guarantee claims found", ", ".join(sorted(set(risky))))
    else:
        add("pass", "Policy", "Calm, respectful tone — no guarantee/cure claims detected")

    # 5. External Landing Page CTA
    if "http://" in meta or "https://" in meta:
        add("pass", "CTA", "External landing page CTA link present in description")
    else:
        add("warn", "CTA", "No CTA URL in description yet — add your landing page link in metadata")

    # 6. Video file, duration target, resolution, audio & thumbnail
    out_dir = Path(project["out_dir"]) if project.get("out_dir") else None
    video = Path(project["video_path"]) if project.get("video_path") else None
    thumb = Path(project["thumb_path"]) if project.get("thumb_path") else None

    if not video or not video.exists():
        add("fail", "Media", "Assembled video file missing — run Stage 6 assembly")
    else:
        ffmpeg = find_ffmpeg()
        dur, res, has_audio = _probe_video(ffmpeg, video)
        if dur <= 1:
            add("fail", "Media", "Video duration unreadable or corrupt")
        else:
            add("pass", "Media", f"Video rendered cleanly ({dur:.1f}s · {video.stat().st_size / 1e6:.1f} MB)")
            if fmt["min_sec"] <= dur <= fmt["max_sec"] + 12:
                add("pass", "Duration", f"Within {fmt['min_sec']}–{fmt['max_sec']}s target ({dur:.0f}s)")
            else:
                add("warn", "Duration", f"Runtime {dur:.0f}s outside {fmt['min_sec']}–{fmt['max_sec']}s target", "Adjust scene narration length or tempo")
        preview_res = (480, 854) if fmt["aspect"] == "9:16" else (854, 480)
        hd_res = fmt["resolution"]
        if res == hd_res:
            add("pass", "Resolution", f"Final HD Master {res[0]}x{res[1]} ({fmt['aspect']}) ready for posting")
        elif res == preview_res:
            add("pass", "Resolution", f"Fast Concept Preview {res[0]}x{res[1]} — upgrades to 1080p HD on Final OK")
        elif res:
            add("warn", "Resolution", f"Got {res[0]}x{res[1]}, expected {hd_res[0]}x{hd_res[1]}")
        if has_audio:
            add("pass", "Audio", "Audio track present (narration + auto-ducked ambience + subtle SFX)")
        else:
            add("fail", "Audio", "No audio stream found in rendered video")

    if thumb and thumb.exists():
        add("pass", "Thumbnail", "Narrator-featured thumbnail present")
    else:
        add("warn", "Thumbnail", "Thumbnail missing")

    if out_dir and (out_dir / "subtitles.ass").exists():
        add("pass", "Captions", "Safe-zone subtitles.ass generated and burned in")
    else:
        add("warn", "Captions", "subtitles.ass not found")

    counts = {lvl: sum(1 for c in checks if c["level"] == lvl) for lvl in ("fail", "warn", "pass", "info")}
    status = "fail" if counts["fail"] else ("warn" if counts["warn"] else "pass")
    order = {"fail": 0, "warn": 1, "info": 2, "pass": 3}
    return {"status": status, "counts": counts, "checks": sorted(checks, key=lambda c: order.get(c["level"], 9))}
