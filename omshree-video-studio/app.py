#!/usr/bin/env python3
"""OM SHREE Cloud-Ready Web App: 9-Stage Editable Video Pipeline + Post-Click Landing Page."""

from __future__ import annotations

import csv
import hmac
import io
import json
import os
import queue
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session, url_for

import db
from brand_bible import BRAND_BIBLE
from config import ASSETS_DIR, AppConfig, PALETTE, PIPELINE_STAGES, VIDEO_FORMATS, find_ffmpeg
from engine.aida_planner import (
    build_metadata_text,
    generate_outline,
    generate_script,
    generate_storyboard,
    slugify,
)
from engine.audio_vfx_assembler import (
    _is_low_ram_cloud,
    assemble_video_and_thumbnail,
    clear_cancel_render,
    request_cancel_render,
)
from engine.kaizen_agent import apply_scene_updates_to_storyboard, run_gate_specialist_agent, run_kaizen_agent_turn
from engine.local_voice_clone import VOICES_DIR, is_local_clone_available, list_voice_samples
from engine.media_engine import generate_visuals, generate_voiceovers
from engine.poster import post_approved_project, posting_readiness
from engine.proofreader import run_proofread
from engine.topic_researcher import research_topic_and_landing_page

app = Flask(__name__, template_folder=str(Path(__file__).resolve().parent / "templates"))


def _persistent_secret_key() -> str:
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    key_file = AppConfig.from_env().storage_dir / ".secret_key"
    try:
        if key_file.exists():
            saved = key_file.read_text(encoding="utf-8").strip()
            if len(saved) >= 32:
                return saved
        fresh = secrets.token_hex(32)
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text(fresh, encoding="utf-8")
        return fresh
    except Exception:
        return secrets.token_hex(32)


app.secret_key = _persistent_secret_key()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", TEMPLATES_AUTO_RELOAD=True)
db.init_db()


def _auth_enabled() -> bool:
    return bool(os.getenv("STUDIO_PASSWORD", "").strip())


@app.before_request
def _require_login():
    """Block public cloud access whenever STUDIO_PASSWORD is set, while keeping Local PC (127.0.0.1) friction-free."""
    if not _auth_enabled():
        return None
    if request.remote_addr in ("127.0.0.1", "::1") and request.host.startswith(("127.0.0.1", "localhost")):
        return None
    if request.path in ("/login", "/logout", "/api/health", "/static-logo"):
        return None
    if session.get("studio_auth") is True:
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "Authentication required"}), 401
    return redirect(url_for("login_page"))


@app.route("/static-logo")
def static_logo():
    p = ASSETS_DIR / "logo.png"
    return send_file(str(p), conditional=True) if p.exists() else abort(404)


@app.route("/login", methods=["GET", "POST"])
def login_page():
    cfg = _cfg()
    if not _auth_enabled():
        return redirect(url_for("studio_home"))
    error = ""
    if request.method == "POST":
        want_user = os.getenv("STUDIO_USERNAME", "admin").strip()
        want_pass = os.getenv("STUDIO_PASSWORD", "").strip()
        got_user = (request.form.get("username") or "").strip()
        got_pass = request.form.get("password") or ""
        if hmac.compare_digest(got_user, want_user) and hmac.compare_digest(got_pass, want_pass):
            session["studio_auth"] = True
            return redirect(url_for("studio_home"))
        error = "गलत यूज़रनेम या पासवर्ड — कृपया दोबारा प्रयास करें।"
    return render_template("login.html", brand=cfg.brand_name, error=error)


@app.route("/logout")
def logout_page():
    session.clear()
    return redirect(url_for("login_page"))

# Sequential background render queue: (project_id, offline_mode, quality)
_render_queue: "queue.Queue[tuple[int, bool, str]]" = queue.Queue()
_worker_lock = threading.Lock()
_worker_started = False


def _ensure_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return

        def _loop() -> None:
            while True:
                pid, offline, quality = _render_queue.get()
                try:
                    _run_render_and_proofread(pid, offline_mode=offline, quality=quality)
                except Exception as exc:
                    print(f"[BulkWorker] Project #{pid} ({quality}) failed: {exc}")
                finally:
                    _render_queue.task_done()

        threading.Thread(target=_loop, daemon=True, name="omshree-render-worker").start()
        _worker_started = True


# Observed actual render times on this host: (format_key, quality) -> seconds
_observed_render_sec: Dict[tuple[str, str], float] = {}


def _est_total_sec(format_key: str, quality: str = "preview") -> int:
    """Return a conservative initial estimate (with +15% safety buffer) based on real host speed."""
    key = (format_key, quality)
    if key in _observed_render_sec:
        return max(15, int(round(_observed_render_sec[key] * 1.15)))
    low_ram = _is_low_ram_cloud()
    if low_ram:
        # Render 0.5 vCPU / 512MB conservative baselines (never under-promise)
        if quality == "preview":
            return 240 if format_key == "short" else 480
        if quality == "hd720":
            return 540 if format_key == "short" else 960
        return 900 if format_key == "short" else 1500
    # Local PC multi-core baselines (conservative)
    if quality == "preview":
        return 30 if format_key == "short" else 60
    if quality == "hd720":
        return 65 if format_key == "short" else 140
    return 110 if format_key == "short" else 240


def _quality_label(quality: str) -> str:
    if quality == "hd1080":
        return "1080p Full HD Master"
    if quality == "hd720":
        return "720p HD Master"
    return "480p Fast Preview"


def enqueue_render(pid: int, offline_mode: bool = False, quality: str = "preview") -> None:
    _ensure_worker()
    p = db.get_project(pid)
    est = _est_total_sec((p or {}).get("format_key", "detailed"), quality=quality)
    ahead = _render_queue.qsize()
    label = _quality_label(quality)
    db.update_project(
        pid,
        status="Queued",
        render_quality=quality,
        progress=f"Queued for {label} (#{ahead + 1} in line)",
        progress_pct=5,
        eta_seconds=est * (ahead + 1),
    )
    _render_queue.put((pid, offline_mode, quality))


def _cfg() -> AppConfig:
    return AppConfig.from_env()


def _apply_kaizen_rules_to_project(project_id: int, storyboard: Dict[str, Any], cfg: AppConfig) -> tuple[Dict[str, Any], str | None, List[int]]:
    """Auto-apply all learned Kaizen rules to every newly planned video so the studio continuously improves."""
    rules = db.list_kaizen_rules(active_only=True)
    if not rules:
        return storyboard, None, []

    forced_voice: str | None = None
    applied_ids: List[int] = []
    scenes = list(storyboard.get("scenes") or [])
    vfx_cycle = ("gentle_push_in_zoom", "slow_pan", "tilt", "gentle_pull_out_zoom")

    for r in rules:
        txt = (r.get("rule_text") or "").strip()
        low = txt.lower()
        cat = (r.get("category") or "").lower()
        applied_ids.append(int(r["id"]))

        if cat == "voice" or any(k in low for k in ("clone", "meri voice", "apni voice", "meri aawaz", "apni aawaz", "my voice")):
            if is_local_clone_available() and "fast" not in low:
                forced_voice = "cloned"
        if cat == "vfx" or any(k in low for k in ("vfx", "static", "zoom", "pan", "tilt", "motion", "smooth")):
            for i, sc in enumerate(scenes):
                sc.setdefault("vfx_spec", {})["camera_movement"] = vfx_cycle[i % len(vfx_cycle)]
        if cat in ("story / script", "visuals", "general") and txt:
            for sc in scenes:
                sc["visual_prompt"] = f"{sc.get('visual_prompt', '')} | Kaizen: {txt[:90]}".strip(" |")

    storyboard["scenes"] = scenes
    storyboard["kaizen_rules_applied"] = [r["rule_text"] for r in rules]
    return storyboard, forced_voice, applied_ids


def _run_plan_stages(project_id: int) -> Dict[str, Any]:
    """Run Stages 2 -> 3 -> 4 (Outline + Overflow -> AIDA Script -> VFX/SFX Storyboard) with Kaizen Memory."""
    cfg = _cfg()
    p = db.get_project(project_id)
    if not p:
        raise ValueError("Project not found")

    active_rules = db.list_kaizen_rules(active_only=True)
    outline, overflow = generate_outline(p, cfg, kaizen_rules=active_rules)
    script = generate_script(p, outline, cfg, kaizen_rules=active_rules)
    storyboard = generate_storyboard(p, outline, script, cfg)
    storyboard, forced_voice, applied_ids = _apply_kaizen_rules_to_project(project_id, storyboard, cfg)
    meta = build_metadata_text(storyboard, cfg)

    updates: Dict[str, Any] = dict(
        outline_json=outline,
        next_video_ideas_json=overflow,
        script_json=script,
        storyboard_json=storyboard,
        metadata_text=meta,
        current_stage="storyboard",
        status="Draft",
        progress=f"Plan ready ({len(applied_ids)} Kaizen rules applied) — click Render Video",
        error="",
    )
    if forced_voice and p.get("voice_mode") != forced_voice:
        updates["voice_mode"] = forced_voice
    db.update_project(project_id, **updates)
    db.increment_kaizen_applied(applied_ids)
    return db.get_project(project_id)  # type: ignore[return-value]


