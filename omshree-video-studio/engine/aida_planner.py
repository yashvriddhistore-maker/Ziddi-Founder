"""Stages 2, 3, 4: Slim AIDA Outline -> Calm Sanatan Script -> Story/Visual/VFX/SFX Storyboard."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

from config import AppConfig, VIDEO_FORMATS


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "omshree-guide"


def _strip_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _call_gemini_json(system: str, user: str, api_key: str) -> Dict[str, Any]:
    from google import genai  # type: ignore

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(model="gemini-2.5-flash", contents=[system, user])
    return json.loads(_strip_fences(resp.text))


def _format_kaizen_block(kaizen_rules: List[Dict[str, Any]] | None) -> str:
    if not kaizen_rules:
        return ""
    lines = [f"- [{r.get('category', 'General')}] {r.get('rule_text', '').strip()}" for r in kaizen_rules if r.get("rule_text")]
    if not lines:
        return ""
    return "\n\nMANDATORY KAIZEN RULES LEARNED FROM STUDIO OWNER (follow strictly):\n" + "\n".join(lines[:20])


# ---------------------------------------------------------------------------
# Stage 2: Slim Summary & Chapter Outline (max 4 talking points + overflow)
# ---------------------------------------------------------------------------

def generate_outline(
    project: Dict[str, Any],
    cfg: AppConfig,
    kaizen_rules: List[Dict[str, Any]] | None = None,
) -> Tuple[Dict[str, Any], List[str]]:
    fmt = VIDEO_FORMATS.get(project.get("format_key", "detailed"), VIDEO_FORMATS["detailed"])
    max_pts = fmt["max_talking_points"]
    topic = project["topic"]
    item = project.get("item_focus") or "Natural Certified Rudraksha / Gemstone"
    origin = project.get("origin_context") or "Nepal vs Indonesia / natural mining origin"
    granth = project.get("granth_ref") or "सनातन ऋषि परंपरा व शास्त्रीय संदर्भ"
    is_hi = (project.get("language") or "hi").startswith("hi")

    if cfg.gemini_api_key:
        sys_prompt = f"""You are a calm, respectful Sanatan heritage content strategist for {cfg.brand_name}.
