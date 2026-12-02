"""Stage 9: Approval-Gated Cloud Auto-Posting (YouTube Data API v3 + Social Webhook)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any, Dict

from PIL import Image

from config import AppConfig


def posting_readiness(cfg: AppConfig) -> Dict[str, Any]:
    yt_secret = cfg.storage_dir / "client_secret.json"
    yt_token = cfg.storage_dir / "youtube_token.json"
    return {
        "youtube_connected": yt_secret.exists() and yt_token.exists(),
        "webhook_configured": bool(cfg.social_post_webhook_url),
        "youtube_secret_path": str(yt_secret),
    }


def post_approved_project(project: Dict[str, Any], cfg: AppConfig) -> Dict[str, Any]:
    """Strictly requires human final approval ('OK') before posting."""
    if project.get("status") != "Approved" or project.get("approval_decision") != "OK":
        raise PermissionError("Human Final Approval ('OK') is required before auto-posting.")

    video_path = Path(project.get("video_path") or "")
    thumb_path = Path(project.get("thumb_path") or "")
    if not video_path.exists():
        raise FileNotFoundError(f"Rendered video missing: {video_path}")

    results: Dict[str, Any] = {"youtube": None, "webhook": None}
    ready = posting_readiness(cfg)

    # 1. YouTube upload (if OAuth token is present in cloud storage)
    if ready["youtube_connected"]:
        from google.auth.transport.requests import Request  # type: ignore
        from google.oauth2.credentials import Credentials  # type: ignore
        from googleapiclient.discovery import build  # type: ignore
        from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload  # type: ignore

        token_path = cfg.storage_dir / "youtube_token.json"
        creds = Credentials.from_authorized_user_file(
            str(token_path),
            ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"],
        )
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")

        yt = build("youtube", "v3", credentials=creds)
        sb = project.get("storyboard_json") or {}
        title = (sb.get("title") or project["topic"])[:100]
        desc = project.get("metadata_text") or sb.get("description_summary") or ""
        privacy = project.get("privacy") or "private"
        publish_at = (project.get("publish_at") or "").strip()

        status_body: Dict[str, Any] = {
            "privacyStatus": "private" if publish_at else privacy,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,
        }
        if publish_at:
            status_body["publishAt"] = publish_at

        req = yt.videos().insert(
            part="snippet,status",
            body={
                "snippet": {"title": title, "description": desc, "categoryId": "22"},
                "status": status_body,
            },
            media_body=MediaFileUpload(str(video_path), chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4"),
        )
        resp = None
        while resp is None:
            _, resp = req.next_chunk()

        vid = resp["id"]
        thumb_ok = False
        if thumb_path.exists():
            try:
                buf = BytesIO()
                Image.open(thumb_path).convert("RGB").save(buf, format="JPEG", quality=88)
                yt.thumbnails().set(videoId=vid, media_body=MediaIoBaseUpload(BytesIO(buf.getvalue()), mimetype="image/jpeg")).execute()
                thumb_ok = True
            except Exception:
                pass
        results["youtube"] = {"video_id": vid, "url": f"https://youtu.be/{vid}", "privacy": status_body["privacyStatus"], "thumbnail_uploaded": thumb_ok}

    # 2. Optional Cloud Social Webhook (n8n / Make / Buffer / Instagram / Facebook)
    if ready["webhook_configured"]:
        import requests  # type: ignore

        payload = {
            "brand": cfg.brand_name,
            "project_id": project["id"],
            "slug": project["slug"],
            "title": (project.get("storyboard_json") or {}).get("title") or project["topic"],
            "format": project["format_key"],
            "landing_url": cfg.landing_url_for(project["slug"]),
            "metadata_text": project.get("metadata_text") or "",
            "youtube": results["youtube"],
        }
        r = requests.post(cfg.social_post_webhook_url, json=payload, timeout=30)
        r.raise_for_status()
        results["webhook"] = {"status_code": r.status_code, "ok": True}

    if not results["youtube"] and not results["webhook"]:
        raise RuntimeError(
            "No posting channel connected yet. Add YouTube OAuth token in STORAGE_DIR or set SOCIAL_POST_WEBHOOK_URL in .env."
        )

    return results