def _run_render_and_proofread(project_id: int, offline_mode: bool = False, quality: str = "preview") -> Dict[str, Any]:
    """Run Stages 5 -> 6 -> 7 in fast 'preview' (480p) or final 'hd1080' (1080p) quality."""
    cfg = _cfg()
    p = db.get_project(project_id)
    if not p:
        raise ValueError("Project not found")

    if not p.get("storyboard_json"):
        p = _run_plan_stages(project_id)

    was_approved = p.get("approval_decision") == "OK"
    clear_cancel_render(project_id)
    fmt_key = p.get("format_key", "detailed")
    q_label = _quality_label(quality)
    baseline_est = float(_est_total_sec(fmt_key, quality=quality))
    start_ts = str(int(time.time()))
    start_mono = time.monotonic()
    s6_start_mono: float | None = None

    def _report_progress(pct: int, msg: str, stage: str | None = None, s6_frac: float | None = None) -> None:
        elapsed = max(1.0, time.monotonic() - start_mono)
        if s6_frac is not None and s6_start_mono is not None and s6_frac >= 0.12:
            # True FFmpeg-measured speed (since FFmpeg is ~85-95% of total render time)
            s6_elapsed = max(1.0, time.monotonic() - s6_start_mono)
            s6_projected_total = s6_elapsed / min(0.96, s6_frac)
            s6_remaining = max(15.0, (s6_projected_total - s6_elapsed) * 1.20)
            if s6_frac < 0.35:
                remaining = max(s6_remaining, (baseline_est - elapsed) * 1.15)
            else:
                remaining = s6_remaining
        else:
            # Before FFmpeg scenes are timed, never drop below conservative baseline
            remaining = max(30.0, (baseline_est - elapsed) * 1.15)
        upd: Dict[str, Any] = dict(
            progress=f"[{q_label}] {msg}",
            progress_pct=int(pct),
            eta_seconds=int(round(remaining)),
        )
        if stage:
            upd["current_stage"] = stage
        db.update_project(project_id, **upd)

    db.update_project(
        project_id,
        current_stage="voiceover_and_visuals",
        status="Processing",
        render_quality=quality,
        progress=f"[{q_label}] Stage 5A · Preparing locked narrator voiceover...",
        progress_pct=4,
        eta_seconds=int(round(baseline_est)),
        render_started_at=start_ts,
        error="",
    )

    try:
        sb = p["storyboard_json"]
        scenes = sb.get("scenes") or []
        out_dir = cfg.outputs_dir / f"proj_{project_id}_{p['slug']}_{p['format_key']}"
        work = out_dir / "_work"
        work.mkdir(parents=True, exist_ok=True)

        voice_mode = p.get("voice_mode") or "fast"
        v_label = "Cloned Voice (Rahul Vats)" if voice_mode == "cloned" else "Fast Neural Voice"
        _report_progress(5, f"Stage 5A · Generating {v_label} (0/{len(scenes)} scenes)...")

        def _on_vo(done: int, total: int) -> None:
            pct = 5 + int(5 * (done / max(1, total)))
            _report_progress(pct, f"Stage 5A · Voiceover {done}/{total} scenes ready")

        audio_items = generate_voiceovers(
            scenes, work / "audio", p["language"], cfg, offline_mode=offline_mode, voice_mode=voice_mode, progress_cb=_on_vo
        )
        _report_progress(10, f"Stage 5B · Matching {len(scenes)} topic visuals...")

        def _on_vis(done: int, total: int) -> None:
            pct = 10 + int(5 * (done / max(1, total)))
            _report_progress(pct, f"Stage 5B · Prepared visual {done}/{total}")

        topic_hint = f"{p.get('topic', '')} {p.get('item_focus', '')} {p.get('origin_context', '')}"
        image_paths = generate_visuals(
            scenes, work / "images", p["format_key"], cfg, offline_mode=offline_mode, topic_hint=topic_hint, progress_cb=_on_vis, cta_url=p.get("cta_url") or ""
        )

        for sc, (_, dur) in zip(scenes, audio_items):
            sc["actual_duration_sec"] = round(dur, 2)

        manifest = {
            "voice": "XTTS-v2 Cloned (Rahul Vats)" if voice_mode == "cloned" else cfg.narrator.voice_for(p["language"]),
            "voice_mode": voice_mode,
            "tempo_rate": cfg.narrator.tempo_rate,
            "scenes_rendered": len(scenes),
            "total_vo_sec": round(sum(d for _, d in audio_items), 2),
            "quality": quality,
        }
        db.update_project(project_id, storyboard_json=sb, media_manifest_json=manifest)
        s6_start_mono = time.monotonic()
        _report_progress(15, "Stage 6 · Starting FFmpeg scene rendering...", stage="assembled_video_preview", s6_frac=0.0)

        def _on_asm(frac_s6: float, msg: str) -> None:
            f_clamped = max(0.0, min(1.0, frac_s6))
            pct = 15 + int(79 * f_clamped)
            if "__ETA__" in msg:
                clean_msg, eta_str = msg.split("__ETA__", 1)
                try:
                    exact_eta = max(2, int(eta_str.strip()))
                    db.update_project(
                        project_id,
                        progress=f"[{q_label}] {clean_msg.strip()}",
                        progress_pct=int(pct),
                        eta_seconds=exact_eta,
                    )
                    return
                except Exception:
                    msg = clean_msg.strip()
            _report_progress(pct, msg, s6_frac=f_clamped)

        assembled = assemble_video_and_thumbnail(
            sb, image_paths, audio_items, p["format_key"], out_dir, cfg, quality=quality, progress_cb=_on_asm, project_id=project_id
        )
        meta_text = build_metadata_text(sb, cfg, chapter_timestamps=assembled["chapters"])
        (out_dir / "youtube_metadata.txt").write_text(meta_text, encoding="utf-8")
        (out_dir / "storyboard.json").write_text(json.dumps(sb, indent=2, ensure_ascii=False), encoding="utf-8")

        db.update_project(
            project_id,
            out_dir=str(out_dir),
            video_path=str(assembled["video_path"]),
            thumb_path=str(assembled["thumb_path"]),
            metadata_text=meta_text,
        )
        _report_progress(94, "Stage 7 · Running automated proofreading checks...", stage="automated_proofreading")

        # Calibrate host speed memory from actual measured wall-clock time
        actual_total = max(5.0, time.monotonic() - start_mono)
        key = (fmt_key, quality)
        prev_obs = _observed_render_sec.get(key)
        _observed_render_sec[key] = actual_total if prev_obs is None else (0.4 * prev_obs + 0.6 * actual_total)

        updated = db.get_project(project_id)
        report = run_proofread(updated, cfg)  # type: ignore[arg-type]

        if quality in ("hd720", "hd1080") and was_approved:
            db.update_project(
                project_id,
                proof_report_json=report,
                current_stage="auto_posting",
                status="Approved",
                render_quality=quality,
                progress=f"100% Complete — Final {_quality_label(quality)} ready!",
                progress_pct=100,
                eta_seconds=0,
                error="",
            )
        else:
            db.update_project(
                project_id,
                proof_report_json=report,
                current_stage="human_final_approval",
                status="Needs Approval",
                render_quality=quality,
                approval_decision="",
                progress=f"100% Ready ({_quality_label(quality)}) — Review & Approve to export 720p / 1080p Master",
                progress_pct=100,
                eta_seconds=0,
                error="",
            )
        return db.get_project(project_id)  # type: ignore[return-value]
    except Exception as exc:
        if "CANCELLED_BY_USER" in str(exc):
            db.update_project(project_id, status="Draft", progress="⏹️ Export cancelled by user", progress_pct=0, eta_seconds=0, error="")
            return db.get_project(project_id)  # type: ignore[return-value]
        db.update_project(project_id, status="Failed", progress="Failed", progress_pct=0, eta_seconds=0, error=str(exc))
        raise


# ---------------------------------------------------------------------------
# Web UI Routes (Studio Dashboard + Post-Click Landing Page)
# ---------------------------------------------------------------------------

@app.route("/")
def studio_home():
    cfg = _cfg()
    return render_template(
        "studio.html",
        brand=cfg.brand_name,
        palette=PALETTE,
        stages=PIPELINE_STAGES,
        formats=VIDEO_FORMATS,
        narrator=cfg.narrator.to_dict(),
        local_clone_available=is_local_clone_available(),
    )


# ---------------------------------------------------------------------------
# Studio API Routes
# ---------------------------------------------------------------------------

@app.route("/api/health")
def api_health():
    cfg = _cfg()
    return jsonify(
        {
            "ok": True,
            "build": "shree-3part-v3",
            "agent_name": BRAND_BIBLE["agent_name"],
            "brand": cfg.brand_name,
            "system_type": "cloud_web_app",
            "projects": len(db.list_projects()),
            "posting": posting_readiness(cfg),
        }
    )


def _enrich_live_timing(p: Dict[str, Any]) -> Dict[str, Any]:
    """Attach live elapsed_seconds so UI never shows stale/misleading timing."""
    if p.get("status") == "Processing" and p.get("render_started_at"):
        try:
            started = int(p["render_started_at"])
            p["elapsed_seconds"] = max(0, int(time.time()) - started)
        except Exception:
            p["elapsed_seconds"] = 0
    else:
        p["elapsed_seconds"] = 0
    return p


@app.route("/api/projects", methods=["GET"])
def api_list_projects():
    cfg = _cfg()
    projs = [_enrich_live_timing(p) for p in db.list_projects()]
    active = [p for p in projs if p.get("status") in ("Queued", "Processing")]
    batch_eta = sum(
        int(p.get("eta_seconds") or _est_total_sec(p.get("format_key", "detailed"), p.get("render_quality") or "preview"))
        for p in active
    )
    return jsonify(
        {
            "projects": projs,
            "posting": posting_readiness(cfg),
            "queue_stats": {"active_count": len(active), "batch_eta_seconds": batch_eta},
        }
    )


