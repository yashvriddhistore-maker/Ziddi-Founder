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
from config import ASSETS_DIR, AppConfig, PALETTE, PIPELINE_STAGES, VIDEO_FORMATS
from engine.aida_planner import (
    build_metadata_text,
    generate_outline,
    generate_script,
    generate_storyboard,
    slugify,
)
from engine.audio_vfx_assembler import assemble_video_and_thumbnail
from engine.local_voice_clone import is_local_clone_available
from engine.media_engine import generate_visuals, generate_voiceovers
from engine.poster import post_approved_project, posting_readiness
from engine.proofreader import run_proofread

app = Flask(__name__, template_folder=str(Path(__file__).resolve().parent / "templates"))
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", TEMPLATES_AUTO_RELOAD=True)
db.init_db()


def _auth_enabled() -> bool:
    return bool(os.getenv("STUDIO_PASSWORD", "").strip())


@app.before_request
def _require_login():
    """Block all public access whenever STUDIO_PASSWORD is set in the environment."""
    if not _auth_enabled():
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


def _est_total_sec(format_key: str, quality: str = "preview") -> int:
    if quality == "preview":
        return 22 if format_key == "short" else 45
    return 65 if format_key == "short" else 140


def enqueue_render(pid: int, offline_mode: bool = False, quality: str = "preview") -> None:
    _ensure_worker()
    p = db.get_project(pid)
    est = _est_total_sec((p or {}).get("format_key", "detailed"), quality=quality)
    ahead = _render_queue.qsize()
    label = "480p Fast Preview" if quality == "preview" else "1080p HD Final Master"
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

    outline, overflow = generate_outline(p, cfg)
    script = generate_script(p, outline, cfg)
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
    q_label = "480p Fast Preview" if quality == "preview" else "1080p HD Final Master"
    total_est = _est_total_sec(p.get("format_key", "detailed"), quality=quality)
    start_ts = str(int(time.time()))
    db.update_project(
        project_id,
        current_stage="voiceover_and_visuals",
        status="Processing",
        render_quality=quality,
        progress=f"[{q_label}] Stage 5A · Preparing locked narrator voiceover...",
        progress_pct=15,
        eta_seconds=int(total_est * 0.85),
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
        db.update_project(
            project_id,
            progress=f"[{q_label}] Stage 5A · Generating {v_label}...",
            progress_pct=18,
        )
        audio_items = generate_voiceovers(
            scenes, work / "audio", p["language"], cfg, offline_mode=offline_mode, voice_mode=voice_mode
        )
        db.update_project(
            project_id,
            progress=f"[{q_label}] Stage 5B · Matching {len(scenes)} real topic visuals...",
            progress_pct=42,
            eta_seconds=int(total_est * 0.58),
        )
        topic_hint = f"{p.get('topic', '')} {p.get('item_focus', '')} {p.get('origin_context', '')}"
        image_paths = generate_visuals(
            scenes, work / "images", p["format_key"], cfg, offline_mode=offline_mode, topic_hint=topic_hint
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
        db.update_project(
            project_id,
            storyboard_json=sb,
            media_manifest_json=manifest,
            current_stage="assembled_video_preview",
            progress=f"[{q_label}] Stage 6 · Assembling VFX, auto-ducked SFX & narrator thumbnail...",
            progress_pct=62,
            eta_seconds=int(total_est * 0.38),
        )

        assembled = assemble_video_and_thumbnail(sb, image_paths, audio_items, p["format_key"], out_dir, cfg, quality=quality)
        meta_text = build_metadata_text(sb, cfg, chapter_timestamps=assembled["chapters"])
        (out_dir / "youtube_metadata.txt").write_text(meta_text, encoding="utf-8")
        (out_dir / "storyboard.json").write_text(json.dumps(sb, indent=2, ensure_ascii=False), encoding="utf-8")

        db.update_project(
            project_id,
            out_dir=str(out_dir),
            video_path=str(assembled["video_path"]),
            thumb_path=str(assembled["thumb_path"]),
            metadata_text=meta_text,
            current_stage="automated_proofreading",
            progress=f"[{q_label}] Stage 7 · Running automated proofreading checks...",
            progress_pct=92,
            eta_seconds=4,
        )

        updated = db.get_project(project_id)
        report = run_proofread(updated, cfg)  # type: ignore[arg-type]

        if quality == "hd1080" and was_approved:
            db.update_project(
                project_id,
                proof_report_json=report,
                current_stage="auto_posting",
                status="Approved",
                render_quality="hd1080",
                progress="100% Complete — Final 1080p HD Master ready for Auto-Posting!",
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
                progress="100% Preview Ready (480p Fast) — Approve (OK) to render Final 1080p HD Master",
                progress_pct=100,
                eta_seconds=0,
                error="",
            )
        return db.get_project(project_id)  # type: ignore[return-value]
    except Exception as exc:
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
            "brand": cfg.brand_name,
            "system_type": "cloud_web_app",
            "projects": len(db.list_projects()),
            "posting": posting_readiness(cfg),
        }
    )


