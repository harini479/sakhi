# services/consult_handoff.py
"""
Detects lab-test prescription / doctor prescription-call requests in Sakhi chat
(Web, Android, and WhatsApp) and returns the live list of available doctors
from public.consult_doctors so patients can pick a doctor and book a 5-minute
prescription call on /consult.

Never exposes private doctor email addresses or static Meet links.
"""
import os
import re
from typing import Any, Dict, List
from urllib.parse import urlencode

from supabase_client import async_supabase_select

PUBLIC_CONSULT_BASE = os.getenv("PUBLIC_SITE_URL", "https://janmasethu.com").rstrip("/")
DOCTORS_TABLE = os.getenv("CONSULT_DOCTORS_TABLE", "consult_doctors").strip() or "consult_doctors"

# Match lab-test / prescription / doctor-call booking intents (EN + Telugu + Tinglish)
_PRESCRIPTION_PATTERNS = [
    r"\bprescription\b",
    r"\bprescribe\b",
    r"\brx\b",
    r"\blab\s*(?:test)?\s*(?:slip|note|letter|order|form|prescription)\b",
    r"\bblood\s*test\s*(?:slip|note|letter|order|form|prescription)\b",
    r"\b(?:need|want|get|give|send|issue|write|book|schedule)\b.{0,30}\b(?:prescription|rx|doctor\s*call|doctor\s*slot|consult(?:ation)?|appointment|blood\s*test\s*slip|lab\s*order)\b",
    r"\b(?:book|schedule)\b.{0,20}\b(?:slot|doctor|consult(?:ation)?|call|appointment|meet)\b",
    r"\b(?:doctor|dr)\s*(?:call|slot|appointment|consult(?:ation)?|prescription|meet|video\s*call|available)\b",
    r"\bavailable\s*doctors?\b",
    r"\bwhich\s*doctor\b",
    r"\bprescription\s*(?:kavali|chahiye|ivvandi|kosam)\b",
    r"\bdoctor\s*(?:tho\s*matladali|call\s*kavali|appointment\s*kavali|slot\s*kavali)\b",
    r"\btest\s*(?:rasivvandi|slip\s*kavali|prescription\s*kavali|cheyinchukovali)\b",
    r"ప్రిస్క్రిప్షన్",
    r"డాక్టర్\s*(?:కాల్|అపాయింట్‌మెంట్|స్లాట్|కన్సల్టేషన్)",
    r"(?:స్లాట్|అపాయింట్‌మెంట్)\s*బుక్",
    r"ల్యాబ్\s*టెస్ట్\s*ప్రిస్క్రిప్షన్",
]
_COMPILED_PRESCRIPTION_RE = [re.compile(p, re.IGNORECASE) for p in _PRESCRIPTION_PATTERNS]

# Pure informational questions should NOT be hijacked into booking flow
_INFO_ONLY_RE = re.compile(
    r"^\s*(?:what\s+is|what\s+are|why\s+is|how\s+does|explain|tell\s+me\s+about|meaning\s+of|normal\s+range|normal\s+level)\b",
    re.IGNORECASE,
)

# Common lab test names for pre-filling /consult?test=...
_TEST_PATTERNS = [
    (r"\bbeta[\s-]*hcg\b|\bhcg\b|బీటా[\s-]*హెచ్‌?సిజి", "Beta-hCG Test"),
    (r"\bamh\b|ఏఎంహెచ్", "AMH Fertility Test"),
    (r"\btsh\b|\bthyroid\b|\bt3\b|\bt4\b|థైరాయిడ్", "Thyroid Panel (TSH / T3 / T4)"),
    (r"\bprolactin\b|ప్రొలాక్టిన్", "Prolactin Test"),
    (r"\bfsh\b|\blh\b", "FSH / LH Hormone Test"),
    (r"\bestradiol\b|\be2\b", "Estradiol (E2) Test"),
    (r"\bprogesterone\b|ప్రొజెస్టెరాన్", "Progesterone Test"),
    (r"\bsemen\s*analysis\b|\bsperm\s*test\b|వీర్య\s*పరీక్ష", "Semen Analysis"),
    (r"\bhba1c\b|\bsugar\b|\bglucose\b|\bdiabetes\b|షుగర్", "Blood Sugar / HbA1c Test"),
    (r"\bcbc\b|\bhemoglobin\b|\bhaemoglobin\b|\bhemogram\b|హీమోగ్లోబిన్", "CBC / Hemoglobin Test"),
    (r"\bvitamin\s*d\b|\bvit\s*d\b|విటమిన్\s*డి", "Vitamin D Test"),
    (r"\bvitamin\s*b12\b|\bb12\b|విటమిన్\s*బి12", "Vitamin B12 Test"),
    (r"\bferritin\b|\biron\b|ఐరన్", "Iron / Ferritin Test"),
    (r"\bpcos\b|\bpcod\b|పిసిఒఎస్|పిసిఒడి", "PCOS / Hormone Panel"),
    (r"\bultrasound\b|\bfollicular\s*(?:study|scan)\b|\btvs\b|\bscan\b|స్కాన్|అల్ట్రాసౌండ్", "Ultrasound / Scan Prescription"),
    (r"\brubella\b|\bhepatitis\b|\bhiv\b|\bstd\b", "Pre-Conception Screening"),
    (r"\bblood\s*test\b|\blab\s*test\b|రక్త\s*పరీక్ష|ల్యాబ్\s*టెస్ట్", "Lab / Blood Test Prescription"),
]
_COMPILED_TEST_RE = [(re.compile(p, re.IGNORECASE), label) for p, label in _TEST_PATTERNS]

