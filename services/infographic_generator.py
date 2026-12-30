# services/infographic_generator.py
"""
100% Free Visual Summary Infographic Generator using Google AI Studio's free
Gemini Flash-Lite text model (with instant zero-API local fallback).

Called ONLY when OpenAI answers a medical/fertility question in Sakhi chat
and no strongly relevant curated Sakhi FAQ infographic_url exists.

Returns a structured JSON summary_card rendered as a crisp pastel infographic
card in React (Desktop Web + Android), with zero garbled image text and zero
paid image-generation billing required.

Optional paid image mode: set GEMINI_IMAGE_MODE=paid in Whatsapp_backend/.env
once billing is enabled on your Google AI Studio project.
"""
import base64
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
LOCAL_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "generated_infographics"

DEFAULT_TEXT_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
]
DEFAULT_IMAGE_MODELS = [
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-lite-image",
]

_DEFAULT_ICONS = ["💡", "💧", "🥗", "🩺", "😴", "✨"]


def _is_enabled() -> bool:
    flag = os.getenv("GENERATE_INFOGRAPHIC_ENABLED", "true").strip().lower()
    return flag not in ("0", "false", "no", "off")


def _clean_text_for_prompt(text: str, max_chars: int = 1400) -> str:
    cleaned = re.sub(r"(?i)\n\s*follow\s*-?\s*ups?\s*:.*$", "", text or "", flags=re.DOTALL)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_chars]


def _pick_icon(text: str, idx: int) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("water", "hydrat", "fluid", "drink", "amniotic")):
        return "💧"
    if any(k in low for k in ("sleep", "rest", "tired", "fatigue", "mood", "stress")):
        return "😴"
    if any(k in low for k in ("food", "diet", "eat", "iron", "vitamin", "omega", "folic", "nutri")):
        return "🥗"
    if any(k in low for k in ("doctor", "consult", "test", "scan", "clinic", "checkup", "medical")):
        return "🩺"
    if any(k in low for k in ("risk", "warning", "avoid", "preterm", "complication", "bleed", "pain")):
        return "⚠️"
    if any(k in low for k in ("baby", "embryo", "egg", "pregnant", "pregnan", "fertility")):
        return "🌸"
    if any(k in low for k in ("energy", "exercise", "walk", "yoga", "active")):
        return "⚡"
    return _DEFAULT_ICONS[idx % len(_DEFAULT_ICONS)]


def _build_local_summary_card(question: str, answer: str, language: str) -> Optional[Dict[str, Any]]:
    """
    Zero-API deterministic fallback: converts OpenAI's reply into a clean
    structured infographic card so every non-FAQ reply always gets a visual.
    """
    raw = re.sub(r"(?i)\n\s*follow\s*-?\s*ups?\s*:.*$", "", answer or "", flags=re.DOTALL).strip()
    if len(raw) < 40:
        return None

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    bullets: List[Dict[str, str]] = []
    tip = ""

    for line in lines:
        plain = re.sub(r"^[•\-*]\s*|\d+\.\s*", "", line).strip()
        if not plain:
            continue
        is_bullet = line.startswith(("-", "*", "•")) or bool(re.match(r"^\d+\.", line))
        if (
            not is_bullet
            and len(plain) <= 200
            and re.search(r"\b(consult|remember to consult|speak with|see your doctor|check with your doctor)\b", plain, re.IGNORECASE)
            and not tip
        ):
            tip = re.sub(r"[*_`#]+", "", plain).strip()
            continue
        if is_bullet:
            # Support "- *Heading*: description" or "- **Heading**: description"
            m = re.match(r"^\*{1,2}([^*]+)\*{1,2}\s*[:\-–]\s*(.+)$", plain)
            if m:
                heading = m.group(1).strip()
                body = re.sub(r"[*_`#]+", "", m.group(2)).strip()
            else:
                cleaned = re.sub(r"[*_`#]+", "", plain).strip()
                if ":" in cleaned and len(cleaned.split(":", 1)[0]) <= 40:
                    heading, body = [p.strip() for p in cleaned.split(":", 1)]
                else:
                    words = cleaned.split()
                    heading = " ".join(words[:3]).rstrip(".,;:")
                    body = cleaned
            bullets.append(
                {
                    "icon": _pick_icon(f"{heading} {body}", len(bullets)),
                    "heading": heading[:48],
                    "text": body[:160],
                }
            )
            if len(bullets) >= 4:
                break

    # If answer had paragraphs without bullets, split sentences into takeaway cards
    if len(bullets) < 2:
        joined = re.sub(r"[*_`#]+", "", " ".join(lines))
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", joined) if len(s.strip()) >= 20]
        bullets = []
        for s in sentences[:4]:
            if re.search(r"\b(consult|doctor)\b", s, re.IGNORECASE) and not tip:
                tip = s[:180]
                continue
            words = s.split()
            heading = " ".join(words[:3]).rstrip(".,;:")
            bullets.append(
                {
                    "icon": _pick_icon(s, len(bullets)),
                    "heading": heading[:48],
                    "text": s[:160],
                }
            )

    if not bullets:
        return None

    clean_q = re.sub(r"[?!.]+$", "", (question or "").strip())
    title = clean_q[:64] if len(clean_q) >= 6 else "Quick Visual Summary"
    lang_low = (language or "en").lower()
    if "tinglish" in lang_low:
        subtitle = "Sakhi Quick Visual Guide"
        if not tip:
            tip = "Personalized advice kosam mee doctor ni consult cheyandi."
    elif "telugu" in lang_low or lang_low == "te":
        subtitle = "సఖి చిన్న గైడ్"
        if not tip:
            tip = "మీ పరిస్థితికి తగ్గ సలహా కోసం డాక్టర్‌ని కలవండి."
    else:
        subtitle = "Quick Visual Guide"
        if not tip:
            tip = "Consult your doctor for personalized advice."

    return {
        "title": title,
        "subtitle": subtitle,
        "cards": bullets[:4],
        "tip": tip,
        "footer": "Educational guide • JanmaSethu & Sakhi",
        "source": "summary_local",
    }