@app.route("/api/projects", methods=["POST"])
def api_create_project():
    payload: Dict[str, Any] = request.get_json(force=True, silent=True) or {}
    topic = (payload.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "Topic is required"}), 400

    fmt = payload.get("format_key") if payload.get("format_key") in VIDEO_FORMATS else "detailed"
    default_v = "cloned" if is_local_clone_available() else "fast"
    raw_vm = str(payload.get("voice_mode") or "").strip()
    v_mode = raw_vm if (raw_vm in ("fast", "cloned") or raw_vm.startswith("voice:")) else default_v
    slug = slugify(payload.get("slug") or topic)
    pid = db.create_project(
        {
            "slug": slug,
            "topic": topic,
            "format_key": fmt,
            "language": payload.get("language") or "hi",
            "voice_mode": v_mode,
            "item_focus": payload.get("item_focus") or "Authentic Nepali Rudraksha",
            "origin_context": payload.get("origin_context") or "Nepal vs Indonesia origin & natural structure",
            "granth_ref": payload.get("granth_ref") or "शिव पुराण एवं सनातन ऋषि परंपरा",
            "cta_url": (payload.get("cta_url") or "").strip(),
            "privacy": payload.get("privacy") or "private",
            "status": "Draft",
            "current_stage": "topic_input",
        }
    )
    if payload.get("auto_plan", True):
        proj = _run_plan_stages(pid)
        return jsonify({"project": proj}), 201
    return jsonify({"project": db.get_project(pid)}), 201


@app.route("/api/projects/<int:pid>", methods=["GET"])
def api_get_project(pid: int):
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    return jsonify({"project": _enrich_live_timing(p)})


@app.route("/api/projects/<int:pid>", methods=["DELETE"])
def api_delete_project(pid: int):
    db.delete_project(pid)
    return jsonify({"deleted": pid})


@app.route("/api/projects/<int:pid>/stage/<stage_id>", methods=["PUT"])
def api_edit_stage(pid: int, stage_id: str):
    """Allow direct editing of every editable pipeline stage from the dashboard."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if stage_id == "auto_posting":
        return jsonify({"error": "auto_posting stage is not directly editable"}), 403

    data = request.get_json(force=True, silent=True) or {}
    if stage_id == "topic_input":
        v_mode = data.get("voice_mode", p.get("voice_mode", "fast"))
        if v_mode not in ("fast", "cloned"):
            v_mode = "fast"
        db.update_project(
            pid,
            topic=data.get("topic", p["topic"]),
            format_key=data.get("format_key", p["format_key"]),
            language=data.get("language", p["language"]),
            voice_mode=v_mode,
            item_focus=data.get("item_focus", p["item_focus"]),
            origin_context=data.get("origin_context", p["origin_context"]),
            granth_ref=data.get("granth_ref", p["granth_ref"]),
            cta_url=data.get("cta_url", p.get("cta_url", "")),
        )
    elif stage_id == "summary_and_chapter_outline":
        db.update_project(
            pid,
            outline_json=data.get("outline_json", p["outline_json"]),
            next_video_ideas_json=data.get("next_video_ideas_json", p["next_video_ideas_json"]),
        )
    elif stage_id == "script":
        db.update_project(pid, script_json=data.get("script_json", p["script_json"]))
    elif stage_id == "storyboard":
        db.update_project(pid, storyboard_json=data.get("storyboard_json", p["storyboard_json"]))
    elif stage_id == "assembled_video_preview":
        db.update_project(pid, metadata_text=data.get("metadata_text", p["metadata_text"]))
    elif stage_id == "automated_proofreading":
        db.update_project(pid, proof_notes=data.get("proof_notes", p["proof_notes"]))
    else:
        return jsonify({"error": f"Unknown editable stage: {stage_id}"}), 400

    return jsonify({"project": db.get_project(pid)})


@app.route("/api/projects/<int:pid>/run/plan", methods=["POST"])
def api_run_plan(pid: int):
    try:
        proj = _run_plan_stages(pid)
        return jsonify({"project": proj})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/projects/<int:pid>/run/render", methods=["POST"])
def api_run_render(pid: int):
    payload = request.get_json(force=True, silent=True) or {}
    sync = bool(payload.get("sync", False))
    offline = bool(payload.get("offline", False))
    quality = payload.get("quality") if payload.get("quality") in ("preview", "hd720", "hd1080") else "preview"

    if sync:
        try:
            proj = _run_render_and_proofread(pid, offline_mode=offline, quality=quality)
            return jsonify({"project": proj})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    enqueue_render(pid, offline_mode=offline, quality=quality)
    return jsonify({"project": db.get_project(pid)}), 202


# ---------------------------------------------------------------------------
# 3-Part Quality-First Studio Endpoints (Part 1 Audio -> Part 2 Visuals -> Part 3 Master)
# ---------------------------------------------------------------------------

def _project_work_dir(p: Dict[str, Any], cfg: AppConfig) -> tuple[Path, Path]:
    out_dir = Path(p["out_dir"]) if p.get("out_dir") else (cfg.outputs_dir / f"proj_{p['id']}_{p['slug']}_{p['format_key']}")
    work = out_dir / "_work"
    work.mkdir(parents=True, exist_ok=True)
    return out_dir, work


@app.route("/api/brand-bible", methods=["GET"])
def api_brand_bible():
    return jsonify({"brand_bible": BRAND_BIBLE})


@app.route("/api/projects/<int:pid>/cancel", methods=["POST"])
def api_cancel_render(pid: int):
    """Immediately stop/cancel an active export or background step."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    killed = request_cancel_render(pid)
    db.update_project(pid, status="Draft", progress="⏹️ Export stopped by user", progress_pct=0, eta_seconds=0, error="")
    return jsonify({"ok": True, "terminated_ffmpeg": killed, "project": db.get_project(pid)})


@app.route("/api/voices", methods=["GET"])
def api_list_voices():
    """Always list all saved voice samples (default + uploaded), tagging availability clearly."""
    avail = is_local_clone_available()
    samples = list_voice_samples()
    if not avail:
        for s in samples:
            s["label"] = s["label"] + " [Run on Local PC]"
    return jsonify({"clone_available": avail, "voices": samples})


@app.route("/api/voices/upload", methods=["POST"])
def api_upload_voice_sample():
    """Upload a new male/female reference voice sample (.wav/.mp3/.m4a) for offline XTTS-v2 cloning."""
    import re as _re
    import subprocess

    f = request.files.get("file")
    label = (request.form.get("name") or "").strip()
    if not f or not f.filename:
        return jsonify({"error": "Please select a voice sample audio file (.wav/.mp3/.m4a)"}), 400
    stem = _re.sub(r"[^a-zA-Z0-9_-]+", "_", label or Path(f.filename).stem).strip("_").lower()[:36] or f"voice_{int(time.time())}"
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    raw_p = VOICES_DIR / f"_tmp_{stem}{Path(f.filename).suffix or '.wav'}"
    out_wav = VOICES_DIR / f"{stem}.wav"
    f.save(str(raw_p))

    ffmpeg = find_ffmpeg()
    # Clean mic recording for crisp XTTS-v2 cloning: trim rumble (<80Hz), gentle vocal warmth & loudness leveling
    proc = subprocess.run(
        [
            ffmpeg, "-y", "-i", str(raw_p),
            "-af", "highpass=f=80,lowpass=f=11000,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "24000", "-ac", "1", str(out_wav),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="ignore",
    )
    raw_p.unlink(missing_ok=True)
    if proc.returncode != 0 or not out_wav.exists():
        return jsonify({"error": "Could not convert voice sample audio file"}), 400
    return jsonify({"ok": True, "voice_key": f"voice:{stem}", "voices": list_voice_samples()})


@app.route("/api/research-topic", methods=["POST"])
def api_research_topic():
    """Step 0: Break down topic, find connected Devi/Devta & famous Granth, and read optional Landing Page URL."""
    data = request.get_json(force=True, silent=True) or {}
    topic = (data.get("topic") or "").strip()
    cta_url = (data.get("cta_url") or "").strip()
    language = (data.get("language") or "hi").strip()
    if not topic:
        return jsonify({"error": "Pehle koi Video Topic likhein (jaise 'Haldi Mala')."}), 400
    cfg = _cfg()
    result = research_topic_and_landing_page(topic, cta_url, language, cfg)
    return jsonify({"research": result})


@app.route("/api/storage/cleanup", methods=["POST"])
def api_storage_cleanup():
    """Safely delete old/unapproved or all video projects + free their disk files."""
    import shutil

    cfg = _cfg()
    data = request.get_json(force=True, silent=True) or {}
    mode = (data.get("mode") or "unapproved").strip().lower()
    if mode not in ("unapproved", "all"):
        return jsonify({"error": "Invalid cleanup mode"}), 400

    projs = db.list_projects()
    deleted_ids: List[int] = []
    freed_bytes = 0

    def _dir_size(path: Path) -> int:
        if not path.exists():
            return 0
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())

    for p in projs:
        st = (p.get("status") or "").strip()
        if mode == "unapproved" and st in ("Approved", "Posted"):
            continue
        out_str = (p.get("out_dir") or "").strip()
        if out_str:
            out_p = Path(out_str)
            if out_p.exists():
                freed_bytes += _dir_size(out_p)
                shutil.rmtree(out_p, ignore_errors=True)
        db.delete_project(int(p["id"]))
        deleted_ids.append(int(p["id"]))

    # When clearing all, also remove any orphan proj_* folders in outputs_dir
    if mode == "all" and cfg.outputs_dir.exists():
        for child in cfg.outputs_dir.iterdir():
            if child.is_dir() and child.name.startswith("proj_"):
                freed_bytes += _dir_size(child)
                shutil.rmtree(child, ignore_errors=True)

    return jsonify({
        "ok": True,
        "mode": mode,
        "deleted_count": len(deleted_ids),
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
    })


