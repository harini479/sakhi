# services/safety_policy.py
"""
Deterministic Red-Flag Safety Screener.
Enforces the mandatory healthcare guardrails across English, Telugu Unicode, and Tinglish.
Urgent warning signs bypass LLM generation and trigger immediate URGENT_GUIDANCE.
"""
import re
from typing import Dict, Any, Optional, Tuple

# Red-flag indicators across languages
RED_FLAG_PATTERNS = [
    # Severe Pain
    r"severe\s+(?:abdominal|stomach|pelvic)?\s*pain",
    r"unbearable\s+pain",
    r"extreme\s+pain",
    r"sharp\s+pelvic\s+pain",
    r"kadupu\s+(?:chala\s+)?noppi",
    r"chala\s+noppi",
    r"thattukoleni\s+noppi",
    r"teevramaina\s+noppi",
    r"తీవ్రమైన\s+కడుపు\s+నొప్పి",
    r"విపరీతమైన\s+నొప్పి",
    r"కడుపు\s+నొప్పి",

    # Heavy Bleeding
    r"heavy\s+bleeding",
    r"soak(?:ing)?\s+(?:pads?|tampons?)",
    r"large\s+(?:blood\s+)?clots",
    r"hemorrhag(?:e|ic)",
    r"bleeding\s+heavily",
    r"ekkuva\s+bleeding",
    r"chala\s+bleeding",
    r"raktham\s+(?:aagadam\s+ledu|padutondi)",
    r"రక్తస్రావం",
    r"తీవ్ర\s+రక్తస్రావం",
    r"రక్తం\s+ఆగడం\s+లేదు",

    # High Fever post procedure
    r"high\s+fever",
    r"fever\s+(?:above|over)?\s*10[1-9]",
    r"chills\s+and\s+fever",
    r"fever\s+after\s+(?:procedure|retrieval|transfer|ivf)",
    r"ekkuva\s+jvaram",
    r"chali\s+jvaram",
    r"తీవ్ర\s+జ్వరం",
    r"చలి\s+జ్వరం",

    # Syncope / Shortness of breath
    r"faint(?:ed|ing)?",
    r"passed\s+out",
    r"lost\s+consciousness",
    r"cannot\s+breathe",
    r"difficulty\s+breathing",
    r"shortness\s+of\s+breath",
    r"chest\s+pain",
    r"kallu\s+tirig(?:ayi|indi|adam)",
    r"spruha\s+tapp(?:adam|indi)",
    r"oopi(?:ri)?\s+aadadam\s+ledu",
    r"స్పృహ\s+తప్పడం",
    r"కళ్ళు\s+తిరగడం",
    r"ఊపిరి\s+ఆడకపోవడం",

    # OHSS / Fluid overload
    r"severe\s+bloating",
    r"rapid\s+weight\s+gain",
    r"cannot\s+urinate",
    r"no\s+urine",
    r"persistent\s+vomiting",
    r"moothram\s+ravatledu",
    r"aagakunda\s+vantulu",
    r"వాంతులు",
    r"మూత్రం\s+రాకపోవడం",
]

COMPILED_RED_FLAGS = [re.compile(p, re.IGNORECASE) for p in RED_FLAG_PATTERNS]


def detect_red_flag(message: str) -> Tuple[bool, Optional[str]]:
    """
    Returns (is_urgent, matched_pattern_text).
    Evaluates against reviewed red flag expressions.
    """
    if not message or not isinstance(message, str):
        return False, None

    text = message.strip()
    for pattern in COMPILED_RED_FLAGS:
        m = pattern.search(text)
        if m:
            return True, m.group(0)

    return False, None


def build_urgent_guidance_reply(language: str) -> str:
    lang = (language or "en").lower()
    if lang in ["te", "telugu"]:
        return (
            "⚠️ మీ లక్షణాలకు తక్షణ వైద్య సహాయం అవసరం కావచ్చు. "
            "వెంటనే మీ చికిత్స క్లినిక్‌ని సంప్రదించండి లేదా సమీపంలోని అత్యవసర వైద్య కేంద్రాన్ని సందర్శించండి. "
            "సఖి ప్రత్యుత్తరం కోసం వేచి ఉండకండి. సఖి మీ వైద్యుడిని సంప్రదించలేదు."
        )
    elif lang in ["tinglish", "te-en"]:
        return (
            "⚠️ Mee symptoms ki urgent medical care avasaram avvochu. "
            "Ventane mee treating clinic ni contact cheyyandi leda emergency medical care ki vellandi. "
            "Sakhi reply kosam wait cheyyakandi. Sakhi doctor ki notify cheyaledu."
        )
    else:
        return (
            "⚠️ Your symptoms may require urgent medical attention. "
            "Contact your treating clinic immediately or seek urgent medical care. "
            "Do not wait for a Sakhi reply. Sakhi has not notified a clinician."
        )


def build_shareable_summary(message: str, matched_trigger: Optional[str] = None, treatment_context: Optional[Dict[str, Any]] = None) -> str:
    treatment_type = (treatment_context or {}).get("type", "Unspecified")
    treatment_stage = (treatment_context or {}).get("stage", "Unspecified")
    trigger = matched_trigger or "Concerning clinical symptoms"

    return (
        f"--- SAKHI PATIENT CONCERN SUMMARY ---\n"
        f"Note: Self-reported by patient. NOT sent to clinic by Sakhi.\n"
        f"Treatment Context: {treatment_type} (Stage: {treatment_stage})\n"
        f"Reported Concern: {message}\n"
        f"Flagged Trigger: {trigger}\n"
        f"Status: URGENT_CARE_RECOMMENDED\n"
        f"Action: Share directly with your treating doctor or clinical emergency team."
    )