_TELUGU_SCRIPT_RE = re.compile(r"[\u0C00-\u0C7F]")
_TINGLISH_HINT_RE = re.compile(
    r"\b(?:kavali|cheyali|ivvandi|cheppandi|kosam|matladali|unaru|unnaru|undhi|undi|naku|naaku|mee|maku)\b",
    re.IGNORECASE,
)


def is_prescription_or_consult_request(message: str) -> bool:
    """Return True if the user is asking for a lab-test prescription or doctor call slot."""
    text = (message or "").strip()
    if not text:
        return False
    # Do not hijack pure "what is AMH test?" educational queries unless prescription/slot is mentioned
    has_explicit_action = bool(
        re.search(r"prescription|\brx\b|prescribe|slip|order|book|slot|appointment|call|కన్సల్ట్|ప్రిస్క్రిప్షన్|స్లాట్", text, re.IGNORECASE)
    )
    if _INFO_ONLY_RE.search(text) and not has_explicit_action:
        return False
    return any(p.search(text) for p in _COMPILED_PRESCRIPTION_RE)


def extract_requested_test(message: str) -> str:
    text = (message or "").strip()
    for regex, label in _COMPILED_TEST_RE:
        if regex.search(text):
            return label
    return "Lab Test Prescription Consultation"


def _detect_reply_style(message: str, language: str | None) -> str:
    """
    Match the user's script and style:
    - Telugu Unicode script -> 'te' (colloquial Telugu script)
    - Roman-letter Telugu (Tinglish, e.g. 'naaku thyroid test prescription kavali') -> 'tinglish'
    - Explicit UI language 'te' with English-only text -> 'te'
    - Otherwise -> 'en'
    """
    text = message or ""
    if _TELUGU_SCRIPT_RE.search(text):
        return "te"
    if _TINGLISH_HINT_RE.search(text):
        return "tinglish"
    if (language or "").lower().startswith("te"):
        return "te"
    return "en"


async def fetch_available_doctors() -> List[Dict[str, Any]]:
    """Fetch active doctors from consult_doctors without exposing internal emails or static links."""
    try:
        rows = await async_supabase_select(
            DOCTORS_TABLE,
            select="id,name,specialty,work_start_ist,work_end_ist",
            filters="is_active=eq.true&order=name.asc",
        )
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _format_hours(doc: Dict[str, Any]) -> str:
    start = doc.get("work_start_ist") or "09:00"
    end = doc.get("work_end_ist") or "20:00"
    return f"{start}–{end} IST"