@app.route("/api/projects/<int:pid>/gate-agent", methods=["POST"])
def api_gate_specialist_agent(pid: int):
    """Dedicated domain-specialist AI Agent inside each Gate (script | audio | visuals | compile)."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    data = request.get_json(force=True, silent=True) or {}
    gate = (data.get("gate") or "script").strip().lower()
    instruction = (data.get("instruction") or "").strip()
    if not instruction:
        return jsonify({"error": "Pehle apna instruction bolein ya likhein."}), 400
    if gate not in ("script", "audio", "visuals", "compile"):
        return jsonify({"error": "Invalid gate"}), 400

    cfg = _cfg()
    if not p.get("storyboard_json"):
        p = _run_plan_stages(pid)

    active_rules = db.list_kaizen_rules(active_only=True)
    out = run_gate_specialist_agent(gate, p, instruction, active_rules, cfg)

    sb = dict(p["storyboard_json"] or {})
    sb, touched = apply_scene_updates_to_storyboard(sb, out.get("scene_updates") or [])

    # Keep script_json narrations in sync when script or audio specialist edits narrations
    script_json = p.get("script_json")
    if touched and isinstance(script_json, dict) and isinstance(script_json.get("sections"), list):
        by_idx = {int(sc.get("id", i + 1)): sc for i, sc in enumerate(sb.get("scenes") or [])}
        for i, sec in enumerate(script_json["sections"], start=1):
            if i in by_idx and by_idx[i].get("narration"):
                sec["narration"] = by_idx[i]["narration"]

    upd: Dict[str, Any] = {"storyboard_json": sb}
    if script_json is not None:
        upd["script_json"] = script_json
    db.update_project(pid, **upd)

    # Silently learn reusable rule in background Kaizen memory
    rule_txt = (out.get("kaizen_rule") or "").strip()
    if rule_txt:
        cat_map = {"script": "Story / Script", "audio": "Voice", "visuals": "Visuals", "compile": "VFX"}
        existing = {(r.get("rule_text") or "").strip().lower() for r in active_rules}
        if rule_txt.lower() not in existing:
            db.add_kaizen_rule(cat_map.get(gate, "General"), rule_txt, source_project_id=pid)

    return jsonify({
        "ok": True,
        "gate": gate,
        "specialist": out["specialist"],
        "reply": out["reply"],
        "scenes_updated": touched,
        "powered_by": out["powered_by"],
        "project": db.get_project(pid),
    })


@app.route("/api/projects/<int:pid>/gates", methods=["POST"])
def api_set_gate(pid: int):
    """Strict 3-Human-Gate controller: script -> audio -> visuals."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    data = request.get_json(force=True, silent=True) or {}
    gate = (data.get("gate") or "").strip().lower()
    approved = 1 if bool(data.get("approved", True)) else 0

    upd: Dict[str, Any] = {}
    # Optional inline script narration edits saved alongside Gate 1 approval
    if gate == "script":
        edited_scenes = data.get("scenes")
        if isinstance(edited_scenes, list) and p.get("storyboard_json"):
            sb = dict(p["storyboard_json"])
            sc_list = list(sb.get("scenes") or [])
            by_id = {int(s.get("id", i + 1)): s for i, s in enumerate(sc_list)}
            for item in edited_scenes:
                sid = int(item.get("id", 0))
                if sid in by_id and isinstance(item.get("narration"), str) and item["narration"].strip():
                    narr = item["narration"].strip()
                    by_id[sid]["narration"] = narr
                    by_id[sid]["subtitle"] = narr if len(narr) <= 72 else (narr[:69].rsplit(" ", 1)[0] + "…")
            sb["scenes"] = sc_list
            upd["storyboard_json"] = sb
        upd["script_approved"] = approved
        if not approved:
            upd["audio_approved"] = 0
            upd["visuals_approved"] = 0
        upd["progress"] = "Gate 1 Approved: Script locked — ab Gate 2 (Audio) generate & sun kar approve karein" if approved else "Gate 1 Unlocked: Script editable"
    elif gate == "audio":
        if approved and not int(p.get("script_approved") or 0):
            return jsonify({"error": "Pehle Gate 1 (Script) approve karein!"}), 400
        upd["audio_approved"] = approved
        if not approved:
            upd["visuals_approved"] = 0
        upd["progress"] = "Gate 2 Approved: Audio locked — ab Gate 3 (Visuals) preview & approve karein" if approved else "Gate 2 Unlocked: Audio editable"
    elif gate == "visuals":
        if approved and not int(p.get("audio_approved") or 0):
            return jsonify({"error": "Pehle Gate 2 (Audio) approve karein!"}), 400
        upd["visuals_approved"] = approved
        upd["progress"] = "Gate 3 Approved: Visuals locked — ab 480p Fast Preview compile karein!" if approved else "Gate 3 Unlocked: Visuals editable"
    else:
        return jsonify({"error": "Invalid gate (use script, audio, or visuals)"}), 400

    db.update_project(pid, **upd)
    return jsonify({"project": db.get_project(pid)})


@app.route("/api/projects/<int:pid>/part-media", methods=["GET"])
def api_part_media(pid: int):
    """Return all currently generated scene audios & visuals so the Pop-up Wizard can display them anytime."""
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    _, work = _project_work_dir(p, cfg)
    sb = p.get("storyboard_json") or {}
    scenes = sb.get("scenes") or []
    audio_scenes = []
    visual_scenes = []
    for idx, sc in enumerate(scenes, start=1):
        wav_p = work / "audio" / f"scene_{idx:02d}.wav"
        if wav_p.exists() and wav_p.stat().st_size > 2000:
            audio_scenes.append({
                "scene_id": idx,
                "title": sc.get("chapter_title", f"Scene {idx}"),
                "narration": sc.get("narration", ""),
                "duration_sec": sc.get("actual_duration_sec") or 0,
                "audio_url": f"/media/{pid}/scene-audio/{idx}",
            })
        png_p = work / "images" / f"scene_{idx:02d}.png"
        mp4_p = work / "images" / f"scene_{idx:02d}.mp4"
        if png_p.exists() and png_p.stat().st_size > 2000:
            visual_scenes.append({
                "scene_id": idx,
                "title": sc.get("chapter_title", f"Scene {idx}"),
                "is_video": False,
                "visual_url": f"/media/{pid}/scene-visual/{idx}",
            })
        elif mp4_p.exists() and mp4_p.stat().st_size > 10000:
            visual_scenes.append({
                "scene_id": idx,
                "title": sc.get("chapter_title", f"Scene {idx}"),
                "is_video": True,
                "visual_url": f"/media/{pid}/scene-visual/{idx}",
            })
    return jsonify({
        "project": _enrich_live_timing(p),
        "audio_scenes": audio_scenes,
        "visual_scenes": visual_scenes,
    })


@app.route("/api/projects/<int:pid>/part1/audio", methods=["POST"])
def api_part1_audio(pid: int):
    """Part 1 (Gate 2): Async background scene-by-scene audio generation with live % & real-speed ETA."""
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if not int(p.get("script_approved") or 0):
        return jsonify({"error": "🔒 Gate 1 Locked: Pehle Script dekh kar 'Approve Script' karein, phir Audio banega!"}), 400
    if not p.get("storyboard_json"):
        p = _run_plan_stages(pid)

    data = request.get_json(force=True, silent=True) or {}
    force = bool(data.get("force", False))
    voice_mode = data.get("voice_mode") or p.get("voice_mode") or ("cloned" if is_local_clone_available() else "fast")
    out_dir, work = _project_work_dir(p, cfg)
    audio_dir = work / "audio"
    if force and audio_dir.exists():
        import shutil
        shutil.rmtree(audio_dir, ignore_errors=True)

    sb = dict(p["storyboard_json"] or {})
    scenes = sb.get("scenes") or []
    n_scenes = max(1, len(scenes))
    # Conservative initial estimate: XTTS-v2 cloned voice ~28s/scene on CPU; fast neural ~5s/scene
    per_scene_est = 28.0 if voice_mode == "cloned" else 6.0
    init_eta = int(round(n_scenes * per_scene_est * 1.15))
    start_ts = str(int(time.time()))

    db.update_project(
        pid,
        out_dir=str(out_dir),
        voice_mode=voice_mode,
        status="Processing",
        current_stage="voiceover_and_visuals",
        progress=f"🎙️ Generating Audio (0/{n_scenes} scenes)...",
        progress_pct=5,
        eta_seconds=init_eta,
        render_started_at=start_ts,
        error="",
    )

    def _bg_audio() -> None:
        t0 = time.monotonic()
        try:
            def _on_vo(done: int, total: int) -> None:
                elapsed = max(1.0, time.monotonic() - t0)
                pct = max(8, min(96, int(round(100 * (done / max(1, total))))))
                avg_per_sc = elapsed / max(1, done)
                rem = max(3.0, (total - done) * avg_per_sc * 1.20)
                db.update_project(
                    pid,
                    progress=f"🎙️ Audio Ready: Scene {done}/{total}",
                    progress_pct=pct,
                    eta_seconds=int(round(rem)),
                )

            audio_items = generate_voiceovers(
                scenes, audio_dir, p["language"], cfg, offline_mode=False, voice_mode=voice_mode, progress_cb=_on_vo
            )
            for sc, (_, dur) in zip(scenes, audio_items):
                sc["actual_duration_sec"] = round(dur, 2)
            db.update_project(
                pid,
                storyboard_json=sb,
                status="Draft",
                progress=f"✅ Part 1 Audio Complete ({len(scenes)} scenes) — Listen & Approve!",
                progress_pct=100,
                eta_seconds=0,
                error="",
            )
        except Exception as exc:
            db.update_project(pid, status="Failed", progress="Audio generation failed", progress_pct=0, eta_seconds=0, error=str(exc))

    threading.Thread(target=_bg_audio, daemon=True, name=f"audio-{pid}").start()
    return jsonify({"project": _enrich_live_timing(db.get_project(pid)), "started": True}), 202


