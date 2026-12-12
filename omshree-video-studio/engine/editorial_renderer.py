"""Editorial Infographic + 50/50 Split-Screen Stock Video Renderer (55carat-inspired clean Hindi studio style).

Renders crisp Devanagari HTML/CSS infographic slides via headless Edge/Chrome (perfect HarfBuzz Hindi shaping)
and composites them with real moving HD stock videos + progressive animated pill reveals in FFmpeg.
"""

from __future__ import annotations

import base64
import html
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import ASSETS_DIR, AppConfig, find_ffmpeg
from engine.media_engine import ensure_sfx_bank


def _find_browser() -> str:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    raise RuntimeError("Headless Edge/Chrome not found for Devanagari infographic rendering.")


def _img_data_uri(path: Path) -> str:
    if not path.exists():
        return ""
    ext = path.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _render_html_png(html_body: str, out_png: Path, width: int, height: int, transparent: bool = False) -> Path:
    """Render an exact-resolution HTML/CSS slide to PNG using headless Edge/Chrome."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    html_file = out_png.with_suffix(".html")
    bg_css = "background: transparent;" if transparent else "background: #FFFFFF;"
    full_html = f"""<!doctype html>
<html lang="hi"><head><meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {width}px; height: {height}px; overflow: hidden; {bg_css}
    font-family: 'Nirmala UI', 'Segoe UI', 'Noto Sans Devanagari', sans-serif;
    color: #111111; -webkit-font-smoothing: antialiased;
  }}
