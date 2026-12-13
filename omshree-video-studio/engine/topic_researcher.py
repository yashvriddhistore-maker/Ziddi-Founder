"""SHREE Step-0 Topic & Landing Page Auto-Researcher:
Breaks down a raw topic (e.g. 'Haldi Mala'), identifies connected Devi/Devta,
matches the authentic famous Shastra/Granth, reads the user's Landing Page URL
for exact Item Focus & context, and returns a clean editable brief for human OK.
"""

from __future__ import annotations

import html
import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib.parse import urljoin

from config import AppConfig


def extract_landing_page_images(url: str, out_dir: Path, max_images: int = 5) -> List[Path]:
    """Download real high-res product images from the user's landing page URL (skipping tiny icons/logos)."""
    u = (url or "").strip()
    if not u or not (u.startswith("http://") or u.startswith("https://")):
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    try:
        import requests  # type: ignore
        from PIL import Image

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        resp = requests.get(u, headers=headers, timeout=12)
        if not resp.ok:
            return []
        raw = resp.text or ""
        candidates: List[str] = []
        # 1) Prioritize og:image & twitter:image (usually primary product photo!)
        for m in re.finditer(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']', raw, flags=re.I):
            candidates.append(urljoin(u, html.unescape(m.group(1).strip())))
        # 2) Scan <img src="..."> and data-src="..."
        for m in re.finditer(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)["\']', raw, flags=re.I):
            src = urljoin(u, html.unescape(m.group(1).strip()))
            low = src.lower()
            if any(skip in low for skip in ("logo", "icon", "favicon", "sprite", "avatar", "pixel", ".svg", "data:image")):
                continue
            candidates.append(src)

        seen = set()
        for img_url in candidates:
            if img_url in seen or len(saved) >= max_images:
                continue
            seen.add(img_url)
            try:
                ir = requests.get(img_url, headers=headers, timeout=12)
                if not ir.ok or len(ir.content) < 18_000:
                    continue
                im = Image.open(BytesIO(ir.content)).convert("RGB")
                if min(im.size) < 320:
                    continue
                dst = out_dir / f"lp_product_{len(saved) + 1:02d}.png"
                im.save(dst, quality=94)
                saved.append(dst)
            except Exception:
                continue
    except Exception:
        pass
    return saved


def _fetch_landing_page_text(url: str) -> Tuple[bool, str, str]:
    """Fetch landing page and return (ok, page_title, clean_excerpt)."""
    u = (url or "").strip()
    if not u or not (u.startswith("http://") or u.startswith("https://")):
        return False, "", ""
    try:
        import requests  # type: ignore

        resp = requests.get(
            u,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=12,
        )
        if not resp.ok:
            return False, "", ""
        raw = resp.text or ""
        title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, flags=re.I | re.S)
        page_title = html.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""

        meta_m = re.search(
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
            raw,
            flags=re.I | re.S,
        )
        meta_desc = html.unescape(re.sub(r"\s+", " ", meta_m.group(1)).strip()) if meta_m else ""

        # Strip scripts/styles and HTML tags
        cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = html.unescape(re.sub(r"\s+", " ", cleaned)).strip()
        excerpt = f"{page_title}. {meta_desc}. {cleaned[:2000]}".strip(". ")
        return True, page_title, excerpt[:2400]
    except Exception:
        return False, "", ""


