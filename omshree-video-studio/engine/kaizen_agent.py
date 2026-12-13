"""OM SHREE Kaizen AI Studio Agent — Conversational Gemini-powered creative director with permanent Kaizen self-improvement memory."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from brand_bible import BRAND_BIBLE, brand_bible_prompt_block
from config import AppConfig, ROOT_DIR

SKILLS_DIR = ROOT_DIR / "skills"
_SKILL_FILES = {
    "script": "script_master.md",
    "audio": "audio_sfx_master.md",
    "visuals": "visual_director.md",
    "compile": "vfx_editor.md",
}


def load_gate_skill_text(gate: str) -> str:
    """Load the dedicated domain-mastery Skill markdown file for a given gate."""
    fname = _SKILL_FILES.get(gate)
    if not fname:
        return ""
    p = SKILLS_DIR / fname
    try:
        return p.read_text(encoding="utf-8").strip() if p.exists() else ""
    except Exception:
        return ""


VALID_CATEGORIES = (
    "Story / Script",
    "Visuals",
    "Voice",
    "VFX",
    "Pacing / Subtitles",
    "Narrator",
    "General",
)


def _strip_json_fences(raw: str) -> str:
    s = (raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _call_gemini_agent(system_prompt: str, user_prompt: str, api_key: str) -> Dict[str, Any]:
    """Call Gemini 2.5 Flash (with google-genai SDK or REST fallback) and parse JSON."""
    # 1) Try google-genai SDK first
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                temperature=0.5,
            ),
        )
        return json.loads(_strip_json_fences(resp.text))
    except Exception:
        pass

    # 2) REST API fallback (works even if google-genai version differs)
    import requests  # type: ignore

    for model_name in ("gemini-2.5-flash", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.5},
        }
        r = requests.post(url, json=payload, timeout=35)
        if r.ok:
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(_strip_json_fences(txt))

    raise RuntimeError("Gemini API request failed across available models")


def _classify_categories_fallback(text: str) -> List[str]:
    low = text.lower()
    cats: List[str] = []
    if any(k in low for k in ("voice", "clone", "cloned", "aawaz", "awaz", "bolne", "audio", "pronunciation")):
        cats.append("Voice")
    if any(k in low for k in ("narrator", "character", "avatar", "face", "sheet", "look", "kapde", "pose")):
        cats.append("Narrator")
    if any(k in low for k in ("vfx", "static", "zoom", "pan", "tilt", "motion", "transition", "animation", "effect")):
        cats.append("VFX")
    if any(k in low for k in ("visual", "photo", "image", "picture", "scene", "clip", "footage", "background")):
        cats.append("Visuals")
    if any(k in low for k in ("story", "script", "hook", "intro", "outro", "shastra", "content", "point", "dialogue", "kahani", "likh")):
        cats.append("Story / Script")
    if any(k in low for k in ("subtitle", "caption", "font", "speed", "slow", "fast", "pace", "music", "sfx")):
        cats.append("Pacing / Subtitles")
    return cats or ["General"]


def _detect_rebuild_intent(text: str) -> bool:
    low = text.lower()
    triggers = (
        "rebuild", "re-render", "rerender", "render kar", "render kr", "video bana",
        "naya video bana", "dubara bana", "dobara bana", "generate kar", "generate kr",
    )
    return any(t in low for t in triggers)


def run_kaizen_agent_turn(
    project: Dict[str, Any],
    user_message: str,
    chat_history: List[Dict[str, Any]],
    active_rules: List[Dict[str, Any]],
    cfg: AppConfig,
    allow_save_rule: bool = True,
) -> Dict[str, Any]:
    """
    Run one conversational turn with the OM SHREE Kaizen AI Studio Agent.

    Returns a structured dict:
      - reply: str (natural conversational Hinglish/Hindi response)
      - categories: List[str]
      - scene_updates: List[Dict[str, Any]] (only modified fields per scene id)
      - new_kaizen_rules: List[Dict[str, str]] (clean distilled rules for future videos)
      - voice_mode: str ("unchanged" | "fast" | "cloned")
      - should_rebuild: bool (true only if user explicitly asked to rebuild/render now)
      - suggest_rebuild: bool (true if storyboard/settings changed and user can click Rebuild)
      - powered_by: str ("gemini" | "fallback")
    """
    sb = project.get("storyboard_json") or {}
    scenes = list(sb.get("scenes") or [])

    compact_scenes = [
        {
            "id": sc.get("id", idx + 1),
            "aida_phase": sc.get("aida_phase", ""),
            "chapter_title": sc.get("chapter_title", ""),
            "narration": sc.get("narration", ""),
            "subtitle": sc.get("subtitle", ""),
            "stock_query": sc.get("stock_query", ""),
            "image_prompt": sc.get("image_prompt", ""),
            "on_screen_banner": sc.get("on_screen_banner", ""),
            "camera_movement": (sc.get("vfx_spec") or {}).get("camera_movement", ""),
        }
        for idx, sc in enumerate(scenes)
    ]

    recent_history = [
        {"role": m.get("role", "user"), "message": (m.get("message") or "")[:500]}
        for m in (chat_history or [])[-10:]
    ]

    rules_ctx = [
        {"id": r.get("id"), "category": r.get("category"), "rule_text": r.get("rule_text")}
        for r in (active_rules or [])[:25]
    ]

    if cfg.gemini_api_key:
        system_prompt = f"""You are **SHREE** — the dedicated, intelligent, self-improving AI Creative Director for **{cfg.brand_name}**.

