# Yashvriddhi Cloud Video Automation Studio

Cloud-ready, 9-stage editable web app implementing the **Yashvriddhi** AIDA + Sanatan/Rishi-tradition video automation pipeline (no local-host runtime dependency).

## Key Features
- **Slim AIDA Funnel:** Attention (Sanatan/Rishi edification) → Interest (Summary + Origin/Historical story) → Desire (Calm practical value) → Action (Authenticity rules + CTA to `/go/<slug>`). Enforces max 4 talking points (Detailed) / max 2 (Short) and pushes extra subtopics to `next_video_series_ideas`.
- **Two Formats:** Short (`45–60s`, `9:16`) and Detailed (`135–180s`, `16:9`).
- **Consistent Narrator & Locked Slow-Tempo Voice:** Recurring narrator character (also composited in thumbnails and `ai_avatar_vfx` scenes) with slow, calm narration and natural pauses.
- **Refined VFX & Subtle SFX:** FFmpeg `slow_pan`, `tilt`, `gentle_push_in_zoom`, warm rim-light tone, smooth cross-dissolves, soft whoosh, chapter low-end pulse, and **sidechain auto-ducking** on calm ambience.
- **All 9 Stages Visible & Editable on Dashboard:** Topic → Outline (+ Overflow) → Script → Storyboard (Story/VFX/SFX) → Voiceover & Visuals → Assembled Video Preview → Automated Proofreading → Human Final Approval (`OK`) → Approval-Gated Auto-Posting.
- **Built-In Post-Click Landing Page (`/go/<slug>`):** Lets viewers either **Chat with the Yashvriddhi AI Guide** or **Place a Direct Order** (logged straight to the dashboard).

## Cloud Deployment (Zero Local-Host Dependency)
- **Docker:** `docker compose up --build`
- **Render.com:** Connect repo — `render.yaml` auto-provisions Docker + persistent `/data` disk.
- **Google Cloud Run / Railway:** Deploy `Dockerfile` directly with `PORT=8080` and `STORAGE_DIR=/data`.
