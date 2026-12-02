"""End-to-end verification suite for Yashvriddhi Cloud Video Automation Studio."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as studio


def main() -> None:
    c = studio.app.test_client()

    # 1. Health & Home
    assert c.get("/").status_code == 200
    h = c.get("/api/health").get_json()
    assert h["ok"] and h["brand"] == "Yashvriddhi" and h["system_type"] == "cloud_web_app"
    print("[OK] Studio Home & Health:", h)

    # 2. Create Short (45-60s, 9:16) project -> auto-runs Stages 2, 3, 4
    r = c.post(
        "/api/projects",
        json={
            "topic": "नेपाल बनाम इंडोनेशिया 5 मुखी रुद्राक्ष का प्रामाणिक अंतर",
            "format_key": "short",
            "language": "hi",
            "item_focus": "5 Mukhi Nepali Rudraksha",
            "origin_context": "नेपाल बनाम इंडोनेशिया की प्राकृतिक उत्पत्ति",
            "granth_ref": "शिव पुराण विद्येश्वर संहिता एवं सनातन ऋषि परंपरा",
            "auto_plan": True,
        },
    )
    assert r.status_code == 201, r.data
    proj = r.get_json()["project"]
    pid, slug = proj["id"], proj["slug"]
    assert len(proj["outline_json"]["chapters"]) <= 2
    assert len(proj["next_video_ideas_json"]) >= 2
    assert {s["aida_phase"] for s in proj["storyboard_json"]["scenes"]} == {"Attention", "Interest", "Desire", "Action"}
    print(f"[OK] Short Project #{pid} planned | Chapters: {len(proj['outline_json']['chapters'])} | Overflow: {len(proj['next_video_ideas_json'])}")

    # 3. Verify editable vs non-editable stage rules
    assert c.put(f"/api/projects/{pid}/stage/automated_proofreading", json={"proof_notes": "Checked"}).status_code == 200
    assert c.put(f"/api/projects/{pid}/stage/auto_posting", json={}).status_code == 403
    print("[OK] Stage editability & non-editable auto_posting enforced")

    # 4. Run full FFmpeg VFX + Subtle SFX + Auto-Ducking + Proofread (offline sync test)
    rr = c.post(f"/api/projects/{pid}/run/render", json={"sync": True, "offline": True})
    assert rr.status_code == 200, rr.data
    rp = rr.get_json()["project"]
    rep = rp["proof_report_json"]
    print("[OK] Rendered & Proofread:", rp["status"], "| Proofread:", rep["status"], rep["counts"])
    assert rep["counts"]["fail"] == 0, rep["checks"]
    assert c.get(f"/media/{pid}/video").status_code == 200
    assert c.get(f"/media/{pid}/thumb").status_code == 200

    # 5. Approval Gate MUST block Stage 9 before OK
    assert c.post(f"/api/projects/{pid}/post", json={"privacy": "private"}).status_code == 403
    ap = c.post(f"/api/projects/{pid}/approve", json={"decision": "OK", "note": "Verified calm tone & Shastra context"})
    assert ap.status_code == 200 and ap.get_json()["project"]["status"] == "Approved"
    print("[OK] Human Final Approval Gate verified (403 blocked before OK -> Approved after OK)")

    # 6. Post-Click Landing Page (Chatbot + Direct Order)
    assert c.get(f"/go/{slug}").status_code == 200
    ch = c.post("/api/landing/chat", json={"slug": slug, "message": "Is lab certificate provided?"})
    assert ch.status_code == 200 and "certificate" in ch.get_json()["reply"].lower()
    od = c.post(
        "/api/landing/order",
        json={
            "project_slug": slug,
            "product_name": "5 Mukhi Nepali Rudraksha",
            "customer_name": "Test Seeker",
            "phone": "919876543210",
            "city": "Haridwar",
        },
    )
    assert od.status_code == 201
    print(f"[OK] Post-Click Landing Page (/go/{slug}) Chatbot & Direct Order #{od.get_json()['order_id']} verified")

    # 7. Create a Detailed (135-180s, 16:9) project (max 4 talking points + overflow)
    rd = c.post(
        "/api/projects",
        json={
            "topic": "कर्क राशि के लिए प्राकृतिक मोती और 2 मुखी रुद्राक्ष का शांत मार्गदर्शन",
            "format_key": "detailed",
            "language": "hi",
            "item_focus": "Natural Pearl & 2 Mukhi Nepali Rudraksha",
            "origin_context": "प्राकृतिक समुद्री मोती व नेपाल रुद्राक्ष की उत्पत्ति",
            "granth_ref": "वैदिक ज्योतिष एवं सनातन ऋषि परंपरा",
            "auto_plan": True,
        },
    )
    assert rd.status_code == 201
    dp = rd.get_json()["project"]
    assert len(dp["outline_json"]["chapters"]) == 4
    print(f"[OK] Detailed Project #{dp['id']} planned | Chapters: {len(dp['outline_json']['chapters'])}/4 | Scenes: {len(dp['storyboard_json']['scenes'])}")
    print("\nALL_YASHVRIDDHI_CLOUD_TESTS_PASSED")


if __name__ == "__main__":
    main()