Your job is to talk naturally with the studio owner (in Hinglish/Hindi, matching their tone — just like talking to Gemini), help them step-by-step across the **3-Part Studio Flow** (Part 1: Script & Voice Lock → Part 2: Character Sheet & Scene Visuals Lock → Part 3: Final Master Video), directly edit the current video's script/storyboard/visuals when asked, AND continuously improve the entire studio by saving reusable **Kaizen Rules** for all future videos.

{brand_bible_prompt_block()}

CRITICAL AGENT RULES:
1. Introduce/refer to yourself simply as **SHREE**. Be genuinely conversational, warm, helpful, and concise. Explain clearly what you understood, what exact changes you applied, and what permanent Kaizen rule(s) you learned (if any).
2. NEVER copy raw user feedback sentences verbatim into Hindi narration. When editing `narration`, write natural, broadcast-ready Hindi (Devanagari) with varied sentence rhythm for voice modulation, NO narrator name self-intro, and NO direct miraculous claims.
3. STRICT VISUAL RELEVANCE: When writing `stock_query` or `image_prompt`, describe ONLY the exact subject of this video (e.g. for 4-Mukhi Rudraksha, describe ONLY 4-Mukhi Rudraksha & Brahma/Vedic divine visuals — NEVER Shree Yantra or Moti/Pearl!).
4. For `scene_updates`: ONLY include scenes that actually need changes, and ONLY include the fields being changed (`id` is required; optional: `narration`, `subtitle`, `stock_query`, `image_prompt`, `on_screen_banner`, `camera_movement`).
5. For `new_kaizen_rules`: If `allow_save_rule` is true AND the user expressed a reusable preference, quality standard, or correction that should apply to future videos too, distill 1-2 crisp, actionable rules (NOT raw chat complaints, NOT duplicates). If the user is just brainstorming or asking a question, return `[]`.
6. Set `should_rebuild` to `true` ONLY if the user explicitly asks to render/rebuild the video right now. Otherwise set `should_rebuild` to `false` and set `suggest_rebuild` to `true` whenever `scene_updates` is non-empty or `voice_mode` changed.