@app.route("/api/projects/<int:pid>/part1/audio/<int:scene_idx>/upload", methods=["POST"])
def api_part1_upload_audio(pid: int, scene_idx: int):
    """Upload a real human voiceover clip for a specific scene (normalized to scene_XX.wav)."""
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "No audio file uploaded"}), 400

    out_dir, work = _project_work_dir(p, cfg)
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    raw_up = audio_dir / f"scene_{scene_idx:02d}_upload{Path(f.filename).suffix or '.mp3'}"
    norm_wav = audio_dir / f"scene_{scene_idx:02d}.wav"
    f.save(str(raw_up))

    import subprocess
    ffmpeg = find_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-y", "-i", str(raw_up), "-af", "apad=pad_dur=0.45", "-ar", "44100", "-ac", "2", str(norm_wav)],
        capture_output=True, text=True, encoding="utf-8", errors="ignore",
    )
    if proc.returncode != 0:
        return jsonify({"error": "Could not decode uploaded audio file"}), 400
    db.update_project(pid, out_dir=str(out_dir))
    return jsonify({"ok": True, "scene_id": scene_idx, "audio_url": f"/media/{pid}/scene-audio/{scene_idx}"})


@app.route("/media/<int:pid>/scene-audio/<int:scene_idx>")
def media_scene_audio(pid: int, scene_idx: int):
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        abort(404)
    _, work = _project_work_dir(p, cfg)
    wav = work / "audio" / f"scene_{scene_idx:02d}.wav"
    return send_file(str(wav), conditional=True) if wav.exists() else abort(404)


@app.route("/api/projects/<int:pid>/part2/visuals", methods=["POST"])
def api_part2_visuals(pid: int):
    """Part 2 (Gate 3): Async background strictly topic-matched scene visual prep with live % & ETA."""
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if not int(p.get("audio_approved") or 0):
        return jsonify({"error": "🔒 Gate 2 Locked: Pehle Audio sun kar 'Approve Audio' karein, phir Visuals banenge!"}), 400
    if not p.get("storyboard_json"):
        p = _run_plan_stages(pid)

    data = request.get_json(force=True, silent=True) or {}
    force = bool(data.get("force", False))
    out_dir, work = _project_work_dir(p, cfg)
    img_dir = work / "images"
    if force and img_dir.exists():
        import shutil
        shutil.rmtree(img_dir, ignore_errors=True)

    sb = p["storyboard_json"]
    scenes = sb.get("scenes") or []
    n_scenes = max(1, len(scenes))
    topic_hint = f"{p.get('topic', '')} {p.get('item_focus', '')} {p.get('origin_context', '')}"
    init_eta = int(round(n_scenes * 8.0 * 1.15))
    start_ts = str(int(time.time()))

    db.update_project(
        pid,
        out_dir=str(out_dir),
        status="Processing",
        current_stage="voiceover_and_visuals",
        progress=f"🖼️ Preparing Visuals (0/{n_scenes} scenes)...",
        progress_pct=5,
        eta_seconds=init_eta,
        render_started_at=start_ts,
        error="",
    )

    def _bg_visuals() -> None:
        t0 = time.monotonic()
        try:
            def _on_vis(done: int, total: int) -> None:
                elapsed = max(1.0, time.monotonic() - t0)
                pct = max(8, min(96, int(round(100 * (done / max(1, total))))))
                avg_per_sc = elapsed / max(1, done)
                rem = max(3.0, (total - done) * avg_per_sc * 1.20)
                db.update_project(
                    pid,
                    progress=f"🖼️ Visual Ready: Scene {done}/{total}",
                    progress_pct=pct,
                    eta_seconds=int(round(rem)),
                )

            shuffle_seed = int(time.time()) if force else 0
            generate_visuals(
                scenes, img_dir, p["format_key"], cfg, offline_mode=False, topic_hint=topic_hint, progress_cb=_on_vis, shuffle_seed=shuffle_seed, cta_url=p.get("cta_url") or ""
            )
            db.update_project(
                pid,
                status="Draft",
                progress=f"✅ Part 2 Visuals Complete ({n_scenes} scenes) — Inspect & Approve!",
                progress_pct=100,
                eta_seconds=0,
                error="",
            )
        except Exception as exc:
            db.update_project(pid, status="Failed", progress="Visual prep failed", progress_pct=0, eta_seconds=0, error=str(exc))

    threading.Thread(target=_bg_visuals, daemon=True, name=f"visuals-{pid}").start()
    return jsonify({"project": _enrich_live_timing(db.get_project(pid)), "started": True}), 202


@app.route("/api/projects/<int:pid>/part2/visual/<int:scene_idx>/upload", methods=["POST"])
def api_part2_upload_visual(pid: int, scene_idx: int):
    """Upload a custom topic-accurate image or video clip for a specific scene."""
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "No visual file uploaded"}), 400

    out_dir, work = _project_work_dir(p, cfg)
    img_dir = work / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(f.filename).suffix.lower()
    out_png = img_dir / f"scene_{scene_idx:02d}.png"
    out_mp4 = img_dir / f"scene_{scene_idx:02d}.mp4"
    out_png.unlink(missing_ok=True)
    out_mp4.unlink(missing_ok=True)

    if ext in (".mp4", ".mov", ".webm"):
        f.save(str(out_mp4))
        is_vid = True
    else:
        from PIL import Image
        im = Image.open(f.stream).convert("RGB")
        im.save(out_png, quality=94)
        is_vid = False

    db.update_project(pid, out_dir=str(out_dir))
    return jsonify({"ok": True, "scene_id": scene_idx, "is_video": is_vid, "visual_url": f"/media/{pid}/scene-visual/{scene_idx}"})


@app.route("/media/<int:pid>/scene-visual/<int:scene_idx>")
def media_scene_visual(pid: int, scene_idx: int):
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        abort(404)
    _, work = _project_work_dir(p, cfg)
    for ext in (".png", ".mp4"):
        fp = work / "images" / f"scene_{scene_idx:02d}{ext}"
        if fp.exists():
            return send_file(str(fp), conditional=True)
    abort(404)


