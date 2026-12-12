"""OM SHREE Permanent Brand Bible: Narrator Character Sheet, Frame Rules, Locked Bookends & Strict Don'ts."""

from __future__ import annotations

from typing import Any, Dict

BRAND_BIBLE: Dict[str, Any] = {
    "agent_name": "SHREE",
    "brand_name": "OM SHREE",
    "narrator_character_sheet": {
        "name": "Rahul Vats",
        "age": 45,
        "complexion": "Natural Indian wheatish-fair (not overly pale/fair)",
        "look": "Dignified, trustworthy traditional Pandit-ji appearance",
        "attire": "Sattvik, clean traditional Pandit-ji attire (simple kurta, angavastram/shawl, subtle tilak)",
        "expression": "Warm, calm, gentle subtle smile",
        "poses": "Varied natural poses per thumbnail/scene (calm explaining, folded hands, serene gaze, 3/4 portrait)",
        "background": "Divine, serene, warm sacred temple/spiritual ambiance with soft golden glow",
        "intro_rule": "DO NOT introduce narrator by name ('Namaskar, main Rahul Vats...') at the start of videos. Start directly with the core subject/hook. Use his face primarily in thumbnails (and selective visual accents); mention name only if truly needed.",
    },
    "frame_rules": {
        "feeling": "Every visual must evoke a divine, peaceful, sacred, trustworthy feeling",
        "motion": "Very slight, slow, calming camera movement so the viewer feels serenity and understands clearly — no jarring or rapid cuts",
        "color_palette": "Deep, rich, vibrant essence colors (antique gold, deep saffron, warm sandalwood, deep slate/maroon — never flat or washed out)",
        "logo_placement": "Use the OM SHREE PNG logo subtly in the corner — clean, restrained, never loud or overpowering",
    },
    "locked_bookends": {
        "opening": "Subtle OM SHREE PNG logo reveal -> direct entry into the topic hook (no name self-intro)",
        "body": "100% unique, topic-specific script & strictly subject-matched visuals throughout",
        "closing": "Fixed, clear CTA + gentle warm sign-off music swell at the end",
    },
    "voice_policy": {
        "engine": "Free Offline Local Voice Clone (Coqui XTTS-v2 via local_voice_clone.py) using Rahul Vats' real voice sample",
        "paid_apis": "STRICTLY NO ElevenLabs or paid TTS APIs. Always use the free offline local clone system.",
        "delivery": "Natural human modulation, varied pacing, brief strategic pauses, emphasis — never flat monotone AI tempo.",
    },
    "strict_donts": [
        "NO flat, monotone, single-tempo narration — use natural voice modulation, varied pacing (faster/slower where natural), tone variation, emphasis on key words, and strategic brief silences/pauses.",
        "NO direct or guaranteed miraculous claims (NEVER say '4-mukhi pehanne se yeh ho jata hai' or '5-mukhi pehanne se yeh hoega'). Always frame respectfully via Sanatan tradition/scripture ('शास्त्रों और ऋषि परंपरा में माना जाता है...').",
        "NO repetitive or generic scripts across different topics (e.g., 4-Mukhi Rudraksha and 5-Mukhi Rudraksha MUST have completely distinct facts, deity symbolism, structure, and narration).",
        "STRICT TOPIC VISUAL ISOLATION: NEVER show off-topic items! A Rudraksha video MUST NEVER show Shree Yantra or Moti (Pearl); a Shree Yantra video MUST NEVER show Pearl/Rudraksha unless explicitly compared.",
    ],
}


def brand_bible_prompt_block() -> str:
    """Format the permanent Brand Bible as a concise prompt block for SHREE and the AIDA planner."""
    nc = BRAND_BIBLE["narrator_character_sheet"]
    fr = BRAND_BIBLE["frame_rules"]
    lb = BRAND_BIBLE["locked_bookends"]
    donts = "\n".join(f"  - {d}" for d in BRAND_BIBLE["strict_donts"])
    return f"""OM SHREE PERMANENT BRAND BIBLE (ALWAYS OBEY):
1. NARRATOR CHARACTER SHEET ({nc['name']}, Age {nc['age']}):
   - Look: {nc['look']}, complexion: {nc['complexion']}, attire: {nc['attire']}.
   - Expression: {nc['expression']}. Background: {nc['background']}.
   - CRITICAL INTRO RULE: {nc['intro_rule']}
2. FRAME & VISUAL RULES:
   - Feeling: {fr['feeling']}.
   - Motion: {fr['motion']}.
   - Colors: {fr['color_palette']}.
   - Logo: {fr['logo_placement']}.
3. LOCKED STRUCTURE:
   - Opening: {lb['opening']}.
   - Closing: {lb['closing']}.
4. STRICT DON'TS:
{donts}"""