def _build_summary_prompt(question: str, answer: str, language: str) -> str:
    lang_low = (language or "en").lower()
    if "tinglish" in lang_low:
        lang_rule = (
            "Write ALL fields in natural, simple Tinglish (spoken Telugu in English/Roman letters ONLY). "
            "Do NOT use Telugu script."
        )
    elif "telugu" in lang_low or lang_low == "te":
        lang_rule = "Write ALL fields in simple, everyday colloquial Telugu script (not heavy/bookish words)."
    elif "hindi" in lang_low or lang_low == "hi":
        lang_rule = "Write ALL fields in simple, friendly everyday Hindi."
    else:
        lang_rule = "Write ALL fields in crisp, simple English."

    return (
        "Convert the verified medical answer below into a structured 4-step illustrated "
        "healthcare infographic layout (STRICT JSON ONLY, no markdown fences, no extra prose).\n"
        f"Language rule: {lang_rule}\n"
        "Use ONLY facts from the answer below — do NOT invent diagnoses, dosages, or new claims.\n"
        "Allowed icon values (pick the single best match): "
        "hydration, sleep, nutrition, baby, heart, medical, warning, shield, energy, check, communication.\n"
        "JSON schema:\n"
        "{\n"
        '  "title": "Main infographic title (4-7 words)",\n'
        '  "subtitle": "Gentle reassuring subtitle (4-7 words)",\n'
        '  "cards": [\n'
        '    {\n'
        '      "step": 1,\n'
        '      "heading": "Column header (2-4 words)",\n'
        '      "icon": "icon from allowed list",\n'
        '      "subheading": "Short point title (2-3 words)",\n'
        '      "text": "Crisp explanation (max 15 words)",\n'
        '      "subheading2": "Optional 2nd short point title (or empty string)",\n'
        '      "text2": "Optional 2nd crisp explanation (max 14 words, or empty string)"\n'
        '    }\n'
        '  ],\n'
        '  "tip": "Warm reminder starting with Remember: (1 short sentence advising consulting their doctor)"\n'
        "}\n"
        "ALWAYS return exactly 4 columns in cards (step 1, 2, 3, 4) forming a clear visual flow:\n"
        "1. Core Rule / Overview, 2. Key Benefits / Changes, 3. Risks / What to Watch For, 4. Practical Tip / Support.\n\n"
        f"Question: {_clean_text_for_prompt(question, 220)}\n"
        f"Answer: {_clean_text_for_prompt(answer, 1400)}"
    )


def _normalize_summary_card(data: Any, source: str) -> Optional[Dict[str, Any]]:
    if not isinstance(data, dict):
        return None
    title = str(data.get("title") or "").strip()
    raw_cards = data.get("cards")
    if not title or not isinstance(raw_cards, list) or not raw_cards:
        return None

    cards: List[Dict[str, Any]] = []
    for idx, c in enumerate(raw_cards[:4]):
        if not isinstance(c, dict):
            continue
        heading = str(c.get("heading") or "").strip()
        text = str(c.get("text") or "").strip()
        subheading = str(c.get("subheading") or "").strip()
        subheading2 = str(c.get("subheading2") or "").strip()
        text2 = str(c.get("text2") or "").strip()
        if not (heading or text):
            continue
        icon = str(c.get("icon") or _pick_icon(f"{heading} {text}", idx)).strip()[:24]
        cards.append(
            {
                "step": idx + 1,
                "icon": icon or "heart",
                "heading": heading[:56] or f"Step {idx + 1}",
                "subheading": subheading[:40],
                "text": text[:180],
                "subheading2": subheading2[:40],
                "text2": text2[:160],
            }
        )
    if not cards:
        return None

    return {
        "title": title[:80],
        "subtitle": str(data.get("subtitle") or "Quick Visual Guide").strip()[:48],
        "cards": cards,
        "tip": str(data.get("tip") or "").strip()[:200],
        "footer": "Educational guide • Consult your doctor • JanmaSethu & Sakhi",
        "source": source,
    }