@app.route("/api/projects/<int:pid>/part3/assemble", methods=["POST"])
def api_part3_assemble(pid: int):
    """Final Compile: Assemble 480p Fast Preview (or 720p/1080p after approval) using locked Audio + Visuals."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if not int(p.get("visuals_approved") or 0):
        return jsonify({"error": "🔒 Gate 3 Locked: Pehle Visuals dekh kar 'Approve Visuals' karein, phir video compile hoga!"}), 400
    payload = request.get_json(force=True, silent=True) or {}
    quality = payload.get("quality") if payload.get("quality") in ("preview", "hd720", "hd1080") else "preview"
    enqueue_render(pid, offline_mode=False, quality=quality)
    return jsonify({"project": db.get_project(pid)}), 202


@app.route("/api/projects/bulk", methods=["POST"])
def api_bulk_create():
    """Import 10-500 keywords (pasted lines or uploaded CSV/TXT) and optionally auto-start sequential production."""
    format_key = "detailed"
    language = "hi"
    cta_url = ""
    granth_ref = "शिव पुराण एवं सनातन ऋषि परंपरा"
    origin_context = "नेपाल बनाम इंडोनेशिया की प्राकृतिक उत्पत्ति"
    auto_start = True
    offline = False
    rows: List[Dict[str, str]] = []

    if request.content_type and "multipart/form-data" in request.content_type:
        format_key = request.form.get("format_key", "detailed")
        language = request.form.get("language", "hi")
        cta_url = (request.form.get("cta_url") or "").strip()
        granth_ref = (request.form.get("granth_ref") or granth_ref).strip()
        origin_context = (request.form.get("origin_context") or origin_context).strip()
        auto_start = request.form.get("auto_start", "true").lower() in ("true", "1", "yes", "on")
        offline = request.form.get("offline", "false").lower() in ("true", "1", "yes")
        file = request.files.get("file")
        if file:
            raw_text = file.read().decode("utf-8-sig", errors="ignore")
            if file.filename and file.filename.lower().endswith(".csv"):
                reader = csv.DictReader(io.StringIO(raw_text))
                if reader.fieldnames and any(h.strip().lower() in ("topic", "keyword", "keywords", "title") for h in reader.fieldnames):
                    for r in reader:
                        norm = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
                        t = norm.get("topic") or norm.get("keyword") or norm.get("keywords") or norm.get("title") or ""
                        if t:
                            rows.append(norm | {"topic": t})
                else:
                    for line in raw_text.splitlines():
                        t = line.split(",")[0].strip().strip('"')
                        if t and t.lower() not in ("topic", "keyword", "keywords"):
                            rows.append({"topic": t})
            else:
                for line in raw_text.splitlines():
                    t = line.strip()
                    if t:
                        rows.append({"topic": t})
    else:
        data = request.get_json(force=True, silent=True) or {}
        format_key = data.get("format_key", "detailed")
        language = data.get("language", "hi")
        cta_url = (data.get("cta_url") or "").strip()
        granth_ref = (data.get("granth_ref") or granth_ref).strip()
        origin_context = (data.get("origin_context") or origin_context).strip()
        auto_start = bool(data.get("auto_start", True))
        offline = bool(data.get("offline", False))
        kw_raw = data.get("keywords") or ""
        if isinstance(kw_raw, list):
            rows = [{"topic": str(k).strip()} for k in kw_raw if str(k).strip()]
        else:
            rows = [{"topic": line.strip()} for line in str(kw_raw).splitlines() if line.strip()]

    if not rows:
        return jsonify({"error": "Provide at least 1 keyword (one per line or CSV upload)."}), 400
    if len(rows) > 500:
        return jsonify({"error": "Max 500 keywords per batch upload."}), 400

    created_ids: List[int] = []
    for item in rows:
        t = item["topic"]
        fk = item.get("format") or item.get("format_key") or format_key
        if fk not in VIDEO_FORMATS:
            fk = format_key if format_key in VIDEO_FORMATS else "detailed"
        lang = item.get("language") or language
        pid = db.create_project(
            {
                "slug": slugify(t),
                "topic": t,
                "format_key": fk,
                "language": lang,
                "item_focus": item.get("item_focus") or t[:48],
                "origin_context": item.get("origin_context") or origin_context,
                "granth_ref": item.get("granth_ref") or granth_ref,
                "cta_url": item.get("cta_url") or cta_url,
                "privacy": "private",
                "status": "Draft",
                "current_stage": "topic_input",
            }
        )
        _run_plan_stages(pid)
        if auto_start:
            enqueue_render(pid, offline_mode=offline)
        created_ids.append(pid)

    return jsonify(
        {
            "created_count": len(created_ids),
            "project_ids": created_ids,
            "auto_started": auto_start,
            "queue_size": _render_queue.qsize(),
        }
    ), 201


@app.route("/api/projects/queue/start", methods=["POST"])
def api_start_all_drafts():
    """Queue all Draft projects for sequential video production."""
    drafts = [p for p in db.list_projects() if p.get("status") == "Draft"]
    for p in reversed(drafts):
        enqueue_render(p["id"], offline_mode=False)
    return jsonify({"queued_count": len(drafts), "queue_size": _render_queue.qsize()})


@app.route("/api/projects/export", methods=["GET"])
def api_export_queue():
    """Export all projects (topics, outlines, scripts, storyboards) as portable JSON for Cloud <-> Local sync."""
    items = []
    for p in db.list_projects():
        items.append(
            {
                "slug": p["slug"],
                "topic": p["topic"],
                "format_key": p["format_key"],
                "language": p["language"],
                "item_focus": p["item_focus"],
                "origin_context": p["origin_context"],
                "granth_ref": p["granth_ref"],
                "cta_url": p.get("cta_url", ""),
                "outline_json": p.get("outline_json"),
                "next_video_ideas_json": p.get("next_video_ideas_json"),
                "script_json": p.get("script_json"),
                "storyboard_json": p.get("storyboard_json"),
                "metadata_text": p.get("metadata_text", ""),
            }
        )
    return jsonify({"brand": _cfg().brand_name, "exported_count": len(items), "projects": items})


@app.route("/api/projects/import", methods=["POST"])
def api_import_queue():
    """Import exported queue JSON from Cloud -> Local (or Local -> Cloud)."""
    data = request.get_json(force=True, silent=True) or {}
    items = data.get("projects") or []
    auto_start = bool(data.get("auto_start", False))
    created = []
    for item in items:
        topic = (item.get("topic") or "").strip()
        if not topic:
            continue
        pid = db.create_project(
            {
                "slug": item.get("slug") or slugify(topic),
                "topic": topic,
                "format_key": item.get("format_key") if item.get("format_key") in VIDEO_FORMATS else "detailed",
                "language": item.get("language") or "hi",
                "item_focus": item.get("item_focus") or "",
                "origin_context": item.get("origin_context") or "",
                "granth_ref": item.get("granth_ref") or "",
                "cta_url": item.get("cta_url") or "",
                "outline_json": item.get("outline_json"),
                "next_video_ideas_json": item.get("next_video_ideas_json"),
                "script_json": item.get("script_json"),
                "storyboard_json": item.get("storyboard_json"),
                "metadata_text": item.get("metadata_text") or "",
                "status": "Draft",
                "current_stage": "storyboard" if item.get("storyboard_json") else "topic_input",
                "progress": "Imported — ready to render",
            }
        )
        if auto_start:
            enqueue_render(pid, offline_mode=False)
        created.append(pid)
    return jsonify({"imported_count": len(created), "project_ids": created}), 201


def _apply_feedback_to_storyboard(sb: Dict[str, Any], feedback: str, cfg: AppConfig) -> Dict[str, Any]:
    """Revise storyboard scenes using Gemini if available, else structured rule-based refinement."""
    scenes = list(sb.get("scenes") or [])
    if not scenes:
        return sb

    # Try Gemini revision first when API key is configured
    if cfg.gemini_api_key:
        try:
            import requests  # type: ignore

            prompt = (
                "You are revising a Hindi/English spiritual video storyboard for brand OM SHREE (narrator: Rahul Vats). "
                "Apply the user's feedback faithfully to the scenes below. Return ONLY valid JSON with key 'scenes' "
                "(same count, keeping id, aida_stage, title, narration, subtitle_text, visual_prompt, stock_query, camera_motion, sfx_cue).\n"
                f"USER FEEDBACK: {feedback}\n"
                f"CURRENT SCENES JSON: {json.dumps(scenes, ensure_ascii=False)}"
            )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={cfg.gemini_api_key}"
            r = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}},
                timeout=30,
            )
            if r.ok:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(txt)
                if isinstance(parsed.get("scenes"), list) and len(parsed["scenes"]) == len(scenes):
                    sb["scenes"] = parsed["scenes"]
                    return sb
        except Exception:
            pass

    # Deterministic local revision fallback (always works offline)
    fb_clean = feedback.strip()
    fb_low = fb_clean.lower()
    for i, sc in enumerate(scenes):
        # Refresh visual prompt & stock query with user's visual cues
        sc["visual_prompt"] = f"{sc.get('visual_prompt', '')} | Revision focus: {fb_clean}".strip(" |")
        if any(k in fb_low for k in ("visual", "photo", "image", "video", "scene", "yantra", "rudraksha", "temple", "moti", "pearl", "mandala")):
            sc["stock_query"] = f"{sc.get('stock_query', '')} {fb_clean[:40]}".strip()
        # Inject user's core content note cleanly into the main body scene (scene 2 or 3)
        if i == min(1, len(scenes) - 1) and len(fb_clean) > 6:
            base_narr = (sc.get("narration") or "").rstrip("।. ")
            if fb_clean[:24] not in base_narr:
                sc["narration"] = f"{base_narr}। विशेष ध्यान दें — {fb_clean}।"
                sc["subtitle_text"] = f"{sc.get('subtitle_text', '')} • {fb_clean[:48]}".strip(" •")
    sb["scenes"] = scenes
    return sb


@app.route("/api/projects/<int:pid>/revise", methods=["POST"])
def api_revise_project(pid: int):
    """Feedback-to-Revise loop: apply user instructions to storyboard/voice/visuals and auto re-render."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    data = request.get_json(force=True, silent=True) or {}
    feedback = (data.get("feedback") or "").strip()
    if not feedback:
        return jsonify({"error": "Please enter your feedback / improvement instructions first."}), 400

    cfg = _cfg()
    if not p.get("storyboard_json"):
        p = _run_plan_stages(pid)

    sb = dict(p["storyboard_json"] or {})
    sb = _apply_feedback_to_storyboard(sb, feedback, cfg)

    # Smart voice_mode update from explicit param or feedback keywords
    voice_mode = data.get("voice_mode") or p.get("voice_mode") or "fast"
    fb_low = feedback.lower()
    if any(k in fb_low for k in ("clone", "cloned", "meri voice", "apni voice", "meri aawaz", "apni aawaz", "my voice")):
        if is_local_clone_available():
            voice_mode = "cloned"
    elif any(k in fb_low for k in ("fast voice", "neural voice", "madhur")):
        voice_mode = "fast"

    # Clear cached scene audio/images so revised voice & visuals always render fresh
    out_dir_str = p.get("out_dir") or ""
    if out_dir_str:
        import shutil
        work_dir = Path(out_dir_str) / "_work"
        for sub in ("audio", "images"):
            sub_p = work_dir / sub
            if sub_p.exists():
                shutil.rmtree(sub_p, ignore_errors=True)

    rev_num = int(p.get("revision_count") or 0) + 1
    rev_log = list(p.get("revision_log_json") or [])
    rev_log.append({"rev": rev_num, "at": db.now(), "feedback": feedback, "voice_mode": voice_mode})

    db.update_project(
        pid,
        storyboard_json=sb,
        voice_mode=voice_mode,
        revision_count=rev_num,
        revision_log_json=rev_log,
        reviewer_note=f"Rev #{rev_num}: {feedback}",
        approval_decision="",
        status="Draft",
        current_stage="storyboard",
        progress=f"Applied Revision #{rev_num} — queuing fresh preview render...",
        error="",
    )

    auto_render = bool(data.get("auto_render", True))
    sync_mode = bool(data.get("sync", False))
    offline_mode = bool(data.get("offline", False))

    if auto_render:
        if sync_mode:
            proj = _run_render_and_proofread(pid, offline_mode=offline_mode, quality="preview")
            return jsonify({"project": proj, "revision": rev_num})
        enqueue_render(pid, offline_mode=offline_mode, quality="preview")

    return jsonify({"project": db.get_project(pid), "revision": rev_num}), 202