_SANATAN_KB = [
    (
        ("haldi", "हल्दी", "haridra", "हरिद्रा", "baglamukhi", "बगलामुखी", "pitambara", "पीतांबरा"),
        {
            "refined_topic_hi": "हल्दी माला (Haldi Mala): माँ बगलामुखी व बृहस्पति साधना का शास्त्रीय महत्व",
            "refined_topic_en": "Haldi Mala (Turmeric Rosary): Scriptural Heritage of Maa Baglamukhi & Guru Brihaspati",
            "connected_deity": "माँ बगलामुखी (दशमहाविद्या — पीतांबरा) एवं देवगुरु बृहस्पति",
            "shastra_granth_ref": "रुद्रयामल तंत्र, बगलामुखी रहस्य एवं वैदिक जप परंपरा",
            "item_focus": "प्राकृतिक साबुत हल्दी (हरिद्रा) की गाँठों से निर्मित 108 मनकों की हल्दी माला",
            "origin_context": "भारत की शुद्ध प्राकृतिक हरिद्रा (हल्दी) परंपरा और पीतांबरा-बृहस्पति जप संदर्भ",
        },
    ),
    (
        ("kamal gatta", "kamalgatta", "कमल गट्टा", "कमलगट्टा", "lotus seed"),
        {
            "refined_topic_hi": "कमल गट्टा माला: माँ महालक्ष्मी उपासना और वैदिक परंपरा",
            "refined_topic_en": "Kamal Gatta Mala: Maa Mahalakshmi Upasana & Vedic Tradition",
            "connected_deity": "माँ महालक्ष्मी (कमलासना)",
            "shastra_granth_ref": "श्री सूक्त (ऋग्वेद परिशिष्ट) एवं पद्म पुराण",
            "item_focus": "प्राकृतिक सूखे कमल के बीजों से बनी 108 मनकों की कमल गट्टा माला",
            "origin_context": "पवित्र कमल-बीज की उत्पत्ति और श्री सूक्त जप परंपरा",
        },
    ),
    (
        ("tulsi", "तुलसी"),
        {
            "refined_topic_hi": "तुलसी माला: श्री विष्णु व श्री कृष्ण भक्ति में इसका प्रामाणिक महत्व",
            "refined_topic_en": "Tulsi Mala: Authentic Significance in Vaishnava Bhakti Tradition",
            "connected_deity": "भगवान श्री विष्णु एवं श्री कृष्ण",
            "shastra_granth_ref": "पद्म पुराण, स्कंद पुराण एवं वैष्णव आगम परंपरा",
            "item_focus": "वृंदावन की शुद्ध श्यामा / रामा तुलसी काष्ठ से निर्मित माला",
            "origin_context": "ब्रज-वृंदावन की शुद्ध तुलसी काष्ठ और वैष्णव जप-साधना परंपरा",
        },
    ),
    (
        ("sphatik", "स्फटिक", "crystal mala", "quartz"),
        {
            "refined_topic_hi": "स्फटिक माला: शीतल ऊर्जा, ध्यान और असली पहचान के नियम",
            "refined_topic_en": "Sphatik Mala (Natural Quartz): Calm Meditation & Authenticity Rules",
            "connected_deity": "माँ सरस्वती, माँ महालक्ष्मी एवं चंद्र-शिव तत्व",
            "shastra_granth_ref": "वैदिक मंत्र-जप शास्त्र एवं गरुड़ पुराण रत्न-परंपरा",
            "item_focus": "प्राकृतिक पारदर्शी स्फटिक (Natural Clear Quartz) 108 मनका माला",
            "origin_context": "प्राकृतिक हिमालयी व खनिज स्फटिक बनाम कृत्रिम काँच का अंतर",
        },
    ),
    (
        ("vaijayanti", "वैजयंती", "vaijanti"),
        {
            "refined_topic_hi": "वैजयंती माला: श्री कृष्ण की प्रिय वनमाला और शास्त्रीय संदर्भ",
            "refined_topic_en": "Vaijayanti Mala: Sacred Heritage & Scriptural Context",
            "connected_deity": "भगवान श्री कृष्ण एवं श्री विष्णु",
            "shastra_granth_ref": "विष्णु पुराण, महाभारत एवं ब्रज भक्ति परंपरा",
            "item_focus": "प्राकृतिक वैजयंती के बीजों से निर्मित प्रामाणिक 108 मनका माला",
            "origin_context": "प्राकृतिक वन-बीज वैजयंती की पहचान और ब्रज परंपरा",
        },
    ),
    (
        ("4 mukhi", "4-mukhi", "char mukhi", "चार मुखी", "चारमुखी", "chaturmukhi"),
        {
            "refined_topic_hi": "4 मुखी रुद्राक्ष: ब्रह्मा तत्व, प्राकृतिक पहचान और शास्त्रीय महत्व",
            "refined_topic_en": "4 Mukhi Rudraksha: Brahma Symbolism, Natural Structure & Authenticity",
            "connected_deity": "चतुर्मुख ब्रह्मा जी (ज्ञान एवं वाणी तत्व)",
            "shastra_granth_ref": "शिव महापुराण (विद्येश्वर संहिता) एवं पद्म पुराण",
            "item_focus": "प्राकृतिक नेपाली 4 मुखी रुद्राक्ष (स्पष्ट चार प्राकृतिक रेखाएँ)",
            "origin_context": "नेपाल बनाम इंडोनेशियाई 4 मुखी रुद्राक्ष की बनावट और उत्पत्ति",
        },
    ),
    (
        ("5 mukhi", "5-mukhi", "panch mukhi", "पांच मुखी", "पांचमुखी", "पाँच मुखी", "panchmukhi"),
        {
            "refined_topic_hi": "5 मुखी रुद्राक्ष: कालाग्नि रुद्र, पंचतत्व और दैनिक साधना का महत्व",
            "refined_topic_en": "5 Mukhi Rudraksha: Kalagni Rudra, Five Elements & Daily Sadhana",
            "connected_deity": "कालाग्नि रुद्र (भगवान शिव) एवं देवगुरु बृहस्पति तत्व",
            "shastra_granth_ref": "शिव महापुराण (विद्येश्वर संहिता) एवं श्रीमद्देवीभागवत",
            "item_focus": "प्राकृतिक नेपाली 5 मुखी रुद्राक्ष (स्पष्ट पाँच प्राकृतिक मुख)",
            "origin_context": "हिमालयी नेपाल बनाम जावा (इंडोनेशिया) 5 मुखी रुद्राक्ष का अंतर",
        },
    ),
    (
        ("7 mukhi", "7-mukhi", "sat mukhi", "सात मुखी", "सातमुखी", "saptmukhi"),
        {
            "refined_topic_hi": "7 मुखी रुद्राक्ष: माँ महालक्ष्मी, सप्तर्षि संदर्भ और असली पहचान",
            "refined_topic_en": "7 Mukhi Rudraksha: Maa Mahalakshmi, Saptarishi Context & Authenticity",
            "connected_deity": "माँ महालक्ष्मी एवं सप्तर्षि परंपरा",
            "shastra_granth_ref": "शिव महापुराण एवं पद्म पुराण",
            "item_focus": "प्राकृतिक नेपाली 7 मुखी रुद्राक्ष (सात स्पष्ट प्राकृतिक धाराएँ)",
            "origin_context": "नेपाली 7 मुखी रुद्राक्ष की प्राकृतिक संरचना और लैब प्रमाणन",
        },
    ),
    (
        ("shree yantra", "shri yantra", "श्री यंत्र", "श्रीयंत्र", "meru", "मेरु"),
        {
            "refined_topic_hi": "श्री यंत्र (महामेरु): पवित्र ज्यामिति, श्री विद्या और शुद्ध धातु का महत्व",
            "refined_topic_en": "Shree Yantra (Maha Meru): Sacred Geometry, Shree Vidya & Pure Metal",
            "connected_deity": "माँ ललिता त्रिपुरसुंदरी (आद्या शक्ति)",
            "shastra_granth_ref": "सौंदर्य लहरी, ललिता सहस्रनाम एवं तंत्रराज तंत्र (श्री विद्या)",
            "item_focus": "शुद्ध तांबा / पंचधातु से निर्मित प्रामाणिक श्री यंत्र (महामेरु)",
            "origin_context": "वैदिक श्री विद्या परंपरा और नौ त्रिकोणों की शुद्ध ज्यामिति",
        },
    ),
    (
        ("moti", "मोती", "pearl"),
        {
            "refined_topic_hi": "प्राकृतिक मोती (Pearl): चंद्र तत्व, उत्पत्ति और असली पहचान के नियम",
            "refined_topic_en": "Natural Pearl (Moti): Lunar Tradition, Origin & Authenticity Checks",
            "connected_deity": "चंद्र देव (सौम्य जल तत्व)",
            "shastra_granth_ref": "गरुड़ पुराण (रत्न परीक्षा) एवं बृहत्संहिता",
            "item_focus": "प्राकृतिक समुद्री / साउथ सी मोती (Natural Certified Pearl)",
            "origin_context": "समुद्री प्राकृतिक मोती बनाम फ्रेशवॉटर व कृत्रिम मोती का अंतर",
        },
    ),
    (
        ("pukhraj", "पुखराज", "yellow sapphire"),
        {
            "refined_topic_hi": "पुखराज (Yellow Sapphire): बृहस्पति तत्व, सीलोन उत्पत्ति और पहचान",
            "refined_topic_en": "Yellow Sapphire (Pukhraj): Brihaspati Heritage, Ceylon Origin & Checks",
            "connected_deity": "देवगुरु बृहस्पति एवं भगवान श्री विष्णु",
            "shastra_granth_ref": "गरुड़ पुराण (रत्न परीक्षा) एवं बृहत्संहिता",
            "item_focus": "प्राकृतिक अनहीटेड सीलोन पुखराज (Natural Yellow Sapphire)",
            "origin_context": "श्रीलंका (सीलोन) बनाम बैंकॉक पुखराज की स्पष्टता व प्रमाणन",
        },
    ),
]


