#!/usr/bin/env python3
"""Yashvriddhi Cloud-Ready Web App: 9-Stage Editable Video Pipeline + Post-Click Landing Page."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict

from flask import Flask, abort, jsonify, render_template, request, send_file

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
from engine.media_engine import generate_visuals, generate_voiceovers
from engine.poster import post_approved_project, posting_readiness
from engine.proofreader import run_proofread

app = Flask(__name__, template_folder=str(Path(__file__).resolve().parent / "templates"))
db.init_db()


def _cfg() -> AppConfig:
    return AppConfig.from_env()


def _run_plan_stages(project_id: int) -> Dict[str, Any]:
    """Run Stages 2 -> 3 -> 4 (Outline + Overflow -> AIDA Script -> VFX/SFX Storyboard)."""
    cfg = _cfg()
    p = db.get_project(project_id)
    if not p:
        raise ValueError("Project not found")

    outline, overflow = generate_outline(p, cfg)
    script = generate_script(p, outline, cfg)
    storyboard = generate_storyboard(p, outline, script, cfg)
    meta = build_metadata_text(storyboard, cfg)

    db.update_project(
        project_id,
        outline_json=outline,
        next_video_ideas_json=overflow,
        script_json=script,
        storyboard_json=storyboard,
        metadata_text=meta,
        current_stage="storyboard",
        status="Draft",
        progress="Outline, AIDA Script & Storyboard ready — edit any stage or click Render Video",
        error="",
    )
    return db.get_project(project_id)  # type: ignore[return-value]


def _run_render_and_proofread(project_id: int, offline_mode: bool = False) -> Dict[str, Any]:
    """Run Stages 5 -> 6 -> 7 (Voiceover & Visuals -> FFmpeg Assembly -> Automated Proofreading)."""
    cfg = _cfg()
    p = db.get_project(project_id)
    if not p:
        raise ValueError("Project not found")

    if not p.get("storyboard_json"):
        p = _run_plan_stages(project_id)

    db.update_project(project_id, current_stage="voiceover_and_visuals", status="Processing", progress="Generating locked voiceover & story-synced visuals...", error="")

    try:
        sb = p["storyboard_json"]
        scenes = sb.get("scenes") or []
        out_dir = cfg.outputs_dir / f"proj_{project_id}_{p['slug']}_{p['format_key']}"
        work = out_dir / "_work"
        work.mkdir(parents=True, exist_ok=True)

        audio_items = generate_voiceovers(scenes, work / "audio", p["language"], cfg, offline_mode=offline_mode)
        image_paths = generate_visuals(scenes, work / "images", p["format_key"], cfg, offline_mode=offline_mode)

        for sc, (_, dur) in zip(scenes, audio_items):
            sc["actual_duration_sec"] = round(dur, 2)

        manifest = {
            "voice": cfg.narrator.voice_for(p["language"]),
            "tempo_rate": cfg.narrator.tempo_rate,
            "scenes_rendered": len(scenes),
            "total_vo_sec": round(sum(d for _, d in audio_items), 2),
        }
        db.update_project(
            project_id,
            storyboard_json=sb,
            media_manifest_json=manifest,
            current_stage="assembled_video_preview",
            progress="Assembling VFX (pan/tilt/push-in), subtle SFX + auto-ducking & narrator thumbnail...",
        )

        assembled = assemble_video_and_thumbnail(sb, image_paths, audio_items, p["format_key"], out_dir, cfg)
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
            progress="Running automated proofreading checks...",
        )

        updated = db.get_project(project_id)
        report = run_proofread(updated, cfg)  # type: ignore[arg-type]

        db.update_project(
            project_id,
            proof_report_json=report,
            current_stage="human_final_approval",
            status="Needs Approval",
            approval_decision="",
            progress="Ready for Human Final Approval ('OK' required before auto-posting)",
            error="",
        )
        return db.get_project(project_id)  # type: ignore[return-value]
    except Exception as exc:
        db.update_project(project_id, status="Failed", progress="", error=str(exc))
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
    )


@app.route("/go/<slug>")
def landing_page(slug: str):
    """Post-click AIDA destination: Chat with AI Guide OR Place Direct Order."""
    cfg = _cfg()
    project = db.get_project_by_slug(slug)
    return render_template(
        "landing.html",
        brand=cfg.brand_name,
        slug=slug,
        project=project,
        narrator=cfg.narrator.to_dict(),
        whatsapp_number=cfg.whatsapp_number,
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
            "orders": len(db.list_orders()),
            "posting": posting_readiness(cfg),
        }
    )


@app.route("/api/projects", methods=["GET"])
def api_list_projects():
    cfg = _cfg()
    return jsonify({"projects": db.list_projects(), "orders": db.list_orders(), "posting": posting_readiness(cfg)})


@app.route("/api/projects", methods=["POST"])
def api_create_project():
    payload: Dict[str, Any] = request.get_json(force=True, silent=True) or {}
    topic = (payload.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "Topic is required"}), 400

    fmt = payload.get("format_key") if payload.get("format_key") in VIDEO_FORMATS else "detailed"
    slug = slugify(payload.get("slug") or topic)
    pid = db.create_project(
        {
            "slug": slug,
            "topic": topic,
            "format_key": fmt,
            "language": payload.get("language") or "hi",
            "item_focus": payload.get("item_focus") or "Authentic Nepali Rudraksha",
            "origin_context": payload.get("origin_context") or "Nepal vs Indonesia origin & natural structure",
            "granth_ref": payload.get("granth_ref") or "शिव पुराण एवं सनातन ऋषि परंपरा",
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
        db.update_project(
            pid,
            topic=data.get("topic", p["topic"]),
            format_key=data.get("format_key", p["format_key"]),
            language=data.get("language", p["language"]),
            item_focus=data.get("item_focus", p["item_focus"]),
            origin_context=data.get("origin_context", p["origin_context"]),
            granth_ref=data.get("granth_ref", p["granth_ref"]),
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

    if sync:
        try:
            proj = _run_render_and_proofread(pid, offline_mode=offline)
            return jsonify({"project": proj})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    db.update_project(pid, status="Processing", progress="Render queued...")
    threading.Thread(target=_run_render_and_proofread, args=(pid, offline), daemon=True).start()
    return jsonify({"project": db.get_project(pid)}), 202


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

    db.update_project(
        pid,
        status="Approved",
        approval_decision="OK",
        reviewer_note=note or "OK",
        approved_at=db.now(),
        current_stage="auto_posting",
        progress="Approved (OK) — ready for Auto-Posting",
    )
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


# ---------------------------------------------------------------------------
# Post-Click Landing Page APIs (Chatbot + Direct Order)
# ---------------------------------------------------------------------------

@app.route("/api/landing/chat", methods=["POST"])
def api_landing_chat():
    cfg = _cfg()
    data = request.get_json(force=True, silent=True) or {}
    msg = (data.get("message") or "").strip()
    slug = (data.get("slug") or "").strip()
    if not msg:
        return jsonify({"reply": "Namaste! Ask me about authenticity, origin (Nepal vs Indonesia), lab reports, or how to order."})

    proj = db.get_project_by_slug(slug) if slug else None
    item = (proj.get("item_focus") if proj else None) or "Natural Certified Rudraksha & Gemstones"

    if cfg.gemini_api_key:
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=cfg.gemini_api_key)
            prompt = (
                f"You are the calm, respectful {cfg.brand_name} Sanatan heritage guide chatbot. "
                f"Item context: {item}. Never make guaranteed medical or wealth claims. "
                f"Answer concisely in the same language as the user (Hindi or English), and mention they can place a direct order on this page.\n\nUser: {msg}"
            )
            r = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            return jsonify({"reply": r.text.strip()})
        except Exception:
            pass

    low = msg.lower()
    if any(k in low for k in ("price", "cost", "rate", "कीमत", "रेट", "order", "ऑर्डर")):
        reply = f"Namaste! For {item}, pricing depends on natural origin, weight, and lab certification. You can submit the Direct Order form right beside this chat and our team will share an unedited daylight video & exact quote before dispatch."
    elif any(k in low for k in ("real", "fake", "certificate", "lab", "असली", "नकली", "सर्टिफिकेट")):
        reply = f"Every {item} from {cfg.brand_name} comes with an independent gemological/rudraksha lab certificate, GST invoice, and an unedited daylight inspection video before shipping."
    else:
        reply = f"Namaste! I am the {cfg.brand_name} Guide. We focus on authentic, shastra-aligned {item}. Ask about origin (e.g. Nepal vs Indonesia), wearing rules, lab verification, or use the Direct Order form on this page."
    return jsonify({"reply": reply})


@app.route("/api/landing/order", methods=["POST"])
def api_landing_order():
    data = request.get_json(force=True, silent=True) or {}
    if not (data.get("customer_name") and data.get("phone")):
        return jsonify({"error": "Name and phone number are required"}), 400
    oid = db.create_order(data)
    return jsonify({"order_id": oid, "status": "Confirmed — our team will share a daylight verification video shortly."}), 201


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


if __name__ == "__main__":
    cfg = _cfg()
    app.run(host="0.0.0.0", port=cfg.port, debug=False, threaded=True)