def _classify_kaizen_categories(text: str) -> List[str]:
    low = text.lower()
    cats: List[str] = []
    if any(k in low for k in ("voice", "clone", "cloned", "aawaz", "awaz", "bolne", "narrator", "audio")):
        cats.append("Voice")
    if any(k in low for k in ("vfx", "static", "zoom", "pan", "tilt", "motion", "transition", "animation", "effect", "hil", "movement")):
        cats.append("VFX")
    if any(k in low for k in ("visual", "photo", "image", "picture", "scene", "clip", "footage", "background")):
        cats.append("Visuals")
    if any(k in low for k in ("story", "script", "hook", "intro", "outro", "shastra", "content", "point", "dialogue", "kahani")):
        cats.append("Story / Script")
    if any(k in low for k in ("subtitle", "caption", "font", "speed", "slow", "fast", "pace", "music", "sfx")):
        cats.append("Pacing / Subtitles")
    return cats or ["General"]


@app.route("/api/kaizen/rules", methods=["GET"])
def api_list_kaizen_rules():
    return jsonify({"rules": db.list_kaizen_rules(active_only=False)})


@app.route("/api/kaizen/rules/<int:rid>", methods=["DELETE"])
def api_delete_kaizen_rule(rid: int):
    db.delete_kaizen_rule(rid)
    return jsonify({"deleted": rid})


@app.route("/api/projects/<int:pid>/kaizen", methods=["GET"])
def api_get_project_kaizen(pid: int):
    return jsonify(
        {
            "chats": db.list_kaizen_chats(pid),
            "rules": db.list_kaizen_rules(active_only=True),
        }
    )


@app.route("/media/<int:pid>/chat-upload/<path:fname>")
def media_chat_upload(pid: int, fname: str):
    cfg = _cfg()
    p = db.get_project(pid)
    if not p:
        abort(404)
    _, work = _project_work_dir(p, cfg)
    safe_name = Path(fname).name
    fp = work / "chat_uploads" / safe_name
    return send_file(str(fp), conditional=True) if fp.exists() else abort(404)


@app.route("/api/projects/<int:pid>/kaizen/chat", methods=["POST"])
def api_kaizen_chat(pid: int):
    """SHREE AI Studio Agent: supports text, voice, AND image/video attachments."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404

    uploaded_file = None
    if request.content_type and "multipart/form-data" in request.content_type:
        msg = (request.form.get("message") or "").strip()
        save_rule = (request.form.get("save_rule", "true").lower() != "false")
        auto_rebuild = (request.form.get("auto_rebuild", "false").lower() == "true")
        sync_mode = (request.form.get("sync", "false").lower() == "true")
        offline_mode = (request.form.get("offline", "false").lower() == "true")
        uploaded_file = request.files.get("file")
    else:
        data = request.get_json(force=True, silent=True) or {}
        msg = (data.get("message") or "").strip()
        save_rule = bool(data.get("save_rule", True))
        auto_rebuild = bool(data.get("auto_rebuild", False))
        sync_mode = bool(data.get("sync", False))
        offline_mode = bool(data.get("offline", False))

    if not msg and not (uploaded_file and uploaded_file.filename):
        return jsonify({"error": "Kuch bolein, likhein, ya image/video attach karein."}), 400

    cfg = _cfg()
    if not p.get("storyboard_json"):
        p = _run_plan_stages(pid)

    # Handle optional image/video attachment in SHREE chat
    attachment_note = ""
    media_marker = ""
    if uploaded_file and uploaded_file.filename:
        import re as _re
        out_dir, work = _project_work_dir(p, cfg)
        up_dir = work / "chat_uploads"
        up_dir.mkdir(parents=True, exist_ok=True)
        orig_ext = Path(uploaded_file.filename).suffix.lower() or ".png"
        is_vid = orig_ext in (".mp4", ".mov", ".webm", ".mkv")
        safe_stem = _re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(uploaded_file.filename).stem)[:40] or "media"
        saved_name = f"{int(time.time())}_{safe_stem}{orig_ext}"
        saved_path = up_dir / saved_name
        uploaded_file.save(str(saved_path))
        db.update_project(pid, out_dir=str(out_dir))

        media_url = f"/media/{pid}/chat-upload/{saved_name}"
        media_kind = "video" if is_vid else "image"
        media_marker = f"[[MEDIA:{media_url}|{media_kind}]]"

        low_m = msg.lower()
        # 1) If user mentioned a specific scene number (e.g. "scene 2"), apply directly to Part 2 visual!
        m_scene = _re.search(r"(?:scene|सीन)\s*#?\s*(\d+)", low_m)
        if m_scene:
            s_idx = int(m_scene.group(1))
            img_dir = work / "images"
            img_dir.mkdir(parents=True, exist_ok=True)
            (img_dir / f"scene_{s_idx:02d}.png").unlink(missing_ok=True)
            (img_dir / f"scene_{s_idx:02d}.mp4").unlink(missing_ok=True)
            if is_vid:
                import shutil
                shutil.copy2(saved_path, img_dir / f"scene_{s_idx:02d}.mp4")
            else:
                from PIL import Image
                Image.open(saved_path).convert("RGB").save(img_dir / f"scene_{s_idx:02d}.png", quality=94)
            attachment_note = f"Scene #{s_idx} mein ye {media_kind} lock kar diya hai."
        # 2) If user mentioned narrator / character sheet, save to assets/narrator/character_sheet/
        elif any(k in low_m for k in ("character", "narrator", "rahul", "sheet", "कैरेक्टर", "नरेटर", "चेहरा")):
            cs_dir = ASSETS_DIR / "narrator" / "character_sheet"
            cs_dir.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copy2(saved_path, cs_dir / saved_name)
            attachment_note = f"Narrator Character Sheet library mein save kar liya hai ({saved_name})."
        else:
            attachment_note = f"{media_kind.title()} receive ho gaya ({uploaded_file.filename}). Batayein kis scene mein lagana hai (jaise 'Scene 2 mein lagao') ya Character Sheet mein save karu?"

        if not msg:
            msg = f"Shared {media_kind}: {uploaded_file.filename}"

    chat_history = db.list_kaizen_chats(pid)
    active_rules = db.list_kaizen_rules(active_only=True)

    agent_out = run_kaizen_agent_turn(
        project=p,
        user_message=msg,
        chat_history=chat_history,
        active_rules=active_rules,
        cfg=cfg,
        allow_save_rule=save_rule,
    )

    cats = agent_out["categories"]
    stored_user_msg = f"{media_marker}\n{msg}".strip() if media_marker else msg
    db.add_kaizen_chat(pid, "user", stored_user_msg, category=", ".join(cats))

    # Apply structured scene edits (cleanly, never dumping raw chat into narration)
    sb = dict(p["storyboard_json"] or {})
    sb, touched_scenes = apply_scene_updates_to_storyboard(sb, agent_out.get("scene_updates") or [])

    # Sync script_json if any scene narration was rewritten
    script_json = p.get("script_json")
    if touched_scenes and isinstance(script_json, dict) and isinstance(script_json.get("sections"), list):
        by_idx = {int(sc.get("id", i + 1)): sc for i, sc in enumerate(sb.get("scenes") or [])}
        for i, sec in enumerate(script_json["sections"], start=1):
            if i in by_idx and by_idx[i].get("narration"):
                sec["narration"] = by_idx[i]["narration"]

    # Apply voice mode change if agent requested it
    voice_mode = p.get("voice_mode") or ("cloned" if is_local_clone_available() else "fast")
    if agent_out.get("voice_mode") == "fast":
        voice_mode = "fast"
    elif agent_out.get("voice_mode") == "cloned" and is_local_clone_available():
        voice_mode = "cloned"

    # Save distilled reusable Kaizen rules (deduplicated)
    existing_low = {(r.get("rule_text") or "").strip().lower() for r in active_rules}
    saved_rule_ids: List[int] = []
    if save_rule:
        for nr in agent_out.get("new_kaizen_rules") or []:
            rtxt = (nr.get("rule_text") or "").strip()
            rcat = (nr.get("category") or cats[0] or "General").strip()
            if rtxt and rtxt.lower() not in existing_low:
                rid = db.add_kaizen_rule(rcat, rtxt, source_project_id=pid)
                saved_rule_ids.append(rid)
                existing_low.add(rtxt.lower())

    should_rebuild = auto_rebuild or bool(agent_out.get("should_rebuild"))
    changed_anything = bool(touched_scenes) or (voice_mode != p.get("voice_mode"))

    rev_num = int(p.get("revision_count") or 0)
    if changed_anything or should_rebuild:
        rev_num += 1
        rev_log = list(p.get("revision_log_json") or [])
        rev_log.append(
            {
                "rev": rev_num,
                "at": db.now(),
                "feedback": msg,
                "categories": cats,
                "scenes_updated": touched_scenes,
                "voice_mode": voice_mode,
            }
        )
        # Clear cached audio/images/clips only when media needs regeneration
        out_dir_str = p.get("out_dir") or ""
        if out_dir_str and (changed_anything or should_rebuild):
            import shutil
            work_dir = Path(out_dir_str) / "_work"
            for sub in ("audio", "images", "clips_preview", "clips_hd1080"):
                sub_p = work_dir / sub
                if sub_p.exists():
                    shutil.rmtree(sub_p, ignore_errors=True)

        upd_fields: Dict[str, Any] = dict(
            storyboard_json=sb,
            voice_mode=voice_mode,
            revision_count=rev_num,
            revision_log_json=rev_log,
            reviewer_note=f"Kaizen Rev #{rev_num} [{', '.join(cats)}]: {msg[:140]}",
            error="",
        )
        if script_json is not None:
            upd_fields["script_json"] = script_json
        if should_rebuild:
            upd_fields["approval_decision"] = ""
            upd_fields["status"] = "Draft"
            upd_fields["current_stage"] = "storyboard"
            upd_fields["progress"] = f"Kaizen Rev #{rev_num} applied — queuing fresh preview render..."
        db.update_project(pid, **upd_fields)

    # Build clean conversational reply (keep rules silent unless user asks!)
    coach_reply = attachment_note if attachment_note and agent_out.get("powered_by") == "fallback" else (
        f"{attachment_note}\n{agent_out['reply']}".strip() if attachment_note else agent_out["reply"]
    )
    badges: List[str] = []
    if touched_scenes:
        badges.append(f"✏️ Scenes updated: {', '.join('#' + str(s) for s in touched_scenes)}")
    if should_rebuild:
        badges.append(f"🔄 Rev #{rev_num} rebuild queued")
    if badges:
        coach_reply = f"{coach_reply}\n\n" + " · ".join(badges)

    db.add_kaizen_chat(pid, "coach", coach_reply, category=", ".join(cats))

    if should_rebuild:
        if sync_mode:
            proj = _run_render_and_proofread(pid, offline_mode=offline_mode, quality="preview")
            return jsonify(
                {
                    "project": proj,
                    "revision": rev_num,
                    "reply": coach_reply,
                    "powered_by": agent_out["powered_by"],
                    "scenes_updated": touched_scenes,
                    "saved_rule_ids": saved_rule_ids,
                    "rebuilding": True,
                    "suggest_rebuild": False,
                    "chats": db.list_kaizen_chats(pid),
                    "rules": db.list_kaizen_rules(active_only=True),
                }
            )
        enqueue_render(pid, offline_mode=offline_mode, quality="preview")

    return jsonify(
        {
            "project": db.get_project(pid),
            "revision": rev_num,
            "reply": coach_reply,
            "powered_by": agent_out["powered_by"],
            "scenes_updated": touched_scenes,
            "saved_rule_ids": saved_rule_ids,
            "rebuilding": should_rebuild,
            "suggest_rebuild": bool(agent_out.get("suggest_rebuild")) and not should_rebuild,
            "chats": db.list_kaizen_chats(pid),
            "rules": db.list_kaizen_rules(active_only=True),
        }
    ), (202 if should_rebuild else 200)


@app.route("/api/projects/<int:pid>/approve", methods=["POST"])
def api_approve(pid: int):
    """Stage 8: Human Final Approval Gate ('OK' required before Stage 9 auto-posting)."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    data = request.get_json(force=True, silent=True) or {}
    decision = (data.get("decision") or "OK").upper()
    note = (data.get("note") or "").strip()

    if decision == "REJECT":
        db.update_project(
            pid,
            status="Rejected",
            approval_decision="REJECT",
            reviewer_note=note or "Needs revision",
            current_stage="human_final_approval",
            progress="Rejected — edit any stage and re-render",
        )
        return jsonify({"project": db.get_project(pid)})

    if not p.get("video_path") or not Path(p["video_path"]).exists():
        return jsonify({"error": "Render the video before giving final OK approval"}), 400

    report = p.get("proof_report_json") or {}
    fails = (report.get("counts") or {}).get("fail", 0)
    if fails > 0 and not (data.get("override_fail") and note):
        return jsonify({"error": f"Proofreader found {fails} FAIL item(s). Fix them or override with a note."}), 400

    upgrade_1080 = bool(data.get("upgrade_1080", True))
    target_q = data.get("target_quality")
    if target_q not in ("hd720", "hd1080", "none"):
        target_q = "hd1080" if upgrade_1080 else "none"
    sync_upgrade = bool(data.get("sync", False))
    offline = bool(data.get("offline", False))

    do_upgrade = target_q in ("hd720", "hd1080") and p.get("render_quality") != target_q
    db.update_project(
        pid,
        status="Approved",
        approval_decision="OK",
        reviewer_note=note or "OK",
        approved_at=db.now(),
        current_stage="auto_posting",
        progress=f"Approved (OK) — Rendering Final {_quality_label(target_q)}..." if do_upgrade else "Approved (OK) — ready for Auto-Posting",
    )

    if do_upgrade:
        if sync_upgrade:
            proj = _run_render_and_proofread(pid, offline_mode=offline, quality=target_q)
            return jsonify({"project": proj})
        enqueue_render(pid, offline_mode=offline, quality=target_q)

    return jsonify({"project": db.get_project(pid)})