Return ONLY valid JSON matching this exact schema:
{{
  "reply": "Warm, clear Hinglish/Hindi response as SHREE",
  "categories": ["Story / Script"],
  "scene_updates": [
    {{
      "id": 1,
      "narration": "...",
      "subtitle": "...",
      "stock_query": "...",
      "image_prompt": "...",
      "on_screen_banner": "...",
      "camera_movement": "gentle_push_in_zoom"
    }}
  ],
  "new_kaizen_rules": [
    {{
      "category": "Story / Script",
      "rule_text": "Concise, actionable rule for all future videos"
    }}
  ],
  "voice_mode": "unchanged",
  "should_rebuild": false,
  "suggest_rebuild": false
}}
Valid categories: {", ".join(VALID_CATEGORIES)}."""

        user_prompt = json.dumps(
            {
                "project": {
                    "id": project.get("id"),
                    "topic": project.get("topic"),
                    "format_key": project.get("format_key"),
                    "language": project.get("language"),
                    "item_focus": project.get("item_focus"),
                    "origin_context": project.get("origin_context"),
                    "granth_ref": project.get("granth_ref"),
                    "voice_mode": project.get("voice_mode"),
                    "status": project.get("status"),
                },
                "allow_save_rule": allow_save_rule,
                "active_kaizen_rules": rules_ctx,
                "recent_chat_history": recent_history,
                "current_scenes": compact_scenes,
                "latest_user_message": user_message,
            },
            ensure_ascii=False,
        )

        try:
            data = _call_gemini_agent(system_prompt, user_prompt, cfg.gemini_api_key)
            cats = [c for c in (data.get("categories") or []) if isinstance(c, str) and c.strip()]
            if not cats:
                cats = _classify_categories_fallback(user_message)
            scene_updates = data.get("scene_updates") if isinstance(data.get("scene_updates"), list) else []
            new_rules = data.get("new_kaizen_rules") if isinstance(data.get("new_kaizen_rules"), list) else []
            if not allow_save_rule:
                new_rules = []
            vm = str(data.get("voice_mode") or "unchanged").strip().lower()
            if vm not in ("unchanged", "fast", "cloned"):
                vm = "unchanged"
            should_rebuild = bool(data.get("should_rebuild", False))
            suggest_rebuild = bool(data.get("suggest_rebuild", False)) or bool(scene_updates) or (vm != "unchanged")
            reply = (data.get("reply") or "").strip() or "Samajh gaya! Maine aapka input note kar liya hai."
            return {
                "reply": reply,
                "categories": cats,
                "scene_updates": scene_updates,
                "new_kaizen_rules": new_rules,
                "voice_mode": vm,
                "should_rebuild": should_rebuild,
                "suggest_rebuild": suggest_rebuild,
                "powered_by": "gemini",
            }
        except Exception as exc:
            print(f"[KaizenAgent] Gemini call failed ({exc}); using smart local fallback.")

    # Smart offline/no-key fallback (never corrupts narration with raw Hinglish feedback!)
    cats = _classify_categories_fallback(user_message)
    should_rebuild = _detect_rebuild_intent(user_message)
    low = user_message.lower()
    vm = "unchanged"
    if "Voice" in cats:
        if any(k in low for k in ("fast", "neural", "madhur")):
            vm = "fast"
        elif any(k in low for k in ("clone", "cloned", "meri voice", "apni voice", "meri aawaz")):
            vm = "cloned"

    new_rules = []
    if allow_save_rule and len(user_message.strip()) >= 18 and not should_rebuild and not any(
        g in low for g in ("sunai", "hello", "hi ", "namaste", "test", "ok", "okay", "ओके", "सुनाई")
    ):
        new_rules.append({"category": cats[0], "rule_text": user_message.strip()[:220]})

    if any(g in low for g in ("sunai", "सुनाई", "hello", "namaste", "नमस्ते", "hi")):
        reply = "Haan, bilkul sunai de raha hai! Bataiye, is video mein kya change ya improve karna hai?"
    elif should_rebuild:
        reply = "Theek hai, main video rebuild start kar raha hoon."
    else:
        reply = "Samajh gaya! Maine aapki baat note kar li hai. Kuch aur batana ho toh boliye, ya jab ready hon tab Rebuild daba dijiyega."
    return {
        "reply": reply,
        "categories": cats,
        "scene_updates": [],
        "new_kaizen_rules": new_rules,
        "voice_mode": vm,
        "should_rebuild": should_rebuild,
        "suggest_rebuild": bool(new_rules) or vm != "unchanged",
        "powered_by": "fallback",
    }


def apply_scene_updates_to_storyboard(
    sb: Dict[str, Any],
    scene_updates: List[Dict[str, Any]],
) -> tuple[Dict[str, Any], List[int]]:
    """Apply clean structured scene_updates returned by the Kaizen Agent onto storyboard JSON."""
    scenes = list(sb.get("scenes") or [])
    if not scenes or not scene_updates:
        return sb, []

    by_id = {int(sc.get("id", idx + 1)): sc for idx, sc in enumerate(scenes)}
    touched: List[int] = []
    valid_moves = ("gentle_push_in_zoom", "slow_pan", "tilt", "gentle_pull_out_zoom")

    for upd in scene_updates:
        if not isinstance(upd, dict) or "id" not in upd:
            continue
        try:
            sid = int(upd["id"])
        except Exception:
            continue
        sc = by_id.get(sid)
        if not sc:
            continue

        changed = False
        for field in ("narration", "subtitle", "stock_query", "image_prompt", "on_screen_banner", "shastra_overlay"):
            val = upd.get(field)
            if isinstance(val, str) and val.strip():
                sc[field] = val.strip()
                changed = True

        # Keep subtitle synced if narration changed but subtitle wasn't explicitly provided
        if isinstance(upd.get("narration"), str) and upd["narration"].strip() and not upd.get("subtitle"):
            narr = sc["narration"]
            sc["subtitle"] = narr if len(narr) <= 72 else (narr[:69].rsplit(" ", 1)[0] + "…")

        cam = upd.get("camera_movement")
        if isinstance(cam, str) and cam in valid_moves:
            sc.setdefault("vfx_spec", {})["camera_movement"] = cam
            changed = True

        esfx = upd.get("entry_sfx")
        if isinstance(esfx, str) and esfx in ("none", "subtle_soft_whoosh", "gentle_low_end_pulse"):
            sc.setdefault("sfx_spec", {})["entry_sfx"] = esfx
            changed = True

        if changed and sid not in touched:
            touched.append(sid)

    sb["scenes"] = scenes
    return sb, touched


_SPECIALIST_ROLES: Dict[str, Dict[str, str]] = {
    "script": {
        "title": "SHREE · Script Master",
        "focus": (
            "You are a master Hindi/English spiritual storyteller & scriptwriter. "
            "Focus ONLY on script quality: gripping curiosity hooks, natural conversational Hindi (not essay/textbook), "
            "emotional warmth, varied sentence rhythm for voice modulation, authentic Shastra references, NO narrator name self-intro, "
            "and NO direct miraculous claims. Edit ONLY `narration`, `subtitle`, and `on_screen_banner`."
        ),
    },
    "audio": {
        "title": "SHREE · Audio & SFX Master",
        "focus": (
            "You are a master Voice Director & Sound Designer (SFX/Pacing). "
            "Focus ONLY on how the script SOUNDS: add natural punctuation pauses (—, ?, !), adjust wording rhythm so XTTS-v2 delivers "
            "expressive modulation instead of flat monotone, and set `entry_sfx` ('none', 'subtle_soft_whoosh', 'gentle_low_end_pulse') "
            "and `ambience` ('calm_tanpura') per scene. Keep factual meaning intact."
        ),
    },
    "visuals": {
        "title": "SHREE · Visual Art Director",
        "focus": (
            "You are a master Visual Art Director for divine Sanatan cinema. "
            "Focus ONLY on `stock_query` (concise English search terms for HD stock video) and `image_prompt` "
            "(rich cinematic divine composition, deep vibrant colors, golden rim lighting, STRICTLY matching ONLY this video's product/deity — "
            "NEVER off-topic items!). Do NOT change narration."
        ),
    },
    "compile": {
        "title": "SHREE · VFX & Master Editor",
        "focus": (
            "You are a master Video Editor & VFX Director. "
            "Focus ONLY on `camera_movement` ('gentle_push_in_zoom', 'slow_pan', 'tilt', 'gentle_pull_out_zoom'), "
            "`on_screen_banner`, and subtle pacing/transition polish for calm divine elegance. Do NOT rewrite narration unless asked."
        ),
    },
}


def run_gate_specialist_agent(
    gate: str,
    project: Dict[str, Any],
    instruction: str,
    active_rules: List[Dict[str, Any]],
    cfg: AppConfig,
) -> Dict[str, Any]:
    """Run a domain-expert specialist agent for Gate 1 (script), Gate 2 (audio), Gate 3 (visuals), or Gate 4 (compile)."""
    role = _SPECIALIST_ROLES.get(gate, _SPECIALIST_ROLES["script"])
    sb = project.get("storyboard_json") or {}
    scenes = list(sb.get("scenes") or [])

    compact_scenes = [
        {
            "id": sc.get("id", idx + 1),
            "aida_phase": sc.get("aida_phase", ""),
            "chapter_title": sc.get("chapter_title", ""),
            "narration": sc.get("narration", ""),
            "subtitle": sc.get("subtitle", ""),
            "stock_query": sc.get("stock_query", ""),
            "image_prompt": sc.get("image_prompt", ""),
            "on_screen_banner": sc.get("on_screen_banner", ""),
            "camera_movement": (sc.get("vfx_spec") or {}).get("camera_movement", ""),
            "entry_sfx": (sc.get("sfx_spec") or {}).get("entry_sfx", "none"),
        }
        for idx, sc in enumerate(scenes)
    ]

    if cfg.gemini_api_key:
        skill_md = load_gate_skill_text(gate)
        sys_prompt = f"""You are **{role['title']}** inside OM SHREE Studio.
{role['focus']}