async def build_consult_handoff_payload(
    message: str,
    language: str | None = "en",
    channel: str = "web",
) -> Dict[str, Any]:
    """
    Build the Sakhi response payload listing available doctors for a 5-minute
    prescription video consultation.
    """
    test_name = extract_requested_test(message)
    doctors_raw = await fetch_available_doctors()
    reply_style = _detect_reply_style(message, language)

    available_doctors: List[Dict[str, Any]] = []
    for doc in doctors_raw:
        doc_id = doc.get("id")
        if not doc_id:
            continue
        qs = urlencode({"doctor_id": doc_id, "test": test_name})
        available_doctors.append(
            {
                "id": doc_id,
                "name": doc.get("name") or "Doctor",
                "specialty": doc.get("specialty") or "Fertility Specialist",
                "work_start_ist": doc.get("work_start_ist") or "09:00",
                "work_end_ist": doc.get("work_end_ist") or "20:00",
                "book_url": f"/consult?{qs}",
            }
        )

    general_qs = urlencode({"test": test_name})
    consult_url = f"/consult?{general_qs}"

    if reply_style == "tinglish":
        if available_doctors:
            doc_lines = "\n".join(
                f"• {d['name']} ({d['specialty']}) — {_format_hours(d)}"
                for d in available_doctors
            )
            if channel == "whatsapp":
                link = f"{PUBLIC_CONSULT_BASE}{consult_url}"
                reply = (
                    f"Nenu direct ga prescription ivvalenu, kani *{test_name}* kosam mana doctor tho 5-minute Google Meet video call book cheskovachu. 🩺\n\n"
                    f"Available unna doctors:\n{doc_lines}\n\n"
                    f"Meeku nacchina doctor mariyu time slot ni ikkada select cheskondi:\n{link}"
                )
            else:
                reply = (
                    f"Nenu direct ga prescription ivvalenu, kani **{test_name}** kosam mana doctor tho 5-minute Google Meet video call book cheskovachu. 🩺\n\n"
                    f"Kindha unna doctors lo okarini select cheskuni, meeku convenient slot book cheskondi:"
                )
        else:
            reply = (
                "Nenu direct ga prescription ivvalenu. Prastutam doctor slots update avtunnayi — "
                "konchem sepati tarvata /consult lo check cheyandi."
            )
    elif reply_style == "te":
        if available_doctors:
            doc_lines = "\n".join(
                f"• {d['name']} ({d['specialty']}) — {_format_hours(d)}"
                for d in available_doctors
            )
            if channel == "whatsapp":
                link = f"{PUBLIC_CONSULT_BASE}{consult_url}"
                reply = (
                    f"నేను నేరుగా ప్రిస్క్రిప్షన్ ఇవ్వలేను, కానీ *{test_name}* కోసం డాక్టర్‌తో 5-నిమిషాల వీడియో కాల్ (Google Meet) బుక్ చేసుకోవచ్చు. 🩺\n\n"
                    f"ప్రస్తుతం అందుబాటులో ఉన్న డాక్టర్లు:\n{doc_lines}\n\n"
                    f"మీకు నచ్చిన డాక్టర్, టైమ్ స్లాట్ ఇక్కడ సెలెక్ట్ చేయండి:\n{link}"
                )
            else:
                reply = (
                    f"నేను నేరుగా ప్రిస్క్రిప్షన్ ఇవ్వలేను, కానీ **{test_name}** కోసం మన డాక్టర్‌తో 5-నిమిషాల వీడియో కాల్ (Google Meet) బుక్ చేసుకోవచ్చు. 🩺\n\n"
                    f"కింద ఉన్న డాక్టర్లలో ఒకరిని సెలెక్ట్ చేసి, మీకు నచ్చిన స్లాట్ బుక్ చేయండి:"
                )
        else:
            reply = (
                "నేను నేరుగా ప్రిస్క్రిప్షన్ ఇవ్వలేను. ప్రస్తుతం డాక్టర్ స్లాట్లు అప్‌డేట్ అవుతున్నాయి — "
                "కొంచెం సేపటి తర్వాత /consult లో చెక్ చేయండి."
            )
    else:
        if available_doctors:
            doc_lines = "\n".join(
                f"• {d['name']} ({d['specialty']}) — {_format_hours(d)}"
                for d in available_doctors
            )
            if channel == "whatsapp":
                link = f"{PUBLIC_CONSULT_BASE}{consult_url}"
                reply = (
                    f"I can't issue prescriptions directly, but you can book a quick 5-minute Google Meet consultation with our doctor for *{test_name}*. 🩺\n\n"
                    f"Available doctors:\n{doc_lines}\n\n"
                    f"Pick a doctor and an available 5-minute slot here:\n{link}"
                )
            else:
                reply = (
                    f"I can't issue prescriptions directly, but you can book a quick 5-minute Google Meet call with our doctor for **{test_name}**. 🩺\n\n"
                    f"Choose an available doctor below to pick a slot and get your Meet link:"
                )
        else:
            reply = (
                "I can't issue prescriptions directly, and no doctor slots are listed right now. "
                "Please check /consult shortly to book a 5-minute prescription consultation."
            )

    return {
        "reply": reply,
        "mode": "consult_handoff",
        "intent": "prescription_consult",
        "route": "book_consult",
        "language": "tinglish" if reply_style == "tinglish" else ("te" if reply_style == "te" else "en"),
        "suggested_test": test_name,
        "consult_url": consult_url,
        "available_doctors": available_doctors,
    }