</style></head><body>{html_body}</body></html>"""
    html_file.write_text(full_html, encoding="utf-8")

    browser = _find_browser()
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--no-sandbox",
        f"--window-size={width},{height}",
        "--force-device-scale-factor=1",
        f"--screenshot={str(out_png.resolve())}",
        html_file.resolve().as_uri(),
    ]
    if transparent:
        cmd.insert(3, "--default-background-color=00000000")

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or not out_png.exists():
        raise RuntimeError(f"Browser slide render failed ({proc.returncode}): {proc.stderr[-300:]}")
    return out_png


def _teal_check_svg() -> str:
    return (
        '<svg width="34" height="34" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="3" y="6" width="24" height="24" rx="4" stroke="#14A39B" stroke-width="2.6" fill="#FFFFFF"/>'
        '<path d="M8.5 18.5L14.5 24.5L32 7" stroke="#14A39B" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    )


def _run_ff(cmd: List[str], cwd: Optional[Path] = None) -> None:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.splitlines()[-18:])
        raise RuntimeError(f"FFmpeg editorial error:\n{tail}")


# ---------------------------------------------------------------------------
# 5 Reference Slide Templates (16:9 Editorial Infographics)
# ---------------------------------------------------------------------------

def render_intro_title_slide(
    title_line1: str,
    title_line2: str,
    product_img: Path,
    logo_img: Path,
    out_png: Path,
    w: int = 1280,
    h: int = 720,
) -> Path:
    """Template 1: Pure-white intro title slide with soft-shadow product cutout left + bold 2-line Hindi hook right."""
    p_uri = _img_data_uri(product_img)
    l_uri = _img_data_uri(logo_img)
    body = f"""
    <div style="width:100%;height:100%;background:#FFFFFF;display:flex;align-items:center;padding:56px 72px;gap:56px;position:relative;">
      <div style="position:absolute;top:28px;right:44px;display:flex;align-items:center;gap:10px;">
        {f'<img src="{l_uri}" style="width:40px;height:40px;border-radius:50%;object-fit:cover;" />' if l_uri else ''}
        <span style="font-size:18px;font-weight:700;letter-spacing:2.5px;color:#0E8A5F;">OM SHREE</span>
      </div>
      <div style="flex:0 0 43%;display:flex;align-items:center;justify-content:center;">
        <div style="width:410px;height:410px;border-radius:28px;overflow:hidden;box-shadow:0 24px 60px rgba(15,23,42,0.16);border:3px solid #F1F5F9;background:#fff;">
          <img src="{p_uri}" style="width:100%;height:100%;object-fit:cover;" />
        </div>
      </div>
      <div style="flex:1;display:flex;flex-direction:column;justify-content:center;gap:14px;">
        <div style="display:inline-block;align-self:flex-start;padding:6px 16px;border-radius:999px;background:#ECFDF5;color:#0E8A5F;font-size:17px;font-weight:700;letter-spacing:0.6px;">वैदिक प्रामाणिक मार्गदर्शन</div>
        <div style="font-size:66px;font-weight:800;line-height:1.18;color:#111111;">{html.escape(title_line1)}</div>
        <div style="font-size:66px;font-weight:800;line-height:1.18;color:#111111;">{html.escape(title_line2)}</div>
        <div style="width:92px;height:5px;border-radius:99px;background:#14A39B;margin-top:8px;"></div>
      </div>
    </div>
    """
    return _render_html_png(body, out_png, w, h)


def render_split_checklist_panel(
    heading: str,
    bullets: List[str],
    visible_count: int,
    out_png: Path,
    panel_w: int = 640,
    h: int = 720,
) -> Path:
    """Template 3 (Left 50%): Pure-white editorial panel with bold heading + 1..3 rounded white pill cards + teal checkmarks."""
    pills_html = []
    for i, b in enumerate(bullets):
        vis = "opacity:1;transform:translateY(0);" if i < visible_count else "opacity:0;transform:translateY(14px);"
        pills_html.append(
            f"""
            <div style="display:flex;align-items:center;gap:16px;padding:15px 22px;border-radius:14px;
                        border:1.8px solid #9E9E9E;background:#FFFFFF;min-width:470px;max-width:540px;
                        box-shadow:0 4px 14px rgba(15,23,42,0.05);{vis}">
              <div style="flex:0 0 34px;display:flex;align-items:center;justify-content:center;">{_teal_check_svg()}</div>
              <div style="font-size:30px;font-weight:600;color:#111111;line-height:1.25;">{html.escape(b)}</div>
            </div>
            """
        )
    body = f"""
    <div style="width:100%;height:100%;background:#FFFFFF;display:flex;flex-direction:column;justify-content:center;padding:52px 52px;gap:24px;">
      <div style="font-size:52px;font-weight:800;color:#111111;line-height:1.2;margin-bottom:14px;">{html.escape(heading)}</div>
      <div style="display:flex;flex-direction:column;gap:20px;">
        {"".join(pills_html)}
      </div>
    </div>
    """
    return _render_html_png(body, out_png, panel_w, h)


def render_lower_third_pill(
    label_text: str,
    out_png: Path,
    w: int = 1280,
    h: int = 720,
) -> Path:
    """Template 2 overlay: Solid white rounded lower-third pill banner over full-bleed moving stock B-roll."""
    body = f"""
    <div style="width:100%;height:100%;background:transparent;display:flex;align-items:flex-end;justify-content:center;padding-bottom:64px;">
      <div style="background:#FFFFFF;padding:18px 46px;border-radius:999px;box-shadow:0 12px 34px rgba(0,0,0,0.34);border:2px solid #F1F5F9;">
        <span style="font-size:38px;font-weight:800;color:#111111;letter-spacing:0.3px;">{html.escape(label_text)}</span>
      </div>
    </div>
    """
    return _render_html_png(body, out_png, w, h, transparent=True)


def render_classification_table(
    subtitle_hi: str,
    columns: List[str],
    rows: List[Dict[str, Any]],
    visible_rows: int,
    hero_corner_img: Path,
    out_png: Path,
    w: int = 1280,
    h: int = 720,
) -> Path:
    """Template 4: Full-screen white CLASSIFICATION comparison table with horizontal hairlines + cutout thumbnails."""
    th_html = "".join(
        f'<th style="text-align:left;padding:14px 16px;font-size:24px;font-weight:800;color:#111111;border-bottom:2px solid #9E9E9E;">{html.escape(c)}</th>'
        for c in columns
    )
    tr_list = []
    for i, r in enumerate(rows):
        op = "1" if i < visible_rows else "0.08"
        thumb_uri = _img_data_uri(Path(r["thumb"])) if r.get("thumb") else ""
        cells = r.get("cells") or []
        c0 = (
            f'<div style="display:flex;align-items:center;gap:14px;">'
            f'{f"<img src={chr(34)}{thumb_uri}{chr(34)} style={chr(34)}width:54px;height:54px;border-radius:12px;object-fit:cover;border:1px solid #E2E8F0;{chr(34)} />" if thumb_uri else ""}'
            f'<span style="font-weight:800;color:#111111;">{html.escape(cells[0] if cells else "")}</span></div>'
        )
        rest = "".join(
            f'<td style="padding:18px 16px;font-size:23px;font-weight:{700 if j == len(cells) - 1 else 500};color:{"#0E8A5F" if j == len(cells) - 1 else "#222222"};border-bottom:1px solid #CBD5E1;">{html.escape(val)}</td>'
            for j, val in enumerate(cells[1:], start=1)
        )
        tr_list.append(f'<tr style="opacity:{op};"><td style="padding:18px 16px;font-size:23px;border-bottom:1px solid #CBD5E1;">{c0}</td>{rest}</tr>')

    corner_uri = _img_data_uri(hero_corner_img)
    body = f"""
    <div style="width:100%;height:100%;background:#FFFFFF;padding:40px 64px;position:relative;">
      <div style="text-align:center;margin-bottom:20px;">
        <div style="font-size:40px;font-weight:300;letter-spacing:9px;color:#111111;">CLASSIFICATION</div>
        <div style="font-size:22px;font-weight:600;color:#475569;margin-top:4px;">{html.escape(subtitle_hi)}</div>
      </div>
      <table style="width:100%;border-collapse:collapse;margin-top:10px;">
        <thead><tr>{th_html}</tr></thead>
        <tbody>{"".join(tr_list)}</tbody>
      </table>
      {f'<img src="{corner_uri}" style="position:absolute;right:44px;bottom:24px;width:128px;height:128px;border-radius:20px;object-fit:cover;box-shadow:0 12px 28px rgba(0,0,0,0.15);border:2px solid #F1F5F9;" />' if corner_uri else ''}
      <div style="position:absolute;left:64px;bottom:22px;font-size:15px;color:#64748B;">* प्रमाणित धातु एवं निर्माण शैली के अनुसार श्रेणी और मार्गदर्शन भिन्न हो सकता है — OM SHREE</div>
    </div>
    """
    return _render_html_png(body, out_png, w, h)


def render_outro_cta_panel(
    logo_img: Path,
    cta_line: str,
    out_png: Path,
    panel_w: int = 640,
    h: int = 720,
) -> Path:
    """Template 5 (Left 50%): Warm golden bokeh backdrop + white CERTIFIED banner + OM SHREE brand CTA."""
    l_uri = _img_data_uri(logo_img)
    body = f"""
    <div style="width:100%;height:100%;position:relative;overflow:hidden;
                background:radial-gradient(circle at 25% 25%, #FDE68A 0%, #D97706 42%, #78350F 100%);
                display:flex;flex-direction:column;align-items:center;justify-content:center;padding:44px;gap:26px;text-align:center;">
      <div style="position:absolute;width:240px;height:240px;border-radius:50%;background:rgba(255,255,255,0.18);filter:blur(28px);top:-40px;left:-40px;"></div>
      <div style="position:absolute;width:280px;height:280px;border-radius:50%;background:rgba(253,224,71,0.22);filter:blur(34px);bottom:-60px;right:-40px;"></div>
      {f'<img src="{l_uri}" style="width:110px;height:110px;border-radius:50%;object-fit:cover;border:4px solid #FFFFFF;box-shadow:0 12px 30px rgba(0,0,0,0.28);z-index:2;" />' if l_uri else ''}
      <div style="background:#FFFFFF;padding:14px 36px;border-radius:10px;box-shadow:0 10px 26px rgba(0,0,0,0.22);z-index:2;">
        <span style="font-size:30px;font-weight:800;letter-spacing:2px;color:#0E8A5F;">CERTIFIED VEDIC GUIDE</span>
      </div>
      <div style="font-size:44px;font-weight:800;color:#FFFFFF;text-shadow:0 3px 12px rgba(0,0,0,0.35);z-index:2;">OM SHREE</div>
      <div style="font-size:24px;font-weight:600;color:#FEF3C7;line-height:1.4;max-width:480px;z-index:2;">{html.escape(cta_line)}</div>
    </div>
    """
    return _render_html_png(body, out_png, panel_w, h)


# ---------------------------------------------------------------------------
# FFmpeg Clip Builders (Progressive Pill Animation + 50/50 Split Stock Video)
# ---------------------------------------------------------------------------

def build_editorial_video(
    slides: List[Dict[str, Any]],
    audio_items: List[Tuple[Path, float]],
    out_dir: Path,
    cfg: AppConfig,
    fps: int = 24,
) -> Dict[str, Path]:
    """Assemble a full 16:9 (1280x720) 5-template editorial infographic + stock video master."""
    ffmpeg = find_ffmpeg()
    w, h = 1280, 720
    half_w = w // 2
    work = out_dir / "_editorial_work"
    work.mkdir(parents=True, exist_ok=True)
    clips: List[Path] = []
    durations: List[float] = []
    logo_p = ASSETS_DIR / "logo.png"

    for idx, (sl, (aud_p, dur)) in enumerate(zip(slides, audio_items), start=1):
        kind = sl["kind"]
        clip_p = work / f"ed_clip_{idx:02d}.mp4"
        durations.append(dur)

        if kind == "intro":
            png = render_intro_title_slide(
                sl["title_line1"], sl["title_line2"], Path(sl["product_img"]), logo_p, work / f"s{idx:02d}_intro.png", w, h
            )
            _run_ff([
                ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", str(png), "-i", str(aud_p),
                "-vf", f"scale={w}:{h},fade=t=in:st=0:d=0.45,format=yuv420p",
                "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "broll_pill":
            stock_mp4 = Path(sl["stock_video"])
            pill_png = render_lower_third_pill(sl["pill_text"], work / f"s{idx:02d}_pill.png", w, h)
            _run_ff([
                ffmpeg, "-y", "-stream_loop", "-1", "-i", str(stock_mp4), "-i", str(aud_p), "-loop", "1", "-i", str(pill_png),
                "-filter_complex",
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},eq=contrast=1.05:saturation=1.08,format=yuv420p[bg];"
                f"[2:v]format=rgba,fade=t=in:st=0.4:d=0.45:alpha=1[ov];"
                f"[bg][ov]overlay=0:0:shortest=1[outv]",
                "-map", "[outv]", "-map", "1:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "split_checklist":
            stock_mp4 = Path(sl["stock_video"])
            bullets = sl["bullets"]
            # Render progressive left panels (heading only -> +pill 1 -> +pill 2 -> +pill 3)
            steps_png = [
                render_split_checklist_panel(sl["heading"], bullets, k, work / f"s{idx:02d}_chk_{k}.png", half_w, h)
                for k in range(len(bullets) + 1)
            ]
            # Timing for progressive pop-in synced across scene duration
            t_step = max(1.2, (dur - 1.2) / max(1, len(bullets)))
            left_vid = work / f"s{idx:02d}_left.mp4"
            ff_in: List[str] = []
            fc_parts: List[str] = []
            for k, sp in enumerate(steps_png):
                seg_d = 0.8 if k == 0 else (dur - (0.8 + t_step * (len(bullets) - 1)) if k == len(bullets) else t_step)
                seg_d = max(0.6, seg_d)
                ff_in.extend(["-loop", "1", "-t", f"{seg_d:.3f}", "-i", str(sp)])
                fc_parts.append(f"[{k}:v]fps={fps},format=yuv420p[p{k}]")
            concat_in = "".join(f"[p{k}]" for k in range(len(steps_png)))
            fc_parts.append(f"{concat_in}concat=n={len(steps_png)}:v=1:a=0[leftv]")
            _run_ff([
                ffmpeg, "-y", *ff_in, "-filter_complex", ";".join(fc_parts),
                "-map", "[leftv]", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(left_vid),
            ])

            # Combine Left 50% animated checklist + Right 50% live moving stock video OR smooth cinematic product zoom!
            is_right_video = stock_mp4.suffix.lower() in (".mp4", ".mov", ".webm")
            if is_right_video:
                right_in = ["-stream_loop", "-1", "-i", str(stock_mp4)]
                right_vf = f"[1:v]scale={half_w}:{h}:force_original_aspect_ratio=increase,crop={half_w}:{h},fps={fps},eq=contrast=1.05:saturation=1.08,format=yuv420p[R]"
            else:
                frames = max(fps, int(round(dur * fps)))
                step = round(0.14 / frames, 6)
                right_in = ["-loop", "1", "-framerate", str(fps), "-i", str(stock_mp4)]
                right_vf = (
                    f"[1:v]scale={int(half_w * 1.24)}:{int(h * 1.24)}:force_original_aspect_ratio=increase,"
                    f"crop={int(half_w * 1.24)}:{int(h * 1.24)},"
                    f"zoompan=z='min(1.14,1.0+on*{step})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={half_w}x{h}:fps={fps},"
                    f"eq=contrast=1.05:saturation=1.08,format=yuv420p[R]"
                )
            _run_ff([
                ffmpeg, "-y", "-i", str(left_vid), *right_in, "-i", str(aud_p),
                "-filter_complex",
                f"[0:v]fps={fps},scale={half_w}:{h},format=yuv420p[L];"
                f"{right_vf};"
                f"[L][R]hstack=inputs=2[outv]",
                "-map", "[outv]", "-map", "2:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "classification_table":
            rows = sl["rows"]
            t_pngs = [
                render_classification_table(
                    sl["subtitle_hi"], sl["columns"], rows, k, Path(sl["hero_corner_img"]),
                    work / f"s{idx:02d}_tbl_{k}.png", w, h,
                )
                for k in range(1, len(rows) + 1)
            ]
            seg_d = max(1.0, dur / len(t_pngs))
            ff_in = []
            fc_parts = []
            for k, tp in enumerate(t_pngs):
                ff_in.extend(["-loop", "1", "-t", f"{seg_d:.3f}", "-i", str(tp)])
                fc_parts.append(f"[{k}:v]fps={fps},format=yuv420p[t{k}]")
            concat_in = "".join(f"[t{k}]" for k in range(len(t_pngs)))
            fc_parts.append(f"{concat_in}concat=n={len(t_pngs)}:v=1:a=0[tv]")
            _run_ff([
                ffmpeg, "-y", *ff_in, "-i", str(aud_p),
                "-filter_complex", ";".join(fc_parts),
                "-map", "[tv]", "-map", f"{len(t_pngs)}:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "outro_cta":
            stock_mp4 = Path(sl["stock_video"])
            left_png = render_outro_cta_panel(logo_p, sl["cta_line"], work / f"s{idx:02d}_outro.png", half_w, h)
            _run_ff([
                ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", str(left_png),
                "-stream_loop", "-1", "-i", str(stock_mp4), "-i", str(aud_p),
                "-filter_complex",
                f"[0:v]fps={fps},scale={half_w}:{h},format=yuv420p[L];"
                f"[1:v]scale={half_w}:{h}:force_original_aspect_ratio=increase,crop={half_w}:{h},fps={fps},eq=contrast=1.05:saturation=1.08,format=yuv420p[R];"
                f"[L][R]hstack=inputs=2[outv]",
                "-map", "[outv]", "-map", "2:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        clips.append(clip_p)

    # Smooth 0.4s crossfades between all editorial scenes
    xfade = 0.4
    body_mp4 = work / "editorial_body.mp4"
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
        nv, na = f"vx{i}", f"ax{i}"
        vf_parts.append(f"[{cur_v}][v{i}]xfade=transition=fade:duration={xfade}:offset={off:.3f}[{nv}]")
        af_parts.append(f"[{cur_a}][a{i}]acrossfade=d={xfade}[{na}]")
        cur_v, cur_a = nv, na
        elapsed = off + durations[i]

    _run_ff([
        ffmpeg, "-y", *inputs, "-filter_complex", ";".join(vf_parts + af_parts),
        "-map", f"[{cur_v}]", "-map", f"[{cur_a}]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", str(body_mp4),
    ])

    # Subtle auto-ducked calm ambience under voiceover
    sfx = ensure_sfx_bank()
    final_video = out_dir / "final_video.mp4"
    _run_ff([
        ffmpeg, "-y", "-i", str(body_mp4), "-stream_loop", "-1", "-i", str(sfx["calm_ambience"]),
        "-filter_complex",
        "[0:a]asplit=2[vo_main][vo_sc];"
        "[1:a]volume=0.055[amb];"
        "[amb][vo_sc]sidechaincompress=threshold=0.02:ratio=6:attack=25:release=260[amb_d];"
        "[vo_main][amb_d]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[mixa]",
        "-map", "0:v", "-map", "[mixa]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final_video),
    ])

    # Save clean Intro slide as crisp 1280x720 thumbnail
    thumb_path = out_dir / "thumbnail.png"
    intro_src = work / "s01_intro.png"
    if intro_src.exists():
        import shutil
        shutil.copy2(intro_src, thumb_path)

    return {"video_path": final_video, "thumb_path": thumb_path}


def build_beat_synced_editorial_video(
    beats: List[Dict[str, Any]],
    audio_items: List[Tuple[Path, float]],
    out_dir: Path,
    cfg: AppConfig,
    fps: int = 24,
) -> Dict[str, Path]:
    """Build a 16:9 editorial video where EVERY SINGLE SENTENCE triggers an exact-millisecond
    left-infographic reveal AND a sentence-matched right-panel moving video/visual."""
    ffmpeg = find_ffmpeg()
    w, h = 1280, 720
    half_w = w // 2
    work = out_dir / "_editorial_beats"
    work.mkdir(parents=True, exist_ok=True)
    clips: List[Path] = []
    durations: List[float] = []
    logo_p = ASSETS_DIR / "logo.png"

    for idx, (bt, (aud_p, dur)) in enumerate(zip(beats, audio_items), start=1):
        kind = bt["kind"]
        clip_p = work / f"beat_{idx:02d}.mp4"
        durations.append(dur)

        if kind == "intro":
            png = render_intro_title_slide(
                bt["title_line1"], bt["title_line2"], Path(bt["product_img"]), logo_p, work / f"b{idx:02d}_intro.png", w, h
            )
            _run_ff([
                ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", str(png), "-i", str(aud_p),
                "-vf", f"scale={w}:{h},fade=t=in:st=0:d=0.4,format=yuv420p",
                "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "broll_pill":
            stock_mp4 = Path(bt["stock_video"])
            pill_png = render_lower_third_pill(bt["pill_text"], work / f"b{idx:02d}_pill.png", w, h)
            _run_ff([
                ffmpeg, "-y", "-stream_loop", "-1", "-i", str(stock_mp4), "-i", str(aud_p), "-loop", "1", "-i", str(pill_png),
                "-filter_complex",
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},eq=contrast=1.05:saturation=1.08,format=yuv420p[bg];"
                f"[2:v]format=rgba,fade=t=in:st=0.25:d=0.35:alpha=1[ov];"
                f"[bg][ov]overlay=0:0:shortest=1[outv]",
                "-map", "[outv]", "-map", "1:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "split_beat":
            # Exact-beat split screen: Left shows bullets[0..visible_count], Right shows THIS sentence's matched video/visual!
            left_png = render_split_checklist_panel(
                bt["heading"], bt["bullets"], int(bt["visible_count"]), work / f"b{idx:02d}_left.png", half_w, h
            )
            right_src = Path(bt["right_media"])
            is_right_vid = right_src.suffix.lower() in (".mp4", ".mov", ".webm")
            if is_right_vid:
                r_in = ["-stream_loop", "-1", "-i", str(right_src)]
                r_vf = f"[1:v]scale={half_w}:{h}:force_original_aspect_ratio=increase,crop={half_w}:{h},fps={fps},eq=contrast=1.05:saturation=1.08,format=yuv420p[R]"
            else:
                frames = max(fps, int(round(dur * fps)))
                step = round(0.14 / frames, 6)
                r_in = ["-loop", "1", "-framerate", str(fps), "-i", str(right_src)]
                r_vf = (
                    f"[1:v]scale={int(half_w * 1.24)}:{int(h * 1.24)}:force_original_aspect_ratio=increase,"
                    f"crop={int(half_w * 1.24)}:{int(h * 1.24)},"
                    f"zoompan=z='min(1.14,1.0+on*{step})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={half_w}x{h}:fps={fps},"
                    f"eq=contrast=1.05:saturation=1.08,format=yuv420p[R]"
                )
            _run_ff([
                ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", str(left_png), *r_in, "-i", str(aud_p),
                "-filter_complex",
                f"[0:v]fps={fps},scale={half_w}:{h},format=yuv420p[L];"
                f"{r_vf};"
                f"[L][R]hstack=inputs=2[outv]",
                "-map", "[outv]", "-map", "2:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "table_beat":
            t_png = render_classification_table(
                bt["subtitle_hi"], bt["columns"], bt["rows"], int(bt["visible_rows"]),
                Path(bt["hero_corner_img"]), work / f"b{idx:02d}_tbl.png", w, h,
            )
            _run_ff([
                ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", str(t_png), "-i", str(aud_p),
                "-vf", f"scale={w}:{h},format=yuv420p",
                "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        elif kind == "outro_cta":
            stock_mp4 = Path(bt["stock_video"])
            left_png = render_outro_cta_panel(logo_p, bt["cta_line"], work / f"b{idx:02d}_outro.png", half_w, h)
            _run_ff([
                ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", str(left_png),
                "-stream_loop", "-1", "-i", str(stock_mp4), "-i", str(aud_p),
                "-filter_complex",
                f"[0:v]fps={fps},scale={half_w}:{h},format=yuv420p[L];"
                f"[1:v]scale={half_w}:{h}:force_original_aspect_ratio=increase,crop={half_w}:{h},fps={fps},eq=contrast=1.05:saturation=1.08,format=yuv420p[R];"
                f"[L][R]hstack=inputs=2[outv]",
                "-map", "[outv]", "-map", "2:a", "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-shortest", str(clip_p),
            ])

        clips.append(clip_p)

    # Smooth 0.25s crossfades between beats (fast, snappy, zero jarring cuts!)
    xfade = 0.25
    body_mp4 = work / "editorial_beats_body.mp4"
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
        nv, na = f"vx{i}", f"ax{i}"
        vf_parts.append(f"[{cur_v}][v{i}]xfade=transition=fade:duration={xfade}:offset={off:.3f}[{nv}]")
        af_parts.append(f"[{cur_a}][a{i}]acrossfade=d={xfade}[{na}]")
        cur_v, cur_a = nv, na
        elapsed = off + durations[i]

    _run_ff([
        ffmpeg, "-y", *inputs, "-filter_complex", ";".join(vf_parts + af_parts),
        "-map", f"[{cur_v}]", "-map", f"[{cur_a}]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", str(body_mp4),
    ])

    sfx = ensure_sfx_bank()
    final_video = out_dir / "final_video.mp4"
    _run_ff([
        ffmpeg, "-y", "-i", str(body_mp4), "-stream_loop", "-1", "-i", str(sfx["calm_ambience"]),
        "-filter_complex",
        "[0:a]asplit=2[vo_main][vo_sc];"
        "[1:a]volume=0.055[amb];"
        "[amb][vo_sc]sidechaincompress=threshold=0.02:ratio=6:attack=25:release=260[amb_d];"
        "[vo_main][amb_d]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[mixa]",
        "-map", "0:v", "-map", "[mixa]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final_video),
    ])

    thumb_path = out_dir / "thumbnail.png"
    intro_src = work / "b01_intro.png"
    if intro_src.exists():
        import shutil
        shutil.copy2(intro_src, thumb_path)

    return {"video_path": final_video, "thumb_path": thumb_path}