def _call_gemini_research(topic: str, lp_title: str, lp_excerpt: str, language: str, api_key: str) -> Dict[str, Any]:
    is_hi = (language or "hi").startswith("hi")
    sys_prompt = """You are SHREE — a Vedic & Sanatan Heritage Research Assistant for brand OM SHREE.
Given a user's raw video topic and optional Landing Page content, break down and refine the inputs accurately:
1. Identify the exact connected Devi / Devta (deity) in Sanatan tradition.
2. Identify the authentic, well-known Shastra / Granth associated with that deity/item (e.g. Rudrayamala Tantra for Haldi Mala / Baglamukhi; Shiv Mahapuran for Rudraksha; Shree Suktam / Padma Puran for Kamal Gatta; Garud Puran Ratna Pariksha for gemstones).
3. If Landing Page content is provided, extract the exact product/item focus and story/origin details directly from the landing page!
4. Refine the topic into a calm, high-trust, focused title (NO miraculous guarantees/claims).

Return ONLY valid JSON:
{
  "refined_topic": "Clean focused video title in requested language",
  "connected_deity": "Connected Devi / Devta in Hindi (or English)",
  "shastra_granth_ref": "Famous authentic Shastra / Granth reference",
  "item_focus": "Exact item focus (using landing page details if provided)",
  "origin_context": "Relevant origin / traditional story context",
  "breakdown_notes": "2-3 short Hinglish bullet points explaining what SHREE found so the owner can review & OK"
}"""
    user_payload = json.dumps(
        {
            "raw_topic": topic,
            "language": "Hindi (Devanagari)" if is_hi else "English",
            "landing_page_title": lp_title,
            "landing_page_content": lp_excerpt,
        },
        ensure_ascii=False,
    )

    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=user_payload,
            config=types.GenerateContentConfig(
                system_instruction=sys_prompt,
                response_mime_type="application/json",
                temperature=0.3,
            ),
        )
        raw = (resp.text or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        return json.loads(raw)
    except Exception:
        pass

    import requests  # type: ignore

    for model_name in ("gemini-2.5-flash", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        r = requests.post(
            url,
            json={
                "system_instruction": {"parts": [{"text": sys_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
            },
            timeout=25,
        )
        if r.ok:
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(txt)
    raise RuntimeError("Gemini research unavailable")


def research_topic_and_landing_page(
    topic: str,
    cta_url: str,
    language: str,
    cfg: AppConfig,
) -> Dict[str, Any]:
    """Break down topic + read optional landing page URL and return proposed structured inputs for human approval."""
    raw_topic = (topic or "").strip()
    is_hi = (language or "hi").startswith("hi")
    lp_ok, lp_title, lp_excerpt = _fetch_landing_page_text(cta_url)

    # 1) Try Gemini 2.5 Flash first when API key is configured
    if cfg.gemini_api_key:
        try:
            g = _call_gemini_research(raw_topic, lp_title, lp_excerpt, language, cfg.gemini_api_key)
            return {
                "refined_topic": (g.get("refined_topic") or raw_topic).strip(),
                "connected_deity": (g.get("connected_deity") or "").strip(),
                "shastra_granth_ref": (g.get("shastra_granth_ref") or "").strip(),
                "item_focus": (g.get("item_focus") or raw_topic).strip(),
                "origin_context": (g.get("origin_context") or "").strip(),
                "breakdown_notes": (g.get("breakdown_notes") or "").strip(),
                "landing_page_read": lp_ok,
                "landing_page_title": lp_title,
                "powered_by": "gemini",
            }
        except Exception as exc:
            print(f"[TopicResearcher] Gemini fallback ({exc})")

    # 2) Rich built-in Sanatan Knowledge Base + Landing Page extraction
    low = f"{raw_topic} {lp_title} {lp_excerpt[:400]}".lower()
    matched = None
    for keywords, info in _SANATAN_KB:
        if any(k in low for k in keywords):
            matched = info
            break

    if matched:
        refined_topic = matched["refined_topic_hi"] if is_hi else matched["refined_topic_en"]
        deity = matched["connected_deity"]
        granth = matched["shastra_granth_ref"]
        item_focus = lp_title if (lp_ok and lp_title and len(lp_title) > 5) else matched["item_focus"]
        origin_ctx = matched["origin_context"]
    else:
        refined_topic = f"{raw_topic} — शास्त्रीय संदर्भ, पहचान और शांत सत्य" if is_hi else f"{raw_topic} — Scriptural Context & Authenticity Guide"
        deity = f"{raw_topic} से संबंधित सनातन देव-तत्व"
        granth = "सनातन वैदिक एवं पुराण परंपरा"
        item_focus = lp_title if (lp_ok and lp_title) else f"प्रामाणिक {raw_topic}"
        origin_ctx = f"{raw_topic} की प्राकृतिक उत्पत्ति, पारंपरिक संदर्भ और असली पहचान"

    notes_lines = [
        f"• Devi / Devta: {deity}",
        f"• Famous Granth / Shastra: {granth}",
        f"• Item Focus: {item_focus}" + (" (Landing page se read kiya gaya ✅)" if lp_ok else ""),
    ]
    return {
        "refined_topic": refined_topic,
        "connected_deity": deity,
        "shastra_granth_ref": granth,
        "item_focus": item_focus,
        "origin_context": origin_ctx,
        "breakdown_notes": "\n".join(notes_lines),
        "landing_page_read": lp_ok,
        "landing_page_title": lp_title,
        "powered_by": "sanatan_kb",
    }