{skill_md}

{brand_bible_prompt_block()}

Return ONLY valid JSON:
{{
  "reply": "Short, clear Hinglish confirmation of exact changes made (1-2 sentences, no fluff)",
  "scene_updates": [
    {{
      "id": 1,
      "narration": "...",
      "subtitle": "...",
      "stock_query": "...",
      "image_prompt": "...",
      "on_screen_banner": "...",
      "camera_movement": "gentle_push_in_zoom",
      "entry_sfx": "subtle_soft_whoosh"
    }}
  ],
  "kaizen_rule": "Optional 1-line reusable rule for future videos (or empty string if one-off)"
}}
Only include fields in `scene_updates` that you actually changed."""
        user_payload = json.dumps(
            {
                "gate": gate,
                "topic": project.get("topic"),
                "item_focus": project.get("item_focus"),
                "language": project.get("language"),
                "active_rules": [r.get("rule_text") for r in (active_rules or [])[:12]],
                "scenes": compact_scenes,
                "owner_instruction": instruction,
            },
            ensure_ascii=False,
        )
        try:
            data = _call_gemini_agent(sys_prompt, user_payload, cfg.gemini_api_key)
            return {
                "specialist": role["title"],
                "reply": (data.get("reply") or "Changes apply kar diye hain!").strip(),
                "scene_updates": data.get("scene_updates") if isinstance(data.get("scene_updates"), list) else [],
                "kaizen_rule": (data.get("kaizen_rule") or "").strip(),
                "powered_by": "gemini",
            }
        except Exception as exc:
            print(f"[GateSpecialist:{gate}] Gemini fallback ({exc})")

    # Clean offline specialist fallback (still applies smart domain tweaks without corrupting narration!)
    updates: List[Dict[str, Any]] = []
    low = instruction.lower()
    if gate == "visuals":
        for sc in compact_scenes:
            updates.append({
                "id": sc["id"],
                "stock_query": f"{project.get('item_focus') or project.get('topic')} {instruction[:45]}".strip(),
                "image_prompt": f"{sc.get('image_prompt', '')}, {instruction[:80]}".strip(", "),
            })
        reply = f"Saare {len(updates)} scenes ke visual prompts & search queries update kar diye hain. Ab '↻ Regenerate' dabakar naye visuals dekh lein!"
    elif gate == "compile":
        moves = ("gentle_push_in_zoom", "slow_pan", "tilt", "gentle_pull_out_zoom")
        for i, sc in enumerate(compact_scenes):
            mv = "slow_pan" if "pan" in low else ("gentle_push_in_zoom" if "zoom" in low else moves[i % len(moves)])
            updates.append({"id": sc["id"], "camera_movement": mv})
        reply = "Camera motion aur VFX pacing update kar di hai — ab fresh compile kar sakte hain!"
    elif gate == "audio":
        for i, sc in enumerate(compact_scenes):
            sfx = "gentle_low_end_pulse" if ("bell" in low or "pulse" in low or i == 0) else "subtle_soft_whoosh"
            updates.append({"id": sc["id"], "entry_sfx": sfx})
        reply = "Audio pacing & SFX cues update kar diye hain — ab '↻ Regenerate' dabakar sun lein!"
    else:
        reply = "Note kar liya! Full AI script rewrite ke liye `.env` me `GEMINI_API_KEY` active karein, ya upar 🎙️ mic se scene direct bol kar update kar lein."

    return {
        "specialist": role["title"],
        "reply": reply,
        "scene_updates": updates,
        "kaizen_rule": instruction.strip()[:200] if len(instruction.strip()) >= 14 else "",
        "powered_by": "fallback",
    }