Return ONLY JSON:
{{
  "title": "Calm, high-trust YouTube title (max 92 chars)",
  "thumbnail_hook": "2-4 punchy words",
  "thumbnail_badge": "2-3 word badge",
  "opening_summary": "2-sentence summary of what this focused video covers",
  "aida_plan": {{
    "attention": "Sanatan & Rishi-tradition edification + engaging calm hook",
    "interest": "Summary + focused origin/regional/historical story ({origin})",
    "desire": "Core authentic meaning & practical value in calm tone",
    "action": "Authenticity rules + clear CTA to click landing page link (chatbot or direct order)"
  }},
  "chapters": [
    {{"chapter": 1, "aida": "Attention", "title": "...", "key_point": "..."}},
    ... (STRICTLY at most {max_pts} chapters/talking points — avoid information overload!)
  ],
  "next_video_series_ideas": ["Overflow subtopic 1 for next video", "Overflow subtopic 2", "Overflow subtopic 3"]
}}"""
        user_prompt = (
            f"Topic: {topic}\nItem: {item}\nOrigin/Regional focus: {origin}\n"
            f"Granth Ref: {granth}\nFormat: {fmt['label']}\nLanguage: {'Hindi Devanagari' if is_hi else 'English'}"
            f"{_format_kaizen_block(kaizen_rules)}"
        )
        try:
            data = _call_gemini_json(sys_prompt, user_prompt, cfg.gemini_api_key)
            data["chapters"] = (data.get("chapters") or [])[:max_pts]
            overflow = data.pop("next_video_series_ideas", []) or []
            return data, overflow
        except Exception as exc:
            print(f"[Outline] Gemini failed ({exc}); using structured OM SHREE template.")

    if is_hi:
        all_chapters = [
            {
                "chapter": 1,
                "aida": "Attention",
                "title": "अध्याय 1: सनातन ऋषि-परंपरा और मुख्य सारांश",
                "key_point": f"ऋषियों की प्रामाणिक दृष्टि से {item} का संक्षिप्त परिचय और इस वीडियो का स्पष्ट सारांश।",
            },
            {
                "chapter": 2,
                "aida": "Interest",
                "title": "अध्याय 2: उत्पत्ति, भौगोलिक अंतर और ऐतिहासिक संदर्भ",
                "key_point": f"{origin} का प्रामाणिक अंतर और देव-तत्व से जुड़ा ऐतिहासिक महत्व।",
            },
            {
                "chapter": 3,
                "aida": "Desire",
                "title": "अध्याय 3: व्यावहारिक महत्व और शांत जीवन-उपयोग",
                "key_point": f"बिना अतिशयोक्ति के, ध्यान, संतुलन और सात्विक दिनचर्या में {item} की भूमिका।",
            },
            {
                "chapter": 4,
                "aida": "Action",
                "title": "अध्याय 4: असली पहचान, नियम और अगला कदम",
                "key_point": "लैब रिपोर्ट, शुद्धता के नियम और OM SHREE लैंडिंग पेज पर चैटबॉट या डायरेक्ट ऑर्डर।",
            },
        ]
        if project.get("format_key") == "short":
            chapters = [all_chapters[0], all_chapters[3]]
        else:
            chapters = all_chapters[:max_pts]

        outline = {
            "title": f"{topic[:72]} | {cfg.brand_name} #SanatanWisdom",
            "thumbnail_hook": topic[:24],
            "thumbnail_badge": "OM SHREE Guide",
            "opening_summary": f"इस शांत और केंद्रित वीडियो में {cfg.narrator.hindi_name} के साथ जानिए {topic} — उत्पत्ति, प्रामाणिक महत्व, असली पहचान के नियम और सुरक्षित चुनाव।",
            "aida_plan": {
                "attention": f"सनातन ऋषि-परंपरा के शांत स्मरण के साथ {topic} का मुख्य प्रश्न।",
                "interest": f"स्पष्ट सारांश और {origin} पर आधारित प्रामाणिक उत्पत्ति-कथा।",
                "desire": f"बिना किसी भ्रामक दावे के {item} का वास्तविक आध्यात्मिक व व्यावहारिक मूल्य।",
                "action": "असली पहचान के 3 नियम और डिस्क्रिप्शन के लिंक से OM SHREE पेज पर चैट या डायरेक्ट ऑर्डर।",
            },
            "chapters": chapters,
        }
        overflow = [
            f"अगला वीडियो आईडिया 1: {item} की वैज्ञानिक व लैब-टेस्टिंग प्रक्रिया (माइक्रोस्कोप तुलना)",
            f"अगला वीडियो आईडिया 2: {origin} — क्षेत्रीय गुणवत्ता और कीमत का विस्तृत अंतर",
            f"अगला वीडियो आईडिया 3: {item} की शुद्धि, प्राण-प्रतिष्ठा और रख-रखाव की सरल विधि",
        ]
        return outline, overflow

    all_chapters = [
        {"chapter": 1, "aida": "Attention", "title": "Chapter 1: Sanatan Rishi Context & Overview", "key_point": f"Calm Sanatan framing of {item} and clear 4-step overview."},
        {"chapter": 2, "aida": "Interest", "title": "Chapter 2: Origin, Region & Historical Context", "key_point": f"Authentic regional heritage ({origin}) and deity symbolism."},
        {"chapter": 3, "aida": "Desire", "title": "Chapter 3: Meaning & Practical Daily Value", "key_point": f"Measured, grounded role of {item} in focus and spiritual discipline."},
        {"chapter": 4, "aida": "Action", "title": "Chapter 4: Authenticity Rules & Next Step", "key_point": "Lab certification checks and OM SHREE landing page (Chatbot or Direct Order)."},
    ]
    chapters = [all_chapters[0], all_chapters[3]] if project.get("format_key") == "short" else all_chapters[:max_pts]
    outline = {
        "title": f"{topic[:74]} | {cfg.brand_name}",
        "thumbnail_hook": topic[:24],
        "thumbnail_badge": "OM SHREE Guide",
        "opening_summary": f"A calm, focused guide by {cfg.narrator.name} covering {topic}: origin, authentic meaning, verification rules, and next steps.",
        "aida_plan": {
            "attention": "Sanatan & Rishi-tradition edification with a calm opening question.",
            "interest": f"Clear summary plus focused origin story ({origin}).",
            "desire": f"Grounded spiritual and practical value of {item}.",
            "action": "Authenticity rules and CTA to the OM SHREE landing page (Chatbot or Direct Order).",
        },
        "chapters": chapters,
    }
    overflow = [
        f"Next Episode 1: Deep-dive lab testing & natural vs imitation checks for {item}",
        f"Next Episode 2: Regional origin comparison ({origin})",
        f"Next Episode 3: Cleansing, care, and wearing etiquette for {item}",
    ]
    return outline, overflow


# ---------------------------------------------------------------------------
# Stage 3: Calm Slow-Tempo AIDA Script
# ---------------------------------------------------------------------------

def generate_script(
    project: Dict[str, Any],
    outline: Dict[str, Any],
    cfg: AppConfig,
    kaizen_rules: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    is_short = project.get("format_key") == "short"
    is_hi = (project.get("language") or "hi").startswith("hi")
    item = project.get("item_focus") or "प्राकृतिक रुद्राक्ष व रत्न"
    origin = project.get("origin_context") or "नेपाल व इंडोनेशिया की प्रामाणिक उत्पत्ति"
    granth = project.get("granth_ref") or "सनातन ऋषि परंपरा"
    landing_url = (project.get("cta_url") or "").strip() or cfg.public_base_url or "https://your-landing-page.com"

    # Use Gemini 2.5 Flash when API key is configured so Kaizen rules directly shape every new script
    if cfg.gemini_api_key:
        target_scenes = 4 if is_short else 7
        sys_prompt = f"""You are the lead Hindi/English scriptwriter for {cfg.brand_name} (Narrator: {cfg.narrator.hindi_name} / {cfg.narrator.name}).
