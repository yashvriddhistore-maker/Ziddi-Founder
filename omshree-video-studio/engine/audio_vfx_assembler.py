"""Stage 6: FFmpeg VFX Cinematography (Pan/Tilt/Push-In, Warm Rim Glow), Subtle SFX + Auto-Ducking, & Narrator Thumbnail."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from config import ASSETS_DIR, AppConfig, VIDEO_FORMATS, find_ffmpeg, subtitle_font_name
from engine.media_engine import ensure_sfx_bank


def _is_low_ram_cloud() -> bool:
    """Detect constrained cloud containers (e.g. Render Free 512MB) to use memory-safe FFmpeg settings."""
    if os.getenv("LOW_RAM_MODE", "").lower() in ("1", "true", "yes"):
        return True
    if os.name != "nt":
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        if kb < 1_800_000:  # < ~1.8 GB
                            return True
        except Exception:
            pass
        # Render Free sets RENDER=true
        if os.getenv("RENDER", "").lower() == "true":
            return True
    return False


def _run_ff(cmd: List[str], cwd: Path | None = None) -> None:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.splitlines()[-20:])
        raise RuntimeError(f"FFmpeg error:\n{tail}")


def _run_ff_with_progress(
    cmd: List[str],
    total_dur_sec: float,
    on_tick: Optional[Callable[[float, float, float], None]] = None,
    cwd: Path | None = None,
) -> None:
    """Run FFmpeg with -progress pipe:1 so long passes report real encoded seconds & true live ETA."""
    if not on_tick or total_dur_sec <= 0.5:
        _run_ff(cmd, cwd=cwd)
        return
    # Inject -progress pipe:1 -nostats right after ffmpeg binary
    full_cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
    proc = subprocess.Popen(
        full_cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="ignore",
        bufsize=1,
    )
    t0 = time.monotonic()
    last_emit = 0.0
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.strip()
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            val_s = line.split("=", 1)[1].strip()
            if val_s.isdigit():
                enc_sec = int(val_s) / 1_000_000.0
                now_m = time.monotonic()
                if now_m - last_emit >= 2.0 and enc_sec > 0.2:
                    last_emit = now_m
                    elapsed = max(0.5, now_m - t0)
                    frac = max(0.01, min(0.99, enc_sec / total_dur_sec))
                    speed_x = enc_sec / elapsed
                    rem_sec = max(2.0, ((total_dur_sec - enc_sec) / max(0.05, speed_x)) * 1.15)
                    on_tick(frac, rem_sec, speed_x)
    _, err = proc.communicate()
    if proc.returncode != 0:
        tail = "\n".join((err or "").splitlines()[-20:])
        raise RuntimeError(f"FFmpeg error:\n{tail}")


def _camera_vfx_filter(camera_move: str, frames: int, w: int, h: int, fps: int, idx: int = 1) -> str:
    """Implement smooth cinematic Ken Burns VFX (slow_pan, tilt, push-in, pull-out) + warm grade + vignette."""
    frames = max(2, frames)
    zoom_span = 0.16
    step = round(zoom_span / frames, 6)
    # Vary motion across scenes if all scenes have same default
    moves = ("gentle_push_in_zoom", "slow_pan", "tilt", "gentle_pull_out_zoom")
    move = camera_move if camera_move in moves else moves[(idx - 1) % len(moves)]

    if move == "slow_pan":
        z = "1.18"
        x = f"(iw-iw/zoom)*(on/{frames})"
        y = "ih/2-(ih/zoom/2)"
    elif move == "tilt":
        z = "1.18"
        x = "iw/2-(iw/zoom/2)"
        y = f"(ih-ih/zoom)*(on/{frames})"
    elif move == "gentle_pull_out_zoom":
        z = f"max(1.0,1.16-on*{step})"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    else:  # gentle_push_in_zoom
        z = f"min(1.16,1.0+on*{step})"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"

    return (
        f"scale={int(w * 1.28)}:{int(h * 1.28)}:force_original_aspect_ratio=increase,"
        f"crop={int(w * 1.28)}:{int(h * 1.28)},"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps},"
        f"eq=contrast=1.06:saturation=1.10:gamma_r=1.03:gamma_b=0.97,"
        f"vignette=PI/6,"
        f"format=yuv420p"
    )


def _circular_badge(src: Path, dst: Path, size: int, ring_rgb: Tuple[int, int, int] = (212, 175, 55)) -> Path:
    im = Image.open(src).convert("RGBA")
    pw, ph = im.size
    side = min(pw, ph)
    im = im.crop(((pw - side) // 2, (ph - side) // 2, (pw + side) // 2, (ph + side) // 2))
    im = im.resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((4, 4, size - 4, size - 4), fill=240)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    ImageDraw.Draw(out).ellipse((3, 3, size - 4, size - 4), outline=(*ring_rgb, 240), width=5)
    out.save(dst)
    return dst


def _ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = min(99, int(round((sec - int(sec)) * 100)))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _build_safe_zone_ass(
    scenes: List[Dict[str, Any]],
    durations: List[float],
    ass_path: Path,
    res: Tuple[int, int],
    xfade: float,
) -> Tuple[Path, List[Tuple[float, str]], List[Tuple[float, str]]]:
    """Generate safe-zone subtitles, AIDA chapter banners, Shastra overlays, chapter timestamps, and SFX cue points."""
    w, h = res
    is_vert = h > w
    font = subtitle_font_name()
    # Scale font & margins cleanly for 480p preview vs 1080p master
    scale_f = h / (1920.0 if is_vert else 1080.0)
    sub_size = max(24, int(round((58 if is_vert else 52) * scale_f)))
    banner_size = max(16, int(round((34 if is_vert else 36) * scale_f)))
    margin_v = max(36, int(round((290 if is_vert else 82) * scale_f)))
    margin_lr = max(36, int(round((86 if is_vert else 120) * scale_f)))
    max_chars = 25 if is_vert else 44

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{sub_size},&H00EBF2F5,&H0037AFD4,&H00000000,&H960F1419,-1,0,0,0,100,100,0,0,1,4.2,2.0,2,{margin_lr},{margin_lr},{margin_v},1
Style: Banner,{font},{banner_size},&H0037AFD4,&H00FFFFFF,&H00000000,&HD20F1419,-1,0,0,0,100,100,0,0,3,10,0,7,48,48,46,1
Style: Shastra,{font},30,&H00227EE6,&H00FFFFFF,&H00000000,&HC80F1419,-1,0,0,0,100,100,0,0,3,8,0,9,48,48,46,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: List[str] = []
    chapters: List[Tuple[float, str]] = []
    sfx_cues: List[Tuple[float, str]] = []
    seen_ch = set()
    cursor = 0.0

    for idx, (scene, dur) in enumerate(zip(scenes, durations)):
        ch = scene.get("chapter", 1)
        ch_title = (scene.get("chapter_title") or f"Chapter {ch}").strip()
        if ch not in seen_ch:
            seen_ch.add(ch)
            chapters.append((0.0 if not chapters else cursor, ch_title))

        # SFX transition cue
        entry_sfx = (scene.get("sfx_spec") or {}).get("entry_sfx", "none")
        if idx > 0 and entry_sfx in ("subtle_soft_whoosh", "gentle_low_end_pulse"):
            sfx_cues.append((max(0.0, cursor - 0.1), entry_sfx))

        # Top-left AIDA/Chapter banner (first 4.2s)
        banner = (scene.get("on_screen_banner") or ch_title).strip()
        if banner:
            safe_b = banner.replace("\n", " ").replace("{", "(").replace("}", ")")
            events.append(f"Dialogue: 1,{_ass_time(cursor + 0.15)},{_ass_time(min(cursor + dur - 0.2, cursor + 4.3))},Banner,,0,0,0,,{{\\fad(250,300)}}{safe_b}")

        # Top-right Shastra / Reference overlay pill
        shastra = (scene.get("shastra_overlay") or "").strip()
        if shastra:
            safe_sh = shastra.replace("\n", " ").replace("{", "(").replace("}", ")")
            events.append(f"Dialogue: 1,{_ass_time(cursor + 0.4)},{_ass_time(cursor + dur - 0.3)},Shastra,,0,0,0,,{{\\fad(250,250)}}📜 {safe_sh}")

        # Bottom safe-zone subtitles
        text = (scene.get("subtitle") or scene.get("narration") or "").strip()
        words = text.split()
        chunks: List[str] = []
        buf: List[str] = []
        for wd in words:
            if buf and len(" ".join(buf)) + len(wd) + 1 > max_chars:
                chunks.append(" ".join(buf))
                buf = [wd]
            else:
                buf.append(wd)
        if buf:
            chunks.append(" ".join(buf))

        if chunks:
            usable = max(0.8, dur - 0.35)
            total_c = sum(len(c) for c in chunks) or 1
            sc = cursor + 0.12
            for chunk in chunks:
                pd = usable * (len(chunk) / total_c)
                safe_t = chunk.replace("{", "(").replace("}", ")")
                events.append(f"Dialogue: 0,{_ass_time(sc)},{_ass_time(min(cursor + dur - 0.1, sc + pd))},Default,,0,0,0,,{safe_t}")
                sc += pd

        cursor += max(0.5, dur - xfade) if idx < len(scenes) - 1 else dur

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")
    return ass_path, chapters, sfx_cues


def assemble_video_and_thumbnail(
    storyboard: Dict[str, Any],
    image_paths: List[Path],
    audio_items: List[Tuple[Path, float]],
    format_key: str,
    out_dir: Path,
    cfg: AppConfig,
    quality: str = "preview",
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """Assemble video in fast 'preview' (480p concept review) or final 'hd1080' (1080p master) quality."""
    ffmpeg = find_ffmpeg()
    low_ram = _is_low_ram_cloud()
    base_res = VIDEO_FORMATS[format_key]["resolution"]
    is_vert = base_res[1] > base_res[0]

    if quality == "preview":
        # Always fast, low-load 480p preview until final human approval!
        res = (480, 854) if is_vert else (854, 480)
        fps = 6 if low_ram else 18
        xfade = 0.0 if low_ram else 0.35
        preset = "ultrafast"
        crf = "28" if low_ram else "25"
        a_br = "96k" if low_ram else "128k"
        use_concat_demuxer = True if low_ram else False
        use_vfx = False if low_ram else True
        threads = ["-threads", "2"] if low_ram else []
    elif quality == "hd720":
        # Balanced 720p HD master (smooth divine slow motion + crossfades)
        res = (720, 1280) if is_vert else (1280, 720)
        fps = 24
        xfade = 0.0 if low_ram else 0.45
        preset = "ultrafast" if low_ram else "veryfast"
        crf = "22" if low_ram else "20"
        a_br = "160k"
        use_concat_demuxer = low_ram
        use_vfx = True
        threads = ["-threads", "2"] if low_ram else []
    else:  # hd1080 final master
        res = base_res
        fps = 24 if low_ram else 30
        xfade = 0.0 if low_ram else 0.50
        preset = "ultrafast" if low_ram else "veryfast"
        crf = "20" if low_ram else "18"
        a_br = "192k"
        use_concat_demuxer = low_ram
        use_vfx = True
        threads = ["-threads", "2"] if low_ram else []

    w, h = res
    work = out_dir / "_work"
    clips_dir = work / f"clips_{quality}"
    clips_dir.mkdir(parents=True, exist_ok=True)

    sfx = ensure_sfx_bank()
    scenes = storyboard["scenes"]
    durations = [d for _, d in audio_items]

    # 1. Render per-scene clips (real moving stock video + gently floating topic/narrator animated emblems)
    clips: List[Path] = []
    host_badge = None
    if cfg.narrator.portrait_path.exists():
        badge_sz = 92 if low_ram else (132 if quality == "preview" else (175 if h > w else 200))
        host_badge = _circular_badge(cfg.narrator.portrait_path, work / f"_narrator_host_{badge_sz}.png", size=badge_sz)

    # Prepare topic-matched floating animated medallions (e.g. Shree Yantra / Rudraksha / Pearl) for stock video overlays
    from engine.media_engine import _pick_library_media

    topic_hint = f"{storyboard.get('title', '')} {storyboard.get('topic', '')}"
    emblem_sources = _pick_library_media(topic_hint, len(scenes))
    emblem_sz = 160 if low_ram else (220 if quality == "preview" else 300)

    for idx, (scene, img_p, (aud_p, dur)) in enumerate(zip(scenes, image_paths, audio_items), start=1):
        cam = (scene.get("vfx_spec") or {}).get("camera_movement", "gentle_push_in_zoom")
        frames = max(fps, int(round(dur * fps)))
        is_video_asset = img_p.suffix.lower() in (".mp4", ".mov", ".webm")

        if is_video_asset:
            vf = (
                f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},"
                f"eq=contrast=1.06:saturation=1.10:brightness=-0.04,vignette=PI/5,format=yuv420p"
            )
            tune = []
            src_args = ["-stream_loop", "-1", "-i", str(img_p)]
        elif not use_vfx:
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},format=yuv420p"
            tune = ["-tune", "stillimage"]
            src_args = ["-loop", "1", "-framerate", str(fps), "-i", str(img_p)]
        else:
            vf = _camera_vfx_filter(cam, frames, w, h, fps, idx=idx)
            tune = []
            src_args = ["-loop", "1", "-framerate", str(fps), "-i", str(img_p)]
        clip_p = clips_dir / f"clip_{idx:02d}.mp4"

        # Floating topic emblem on stock video scenes (subtle gentle float animation!)
        float_emblem = None
        if is_video_asset and use_vfx and (idx - 1) < len(emblem_sources):
            esrc = emblem_sources[idx - 1]
            if esrc.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                float_emblem = _circular_badge(esrc, work / f"_emblem_{idx:02d}_{emblem_sz}.png", size=emblem_sz)

        if is_video_asset and float_emblem and scene.get("visual_mode") == "ai_avatar_vfx" and host_badge:
            pad_x = 24 if quality == "preview" else 44
            pad_y = (195 if h > w else 85) if quality == "preview" else (350 if h > w else 155)
            em_y = int(h * 0.24) if h > w else int(h * 0.16)
            _run_ff(
                [
                    ffmpeg, "-y", *threads, *src_args, "-i", str(aud_p), "-i", str(float_emblem), "-i", str(host_badge),
                    "-filter_complex",
                    f"[0:v]{vf}[bg];"
                    f"[bg][2:v]overlay=x='(W-w)/2+10*sin(2*PI*t/6.0)':y='{em_y}+14*cos(2*PI*t/4.4)'[mid];"
                    f"[mid][3:v]overlay=x='{pad_x}':y='H-h-{pad_y}+5*sin(2*PI*t/5.0)'[outv]",
                    "-map", "[outv]", "-map", "1:a", "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", preset, *tune, "-crf", crf, "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", a_br, "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
                ]
            )
        elif is_video_asset and float_emblem:
            em_y = int(h * 0.24) if h > w else int(h * 0.16)
            _run_ff(
                [
                    ffmpeg, "-y", *threads, *src_args, "-i", str(aud_p), "-i", str(float_emblem),
                    "-filter_complex",
                    f"[0:v]{vf}[bg];"
                    f"[bg][2:v]overlay=x='(W-w)/2+12*sin(2*PI*t/6.0)':y='{em_y}+14*cos(2*PI*t/4.4)'[outv]",
                    "-map", "[outv]", "-map", "1:a", "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", preset, *tune, "-crf", crf, "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", a_br, "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
                ]
            )
        elif scene.get("visual_mode") == "ai_avatar_vfx" and host_badge:
            pad_x = 24 if quality == "preview" else 44
            pad_y = (195 if h > w else 85) if quality == "preview" else (350 if h > w else 155)
            _run_ff(
                [
                    ffmpeg, "-y", *threads, *src_args, "-i", str(aud_p), "-i", str(host_badge),
                    "-filter_complex", f"[0:v]{vf}[bg];[bg][2:v]overlay={pad_x}:H-h-{pad_y}[outv]",
                    "-map", "[outv]", "-map", "1:a", "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", preset, *tune, "-crf", crf, "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", a_br, "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
                ]
            )
        else:
            _run_ff(
                [
                    ffmpeg, "-y", *threads, *src_args, "-i", str(aud_p),
                    "-vf", vf, "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", preset, *tune, "-crf", crf, "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", a_br, "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
                ]
            )
        clips.append(clip_p)
        if progress_cb:
            # Scene rendering covers 0.0 -> 0.65 of Stage 6
            frac_s6 = 0.65 * (idx / max(1, len(scenes)))
            progress_cb(frac_s6, f"Stage 6 · Rendered scene {idx}/{len(scenes)}")

    # 2. Concat clips (fast zero-RAM-spike concat demuxer in preview/low-RAM, smooth xfade in 1080p full-RAM)
    if progress_cb:
        progress_cb(0.68, "Stage 6 · Stitching scenes together...")
    body_raw = work / f"body_raw_{quality}.mp4"
    if len(clips) == 1:
        _run_ff([ffmpeg, "-y", "-i", str(clips[0]), "-c", "copy", str(body_raw)])
    elif use_concat_demuxer:
        concat_txt = work / f"clips_list_{quality}.txt"
        concat_txt.write_text("\n".join(f"file '{c.resolve().as_posix()}'" for c in clips) + "\n", encoding="utf-8")
        _run_ff([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(body_raw)])
    else:
        inputs: List[str] = []
        vf_parts: List[str] = []
        af_parts: List[str] = []
        for i, c in enumerate(clips):
            inputs.extend(["-i", str(c)])
            vf_parts.append(f"[{i}:v]settb=AVTB,fps={fps},format=yuv420p[v{i}]")
            af_parts.append(f"[{i}:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a{i}]")
        cur_v, cur_a, elapsed = "v0", "a0", durations[0]
        for i in range(1, len(clips)):
            off = max(0.1, elapsed - xfade)
            vf_parts.append(f"[{cur_v}][v{i}]xfade=transition=fade:duration={xfade:.2f}:offset={off:.3f}[xv{i}]")
            af_parts.append(f"[{cur_a}][a{i}]acrossfade=d={xfade:.2f}:c1=tri:c2=tri[xa{i}]")
            cur_v, cur_a, elapsed = f"xv{i}", f"xa{i}", off + durations[i]
        _run_ff(
            [
                ffmpeg, "-y", *inputs, "-filter_complex", ";".join(vf_parts + af_parts),
                "-map", f"[{cur_v}]", "-map", f"[{cur_a}]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", str(body_raw),
            ]
        )

    # 3. Build safe-zone ASS + Chapter timestamps + SFX cue timings
    ass_path, chapters, sfx_cues = _build_safe_zone_ass(scenes, durations, work / "subtitles.ass", res, xfade)
    (out_dir / "subtitles.ass").write_text(ass_path.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")

    # 4. Burn ASS + Corner Brand Logo + Auto-Ducked Calm Ambience + Subtle Transition SFX
    final_video = out_dir / "final_video.mp4"
    inputs = ["-i", body_raw.name, "-stream_loop", "-1", "-i", str(sfx["calm_ambience"])]
    f_parts = [f"[0:v]ass={ass_path.name}[vsub]"]
    v_cur = "vsub"
    next_i = 2

    logo_src = ASSETS_DIR / "logo.png"
    if logo_src.exists():
        logo_sz = 46 if quality == "preview" else (92 if h > w else 108)
        logo_badge = _circular_badge(logo_src, work / f"_brand_logo_{logo_sz}.png", size=logo_sz)
        inputs.extend(["-i", logo_badge.name])
        pad_l = 16 if quality == "preview" else 32
        f_parts.append(f"[{v_cur}][{next_i}:v]overlay=W-w-{pad_l}:H-h-{pad_l}[vlogo]")
        v_cur = "vlogo"
        next_i += 1

    # Audio graph: Narration dominant + sidechain auto-ducking on calm_ambience + subtle whoosh/pulse cues
    f_parts.append("[0:a]asplit=2[vo_main][vo_sc]")
    f_parts.append("[1:a]volume=0.22,aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[amb_raw]")
    f_parts.append("[amb_raw][vo_sc]sidechaincompress=threshold=0.03:ratio=5:attack=40:release=450[amb_ducked]")

    mix_labels = ["[vo_main]", "[amb_ducked]"]
    for cue_idx, (cue_sec, cue_kind) in enumerate(sfx_cues[:8]):
        cue_file = sfx["chapter_pulse"] if cue_kind == "gentle_low_end_pulse" else sfx["soft_whoosh"]
        inputs.extend(["-i", str(cue_file)])
        ms = int(round(cue_sec * 1000))
        f_parts.append(f"[{next_i}:a]volume=0.22,adelay={ms}|{ms}[sfx{cue_idx}]")
        mix_labels.append(f"[sfx{cue_idx}]")
        next_i += 1

    f_parts.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[aout]")

    if progress_cb:
        progress_cb(0.72, "Stage 6 · Burning subtitles, logo & auto-ducked audio...")

    total_video_dur = max(1.0, sum(durations) - max(0.0, xfade) * max(0, len(durations) - 1))

    def _on_pass2_tick(p2_frac: float, p2_rem: float, speed_x: float) -> None:
        if progress_cb:
            # Map Pass 2 (0.0 -> 1.0) onto Stage 6 fraction (0.72 -> 0.96)
            s6_f = 0.72 + 0.24 * p2_frac
            pct_p2 = int(round(p2_frac * 100))
            # Encode exact measured remaining seconds in suffix so app.py uses true FFmpeg ETA!
            progress_cb(s6_f, f"Stage 6 · Final mix {pct_p2}% ({speed_x:.2f}x speed)__ETA__{int(round(p2_rem))}")

    _run_ff_with_progress(
        [
            ffmpeg, "-y", *threads, *inputs, "-filter_complex", ";".join(f_parts),
            "-map", f"[{v_cur}]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", a_br, "-movflags", "+faststart", str(final_video),
        ],
        total_dur_sec=total_video_dur,
        on_tick=_on_pass2_tick,
        cwd=work,
    )

    if progress_cb:
        progress_cb(0.95, "Stage 6 · Creating narrator thumbnail...")

    # 5. Narrator-featured OM SHREE Thumbnail (Dark Slate + Saffron + Antique Gold)
    thumb_path = _generate_omshree_thumbnail(image_paths[0], storyboard, out_dir / "thumbnail.png", work, format_key, cfg, ffmpeg)

    return {
        "video_path": final_video,
        "thumb_path": thumb_path,
        "chapters": chapters,
        "sfx_count": len(sfx_cues),
    }


def _generate_omshree_thumbnail(
    hero_img: Path,
    storyboard: Dict[str, Any],
    out_path: Path,
    work_dir: Path,
    format_key: str,
    cfg: AppConfig,
    ffmpeg: str,
) -> Path:
    is_vert = format_key == "short"
    tw, th = (1080, 1920) if is_vert else (1280, 720)
    font = subtitle_font_name()

    if hero_img.suffix.lower() in (".mp4", ".mov", ".webm"):
        frame_p = work_dir / "_thumb_hero_frame.png"
        _run_ff([ffmpeg, "-y", "-ss", "1.0", "-i", str(hero_img), "-frames:v", "1", str(frame_p)])
        hero_img = frame_p

    src = Image.open(hero_img).convert("RGB")
    iw, ih = src.size
    sc = max(tw / iw, th / ih)
    nw, nh = int(round(iw * sc)), int(round(ih * sc))
    src = src.resize((nw, nh), Image.Resampling.LANCZOS).crop(((nw - tw) // 2, (nh - th) // 2, (nw + tw) // 2, (nh + th) // 2)).convert("RGBA")

    scrim = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    if is_vert:
        for y in range(int(th * 0.46)):
            sd.line((0, y, tw, y), fill=(15, 20, 25, int(230 * (1 - y / (th * 0.46)))))
    else:
        for x in range(int(tw * 0.68)):
            sd.line((x, 0, x, th), fill=(15, 20, 25, int(235 * (1 - x / (tw * 0.68)))))
    canvas = Image.alpha_composite(src, scrim)

    # Narrator portrait medallion (required by spec: use_in_thumbnail=true)
    if cfg.narrator.portrait_path.exists():
        msize = 370 if is_vert else 430
        med = _circular_badge(cfg.narrator.portrait_path, work_dir / "_thumb_narr.png", size=msize)
        med_im = Image.open(med).convert("RGBA")
        pos = ((tw - msize) // 2, th - msize - 210) if is_vert else (tw - msize - 52, (th - msize) // 2 + 12)
        canvas.alpha_composite(med_im, pos)

    d = ImageDraw.Draw(canvas)
    # Antique gold border + Saffron badge pill
    d.rectangle((10, 10, tw - 11, th - 11), outline=(212, 175, 55, 240), width=8)
    pill = (56, 66, 520, 146) if not is_vert else (90, 110, 650, 200)
    d.rounded_rectangle(pill, radius=18, fill=(230, 126, 34, 245), outline=(212, 175, 55, 255), width=3)

    base = work_dir / "_thumb_base.png"
    canvas.convert("RGB").save(base)

    hook = (storyboard.get("thumbnail_hook") or storyboard.get("title", "")[:24]).strip()
    badge = (storyboard.get("thumbnail_badge") or cfg.brand_name).strip()
    footer = f"{cfg.narrator.hindi_name} • {cfg.brand_name}"

    b_pos = f"{(pill[0] + pill[2]) // 2},{(pill[1] + pill[3]) // 2}"
    h_pos = f"{tw // 2},365" if is_vert else "60,365"
    f_pos = f"{tw // 2},{th - 110}" if is_vert else f"60,{th - 82}"
    h_align, f_align = (5, 5) if is_vert else (4, 1)

    t_ass = work_dir / "_thumb.ass"
    t_ass.write_text(
        f"""[Script Info]
ScriptType: v4.00+
PlayResX: {tw}
PlayResY: {th}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Badge,{font},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,5,20,20,0,1
Style: Hook,{font},84,&H0037AFD4,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,3,{h_align},56,510,0,1
Style: Brand,{font},34,&H00EBF2F5,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,3,1,{f_align},56,56,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.00,Badge,,0,0,0,,{{\\pos({b_pos})}}{badge}
Dialogue: 0,0:00:00.00,0:00:05.00,Hook,,0,0,0,,{{\\pos({h_pos})}}{hook}
Dialogue: 0,0:00:00.00,0:00:05.00,Brand,,0,0,0,,{{\\pos({f_pos})}}{footer}
""",
        encoding="utf-8-sig",
    )

    proc = subprocess.run(
        [ffmpeg, "-y", "-i", base.name, "-vf", f"ass={t_ass.name}", "-frames:v", "1", str(out_path)],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    if proc.returncode != 0:
        canvas.convert("RGB").save(out_path)
    return out_path