async def generate_summary_card_for_answer(
    question: str,
    answer: str,
    language: str = "en",
) -> Optional[Dict[str, Any]]:
    """
    Generate a crisp structured Visual Summary Card (100% free tier via
    gemini-flash-lite-latest, with instant zero-API local fallback).
    """
    if not _is_enabled() or not answer or len(answer.strip()) < 40:
        return None

    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if api_key:
        configured = (os.getenv("GEMINI_TEXT_MODEL") or "").strip()
        models_to_try = [configured] if configured else []
        for m in DEFAULT_TEXT_MODELS:
            if m not in models_to_try:
                models_to_try.append(m)

        prompt = _build_summary_prompt(question, answer, language)
        request_body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.25,
                "maxOutputTokens": 700,
            },
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for model_name in models_to_try:
                    resp = await client.post(
                        f"{GEMINI_BASE_URL}/{model_name}:generateContent",
                        headers={
                            "x-goog-api-key": api_key,
                            "Content-Type": "application/json",
                        },
                        json=request_body,
                    )
                    if resp.status_code in (404, 503):
                        logger.warning(f"Gemini free summary model '{model_name}' unavailable ({resp.status_code}), trying next...")
                        continue
                    if resp.status_code != 200:
                        logger.warning(f"Gemini free summary error ({model_name}, HTTP {resp.status_code}): {resp.text[:200]}")
                        break
                    parts = (((resp.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                    raw_text = "".join(p.get("text", "") for p in parts).strip()
                    if not raw_text:
                        continue
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE).strip()
                    parsed = json.loads(raw_text)
                    normalized = _normalize_summary_card(parsed, source="gemini_free_card")
                    if normalized:
                        logger.info(f"Generated free visual summary card via {model_name}")
                        return normalized
        except Exception as exc:
            logger.warning(f"Gemini free summary card skipped, using local parser: {exc}")

    return _build_local_summary_card(question, answer, language)


# ── Optional Paid Image Mode (disabled by default to keep testing 100% free) ──

def _extract_inline_image(payload: dict) -> Optional[tuple[str, str]]:
    for cand in payload.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return inline["data"], inline.get("mimeType") or inline.get("mime_type") or "image/png"
    return None


async def _try_upload_to_supabase_storage(image_bytes: bytes, mime_type: str, filename: str) -> Optional[str]:
    supabase_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    service_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    bucket = (os.getenv("INFOGRAPHIC_STORAGE_BUCKET") or "infographics").strip()
    if not (supabase_url and service_key and bucket):
        return None
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{supabase_url}/storage/v1/object/{bucket}/{filename}",
                headers={
                    "Authorization": f"Bearer {service_key}",
                    "apikey": service_key,
                    "Content-Type": mime_type,
                    "x-upsert": "true",
                },
                content=image_bytes,
            )
        if resp.status_code in (200, 201):
            return f"{supabase_url}/storage/v1/object/public/{bucket}/{filename}"
    except Exception as exc:
        logger.warning(f"Supabase Storage upload failed: {exc}")
    return None


async def generate_infographic_for_answer(
    question: str,
    answer: str,
    language: str = "en",
) -> Optional[str]:
    """Only runs when GEMINI_IMAGE_MODE=paid is explicitly set in .env."""
    if os.getenv("GEMINI_IMAGE_MODE", "free").strip().lower() != "paid":
        return None
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key or not answer or len(answer.strip()) < 40:
        return None

    configured_model = (os.getenv("GEMINI_IMAGE_MODEL") or "").strip()
    models_to_try = [configured_model] if configured_model else []
    for m in DEFAULT_IMAGE_MODELS:
        if m not in models_to_try:
            models_to_try.append(m)

    prompt = (
        "Create a clean pastel pink/lavender vertical educational infographic for 'JanmaSethu & Sakhi' "
        f"based ONLY on this answer:\nQuestion: {_clean_text_for_prompt(question, 200)}\n"
        f"Answer: {_clean_text_for_prompt(answer, 900)}"
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            for model_name in models_to_try:
                resp = await client.post(
                    f"{GEMINI_BASE_URL}/{model_name}:generateContent",
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=body,
                )
                if resp.status_code != 200:
                    continue
                extracted = _extract_inline_image(resp.json())
                if extracted:
                    b64_data, mime_type = extracted
                    image_bytes = base64.b64decode(b64_data)
                    ext = "png" if "png" in mime_type else "jpeg"
                    filename = f"sakhi-{uuid.uuid4().hex}.{ext}"
                    public_url = await _try_upload_to_supabase_storage(image_bytes, mime_type, filename)
                    if public_url:
                        return public_url
                    return f"data:{mime_type};base64,{b64_data}"
    except Exception as exc:
        logger.warning(f"Paid infographic image failed: {exc}")
    return None