@app.route("/api/projects", methods=["GET"])
def api_list_projects():
    cfg = _cfg()
    projs = db.list_projects()
    active = [p for p in projs if p.get("status") in ("Queued", "Processing")]
    batch_eta = sum(int(p.get("eta_seconds") or _est_total_sec(p.get("format_key", "detailed"))) for p in active)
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
    v_mode = payload.get("voice_mode") if payload.get("voice_mode") in ("fast", "cloned") else default_v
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
    return jsonify({"project": p})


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
    quality = payload.get("quality") if payload.get("quality") in ("preview", "hd1080") else "preview"

    if sync:
        try:
            proj = _run_render_and_proofread(pid, offline_mode=offline, quality=quality)
            return jsonify({"project": proj})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    enqueue_render(pid, offline_mode=offline, quality=quality)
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


@app.route("/api/projects/<int:pid>/kaizen/chat", methods=["POST"])
def api_kaizen_chat(pid: int):
    """Kaizen Learning Chatbot: learn permanently from user feedback, apply to current video, and rebuild."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    data = request.get_json(force=True, silent=True) or {}
    msg = (data.get("message") or "").strip()
    if not msg:
        return jsonify({"error": "Please type your feedback for the Kaizen Coach."}), 400

    save_rule = bool(data.get("save_rule", True))
    auto_rebuild = bool(data.get("auto_rebuild", True))
    sync_mode = bool(data.get("sync", False))
    offline_mode = bool(data.get("offline", False))

    cats = _classify_kaizen_categories(msg)
    primary_cat = cats[0]
    db.add_kaizen_chat(pid, "user", msg, category=", ".join(cats))

    cfg = _cfg()
    if not p.get("storyboard_json"):
        p = _run_plan_stages(pid)

    sb = dict(p["storyboard_json"] or {})
    sb = _apply_feedback_to_storyboard(sb, msg, cfg)

    # Apply VFX camera movement variety when VFX/static/motion mentioned
    actions_taken: List[str] = []
    if "VFX" in cats:
        vfx_cycle = ("gentle_push_in_zoom", "slow_pan", "tilt", "gentle_pull_out_zoom")
        for i, sc in enumerate(sb.get("scenes") or []):
            sc.setdefault("vfx_spec", {})["camera_movement"] = vfx_cycle[i % len(vfx_cycle)]
        actions_taken.append("720p 24fps Smooth Ken Burns VFX (Zoom/Pan/Tilt + Crossfade + Warm Grade) ON kiya")

    # Apply Voice engine preference
    voice_mode = data.get("voice_mode") or p.get("voice_mode") or ("cloned" if is_local_clone_available() else "fast")
    low = msg.lower()
    if "Voice" in cats:
        if any(k in low for k in ("fast", "neural", "madhur")):
            voice_mode = "fast"
            actions_taken.append("Voice ko Fast Neural Voice par set kiya")
        elif is_local_clone_available():
            voice_mode = "cloned"
            actions_taken.append("Aapki Cloned Voice (XTTS-v2 — Rahul Vats) activate ki")

    if "Story / Script" in cats:
        actions_taken.append("Story / Script & narration me aapka feedback apply kiya")
    if "Visuals" in cats:
        actions_taken.append("Topic-matched real visuals & visual prompts update kiye")
    if not actions_taken:
        actions_taken.append("Storyboard aur render settings me aapka input apply kiya")

    saved_rule_id = None
    if save_rule:
        saved_rule_id = db.add_kaizen_rule(primary_cat, msg, source_project_id=pid)

    # Clear cached audio, images, and clips so fresh voice + VFX always rebuild cleanly
    out_dir_str = p.get("out_dir") or ""
    if out_dir_str:
        import shutil
        work_dir = Path(out_dir_str) / "_work"
        for sub in ("audio", "images", "clips_preview", "clips_hd1080"):
            sub_p = work_dir / sub
            if sub_p.exists():
                shutil.rmtree(sub_p, ignore_errors=True)

    rev_num = int(p.get("revision_count") or 0) + 1
    rev_log = list(p.get("revision_log_json") or [])
    rev_log.append({"rev": rev_num, "at": db.now(), "feedback": msg, "categories": cats, "voice_mode": voice_mode})

    db.update_project(
        pid,
        storyboard_json=sb,
        voice_mode=voice_mode,
        revision_count=rev_num,
        revision_log_json=rev_log,
        reviewer_note=f"Kaizen Rev #{rev_num} [{', '.join(cats)}]: {msg}",
        approval_decision="",
        status="Draft",
        current_stage="storyboard",
        progress=f"Kaizen Rev #{rev_num} applied — rebuilding with updated VFX/Voice/Script...",
        error="",
    )

    coach_reply = (
        f"Samajh gaya! [{', '.join(cats)}] feedback note kar liya.\n"
        f"• Is video (#{pid}) me: " + "; ".join(actions_taken) + ".\n"
        + (
            f"• 🧠 Kaizen Memory me Rule #{saved_rule_id} permanently save ho gaya — ab aage banne wale har naye video me ye rule automatically apply hoga!\n"
            if saved_rule_id
            else ""
        )
        + (f"• 🔄 Revision #{rev_num} rebuild start kar diya hai!" if auto_rebuild else "• Changes save ho gaye hain.")
    )
    db.add_kaizen_chat(pid, "coach", coach_reply, category=", ".join(cats))

    if auto_rebuild:
        if sync_mode:
            proj = _run_render_and_proofread(pid, offline_mode=offline_mode, quality="preview")
            return jsonify(
                {
                    "project": proj,
                    "revision": rev_num,
                    "reply": coach_reply,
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
            "chats": db.list_kaizen_chats(pid),
            "rules": db.list_kaizen_rules(active_only=True),
        }
    ), 202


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
    sync_upgrade = bool(data.get("sync", False))
    offline = bool(data.get("offline", False))

    db.update_project(
        pid,
        status="Approved",
        approval_decision="OK",
        reviewer_note=note or "OK",
        approved_at=db.now(),
        current_stage="auto_posting",
        progress="Approved (OK) — Upgrading to Final 1080p HD Master..." if (upgrade_1080 and p.get("render_quality") != "hd1080") else "Approved (OK) — ready for Auto-Posting",
    )

    if upgrade_1080 and p.get("render_quality") != "hd1080":
        if sync_upgrade:
            proj = _run_render_and_proofread(pid, offline_mode=offline, quality="hd1080")
            return jsonify({"project": proj})
        enqueue_render(pid, offline_mode=offline, quality="hd1080")

    return jsonify({"project": db.get_project(pid)})


@app.route("/api/projects/<int:pid>/post", methods=["POST"])
def api_post(pid: int):
    """Stage 9: Approval-gated auto-posting (403 unless Human Approval == 'OK')."""
    p = db.get_project(pid)
    if not p:
        return jsonify({"error": "Project not found"}), 404
    if p.get("status") != "Approved" or p.get("approval_decision") != "OK":
        return jsonify({"error": "Blocked by Approval Gate: Human Final Approval ('OK') is required first."}), 403

    data = request.get_json(force=True, silent=True) or {}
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