# One-time 6-digit publish auth codes: project_id -> (code, expires_monotonic)
_publish_codes: Dict[int, tuple[str, float]] = {}


@app.route("/api/projects/<int:pid>/post/request-code", methods=["POST"])
def api_request_post_code(pid: int):
    """Generate a 6-digit one-time auth code (5 min TTL) before allowing YouTube auto-post."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if p.get("status") != "Approved" or p.get("approval_decision") != "OK":
        return jsonify({"error": "Pehle Human Final Approval ('OK') dein!"}), 403
    code = f"{secrets.randbelow(900000) + 100000}"
    _publish_codes[pid] = (code, time.monotonic() + 300.0)
    print(f"[PublishAuth] Project #{pid} One-Time YouTube Post Code: {code} (valid 5 min)")
    # Optional: forward OTP to external Telegram/WhatsApp/Email webhook if configured
    otp_hook = os.getenv("PUBLISH_OTP_WEBHOOK_URL", "").strip()
    if otp_hook:
        try:
            import requests  # type: ignore
            requests.post(otp_hook, json={"project_id": pid, "topic": p.get("topic"), "code": code}, timeout=8)
        except Exception:
            pass
    return jsonify({"ok": True, "code": code, "expires_in_sec": 300})


@app.route("/api/projects/<int:pid>/post", methods=["POST"])
def api_post(pid: int):
    """Stage 9: Approval + 6-Digit Auth Code gated auto-posting."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if p.get("status") != "Approved" or p.get("approval_decision") != "OK":
        return jsonify({"error": "Blocked by Approval Gate: Human Final Approval ('OK') is required first."}), 403

    data = request.get_json(force=True, silent=True) or {}
    got_code = str(data.get("publish_code") or "").strip()
    rec = _publish_codes.get(pid)
    if not rec or time.monotonic() > rec[1] or not hmac.compare_digest(got_code, rec[0]):
        return jsonify({"error": "🔐 Invalid or expired 6-digit Publish Auth Code! Please request a fresh code."}), 403
    _publish_codes.pop(pid, None)  # One-time use: consume immediately!

    db.update_project(
        pid,
        privacy=data.get("privacy") or p.get("privacy") or "private",
        publish_at=data.get("publish_at") or p.get("publish_at") or "",
    )
    p = db.get_project(pid)
    try:
        res = post_approved_project(p, _cfg())  # type: ignore[arg-type]
        db.update_project(
            pid,
            status="Posted",
            posting_result_json=res,
            posted_at=db.now(),
            progress="Auto-posted successfully",
            error="",
        )
        return jsonify({"project": db.get_project(pid)})
    except Exception as exc:
        db.update_project(pid, error=str(exc))
        return jsonify({"error": str(exc)}), 400


@app.route("/media/<int:pid>/<kind>")
def serve_media(pid: int, kind: str):
    if kind == "narrator":
        p = _cfg().narrator.portrait_path
        return send_file(str(p), conditional=True) if p.exists() else abort(404)
    if kind == "logo":
        p = ASSETS_DIR / "logo.png"
        return send_file(str(p), conditional=True) if p.exists() else abort(404)

    proj = db.get_project(pid)
    if not proj:
        abort(404)
    target = Path(proj.get("video_path" if kind == "video" else "thumb_path") or "")
    if not target.exists():
        abort(404)
    return send_file(str(target), conditional=True)


def recover_interrupted_jobs() -> None:
    """Re-queue any jobs left in Processing/Queued after a server restart so nothing freezes."""
    for p in reversed(db.list_projects()):
        if p.get("status") in ("Processing", "Queued"):
            q = p.get("render_quality") if p.get("render_quality") in ("preview", "hd1080") else "preview"
            enqueue_render(p["id"], offline_mode=False, quality=q)


if __name__ == "__main__":
    cfg = _cfg()
    recover_interrupted_jobs()
    app.run(host="0.0.0.0", port=cfg.port, debug=False, threaded=True)