Write a natural, warm, respectful, engaging AIDA video script — NOT robotic textbook prose.
Return ONLY valid JSON:
{{
  "sections": [
    {{
      "aida": "Attention | Interest | Desire | Action",
      "chapter": 1,
      "title": "Short clean chapter/beat title",
      "narration": "Natural spoken {'Hindi Devanagari' if is_hi else 'English'} narration (calm, conversational, clear pauses, 2-3 sentences)"
    }}
  ]
}}
Create exactly {target_scenes} sections following Attention -> Interest -> Desire -> Action. End with a calm CTA to the {cfg.brand_name} landing page."""
        user_prompt = (
            f"Topic: {project['topic']}\nItem: {item}\nOrigin: {origin}\nGranth Ref: {granth}\n"
            f"Format: {'Short 45-60s' if is_short else 'Detailed 135-180s'}\n"
            f"Language: {'Hindi Devanagari' if is_hi else 'English'}\n"
            f"Outline: {json.dumps(outline, ensure_ascii=False)}"
            f"{_format_kaizen_block(kaizen_rules)}"
        )
        try:
            data = _call_gemini_json(sys_prompt, user_prompt, cfg.gemini_api_key)
            gem_sections = data.get("sections") or []
            if isinstance(gem_sections, list) and len(gem_sections) >= 3:
                return {
                    "brand": cfg.brand_name,
                    "narrator": cfg.narrator.to_dict(),
                    "landing_url": landing_url,
                    "tempo_note": "Slow, calm, respectful pacing with natural pauses between thoughts.",
                    "sections": gem_sections,
                }
        except Exception as exc:
            print(f"[Script] Gemini failed ({exc}); using structured OM SHREE script template.")

    if is_hi:
        if is_short:
            sections = [
                {
                    "aida": "Attention",
                    "chapter": 1,
                    "title": "सनातन संदर्भ और मुख्य प्रश्न",
                    "narration": f"नमस्कार, मैं {cfg.narrator.hindi_name}। हमारी सनातन ऋषि-परंपरा में हर रत्न और रुद्राक्ष का आधार श्रद्धा और प्रमाण है। क्या आप {project['topic']} का सही और शांत सत्य जानना चाहते हैं?",
                },
                {
                    "aida": "Interest",
                    "chapter": 1,
                    "title": "उत्पत्ति और अंतर",
                    "narration": f"संक्षेप में समझें: {origin} के कारण {item} की बनावट और ऊर्जा-गुणों में स्पष्ट अंतर आता है, जिसका उल्लेख {granth} में मिलता है।",
                },
                {
                    "aida": "Desire",
                    "chapter": 2,
                    "title": "प्रामाणिक महत्व",
                    "narration": f"असली और प्रमाणित {item} बिना किसी दिखावे के मन की एकाग्रता, अनुशासन और सकारात्मक संकल्प में शांत सहयोग देता है।",
                },
                {
                    "aida": "Action",
                    "chapter": 2,
                    "title": "नियम और अगला कदम",
                    "narration": f"खरीदते समय हमेशा स्वतंत्र लैब रिपोर्ट जाँचें। सही मार्गदर्शन के लिए नीचे दिए OM SHREE लिंक पर क्लिक करें — वहाँ आप हमारे गाइड चैटबॉट से बात कर सकते हैं या सीधे ऑर्डर कर सकते हैं।",
                },
            ]
        else:
            sections = [
                {
                    "aida": "Attention",
                    "chapter": 1,
                    "title": "अध्याय 1: सनातन ऋषि-परंपरा और सारांश",
                    "narration": f"नमस्कार, मैं हूँ {cfg.narrator.hindi_name}, {cfg.brand_name} से। हमारी सनातन ऋषि-परंपरा ने प्रकृति के हर रत्न और रुद्राक्ष को केवल आभूषण नहीं, बल्कि साधना और संतुलन का माध्यम माना है। आज हम शांत और स्पष्ट रूप से समझेंगे: {project['topic']}।",
                },
                {
                    "aida": "Attention",
                    "chapter": 1,
                    "title": "वीडियो का संक्षिप्त सारांश",
                    "narration": f"इस वीडियो में अनावश्यक जानकारी नहीं होगी। हम केवल चार मुख्य बिंदु समझेंगे: पहला उत्पत्ति और क्षेत्रीय अंतर, दूसरा ऐतिहासिक व देव-तत्व संदर्भ, तीसरा शांत व्यावहारिक महत्व, और चौथा असली पहचान के नियम व अगला कदम।",
                },
                {
                    "aida": "Interest",
                    "chapter": 2,
                    "title": "अध्याय 2: उत्पत्ति और क्षेत्रीय अंतर",
                    "narration": f"अब अध्याय दो: उत्पत्ति और भौगोलिक अंतर। {origin} के वातावरण, मिट्टी और प्राकृतिक परिपक्वता के कारण {item} के आकार, घनत्व और स्पष्ट रेखाओं में स्वाभाविक अंतर दिखता है। यही भौगोलिक प्रमाण इसकी असली पहचान की पहली सीढ़ी है।",
                },
                {
                    "aida": "Interest",
                    "chapter": 2,
                    "title": "ऐतिहासिक व शास्त्रीय संदर्भ",
                    "narration": f"{granth} के अनुसार, जब कोई साधक शुद्ध भाव और सही जानकारी के साथ इसे अपनाता है, तो यह उसकी नियमित ध्यान-प्रक्रिया और मानसिक स्थिरता का सम्मानजनक प्रतीक बन जाता है।",
                },
                {
                    "aida": "Desire",
                    "chapter": 3,
                    "title": "अध्याय 3: प्रामाणिक मूल्य और शांत उपयोग",
                    "narration": f"अध्याय तीन: इसका वास्तविक मूल्य क्या है? याद रखें, कोई भी रत्न या रुद्राक्ष रातोरात चमत्कार का दावा नहीं करता। बल्कि यह आपकी सात्विक दिनचर्या, धैर्य और संकल्प को शांत दिशा देने में सहायक माना जाता है।",
                },
                {
                    "aida": "Desire",
                    "chapter": 3,
                    "title": "किसे और कैसे विचार करना चाहिए",
                    "narration": f"जो लोग मानसिक शांति, एकाग्रता और प्रामाणिक वैदिक परंपरा से जुड़ना चाहते हैं, वे अनुभवी मार्गदर्शन के साथ प्राकृतिक {item} चुनने पर विचार करते हैं। विस्तार से जुड़े अन्य उप-विषय हम इस श्रृंखला के अगले वीडियो में लेंगे।",
                },
                {
                    "aida": "Action",
                    "chapter": 4,
                    "title": "अध्याय 4: असली पहचान और नियम",
                    "narration": f"अध्याय चार सबसे आवश्यक है: असली पहचान और नियम। हमेशा स्वतंत्र लैब सर्टिफिकेट, प्राकृतिक बनावट और पक्का बिल जाँचें। दरार या कृत्रिम रंग वाले नमूनों से बचें और स्वच्छता के साथ धारण करें।",
                },
                {
                    "aida": "Action",
                    "chapter": 4,
                    "title": "अगला कदम — OM SHREE लैंडिंग पेज",
                    "narration": f"सही और प्रमाणित चुनाव के लिए डिस्क्रिप्शन में दिए {cfg.brand_name} लिंक पर क्लिक करें। हमारे पेज पर आप दो काम कर सकते हैं: हमारे गाइड चैटबॉट से अपने प्रश्न पूछ सकते हैं, या सीधे प्रमाणित {item} का ऑर्डर दे सकते हैं। नमस्कार।",
                },
            ]
    else:
        sections = [
            {"aida": "Attention", "chapter": 1, "title": "Chapter 1: Sanatan Context & Summary", "narration": f"Namaste, I am {cfg.narrator.name} from {cfg.brand_name}. In the Sanatan Rishi tradition, natural sacred items are honored through authenticity and stillness. In this focused guide on {project['topic']}, we will cover four clear chapters without rushing."},
            {"aida": "Interest", "chapter": 2, "title": "Chapter 2: Origin & Heritage", "narration": f"Understanding origin matters deeply. Through {origin}, natural {item} develops distinct density, clarity, and structure recognized across {granth}."},
            {"aida": "Desire", "chapter": 3, "title": "Chapter 3: Grounded Practical Value", "narration": f"Rather than loud claims, authentic {item} is respected as a calm companion for daily discipline, focus, and mindful living."},
            {"aida": "Action", "chapter": 4, "title": "Chapter 4: Authenticity Rules & Next Step", "narration": f"Always verify an independent lab report and natural finish. Click the {cfg.brand_name} link below to visit our landing page, where you can chat with our AI guide or place a direct certified order."},
        ]

    return {
        "brand": cfg.brand_name,
        "narrator": cfg.narrator.to_dict(),
        "landing_url": landing_url,
        "tempo_note": "Slow, calm, respectful pacing with natural pauses between thoughts.",
        "sections": sections,
    }


# ---------------------------------------------------------------------------
# Stage 4: Storyboard with Story, Visual, VFX & SFX Specs
# ---------------------------------------------------------------------------

def generate_storyboard(
    project: Dict[str, Any],
    outline: Dict[str, Any],
    script: Dict[str, Any],
    cfg: AppConfig,
) -> Dict[str, Any]:
    sections = script.get("sections") or []
    is_short = project.get("format_key") == "short"
    item = project.get("item_focus") or "Natural Rudraksha"
    origin = project.get("origin_context") or "Himalayan Nepal mountains"
    granth = project.get("granth_ref") or "Sanatan Rishi Tradition"

    camera_cycle = ["gentle_push_in_zoom", "slow_pan", "tilt", "slow_pan"]
    visual_cycle = ["ai_avatar_vfx", "stock_footage", "stock_footage", "shastra_overlay"]
    stock_queries = [
        "Himalayan mountains misty sunrise calm",
        "natural gemstone crystal dark luxury macro",
        "temple oil lamp brass diya warm glow",
        "ancient sacred manuscript warm candle light",
    ]

    scenes: List[Dict[str, Any]] = []
    seen_ch = set()

    for idx, sec in enumerate(sections, start=1):
        ch = sec.get("chapter", 1)
        is_new_ch = ch not in seen_ch
        seen_ch.add(ch)

        v_mode = "ai_avatar_vfx" if idx in (1, len(sections)) else visual_cycle[(idx - 1) % len(visual_cycle)]
        cam = camera_cycle[(idx - 1) % len(camera_cycle)]
        sfx_entry = "gentle_low_end_pulse" if (is_new_ch and idx > 1) else ("subtle_soft_whoosh" if idx > 1 else "none")
        narr = sec.get("narration", "").strip()
        sub = narr if len(narr) <= 72 else (narr[:69].rsplit(" ", 1)[0] + "…")

        scenes.append(
            {
                "id": idx,
                "aida_phase": sec.get("aida", "Interest"),
                "chapter": ch,
                "chapter_title": sec.get("title", f"Chapter {ch}"),
                "on_screen_banner": f"{sec.get('aida', '')} · {sec.get('title', '')[:32]}",
                "shastra_overlay": granth if v_mode == "shastra_overlay" else "",
                "target_duration_sec": 13 if is_short else 19,
                "narration": narr,
                "subtitle": sub,
                "story_beat": f"{sec.get('aida', 'Interest').lower()}_beat_{idx}",
                "visual_mode": v_mode,
                "stock_query": f"{origin} {stock_queries[(idx - 1) % len(stock_queries)]}",
                "image_prompt": (
                    f"Dark slate matte black, saffron, and antique gold luxury cinematic scene for {item}, "
                    f"warm rim light, controlled glow, subtle floating gold particles, respectful Sanatan tone, 4k, no text"
                ),
                "vfx_spec": {
                    "camera_movement": cam,
                    "depth_parallax": True,
                    "lighting": "warm_rim_light" if idx % 2 else "controlled_glow",
                    "particles": "subtle_gold_dust",
                    "transition": "smooth_cross_dissolve",
                },
                "sfx_spec": {
                    "entry_sfx": sfx_entry,
                    "ambience": "calm_ambient_bed",
                    "spatial_cue": "subtle_room_reverb",
                    "auto_ducking": True,
                },
            }
        )

    return {
        "brand": cfg.brand_name,
        "slug": project["slug"],
        "title": outline.get("title") or project["topic"],
        "thumbnail_hook": outline.get("thumbnail_hook") or project["topic"][:24],
        "thumbnail_badge": outline.get("thumbnail_badge") or cfg.brand_name,
        "description_summary": outline.get("opening_summary") or "",
        "narrator": cfg.narrator.to_dict(),
        "landing_url": (project.get("cta_url") or "").strip() or cfg.public_base_url or "https://your-landing-page.com",
        "chapters": outline.get("chapters") or [],
        "scenes": scenes,
    }


def build_metadata_text(
    storyboard: Dict[str, Any],
    cfg: AppConfig,
    chapter_timestamps: List[Tuple[float, str]] | None = None,
) -> str:
    landing = storyboard.get("landing_url") or cfg.landing_url_for(storyboard.get("slug", "guide"))
    lines = [
        "=== YOUTUBE TITLE ===",
        storyboard.get("title", ""),
        "",
        "=== DESCRIPTION (COPY-PASTE READY) ===",
        storyboard.get("description_summary", ""),
    ]
    if chapter_timestamps:
        lines.append("")
        lines.append("⏱️ Chapters:")
        for sec, title in chapter_timestamps:
            s = max(0, int(round(sec)))
            lines.append(f"{s // 60:02d}:{s % 60:02d} {title}")
    lines.extend(
        [
            "",
            f"🔗 Visit {cfg.brand_name} Guided Page (Chat with AI Guide OR Place Direct Order):",
            landing,
            "",
            "Note: Visuals/voice include AI-assisted production with human final review.",
            "",
            "#OmShree #SanatanWisdom #VedicHeritage #Rudraksha #Gemstones",
            "",
            "=== PINNED COMMENT ===",
            f"Have a question or want to order certified stock? Visit our guided page (Chatbot + Direct Order): {landing}",
        ]
    )
    return "\n".join(lines)
