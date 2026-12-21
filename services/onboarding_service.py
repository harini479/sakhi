# services/onboarding_service.py
"""
Onboarding Service — Handles new patient registration flow.
Steps: Name → Clinic Selection → Complete
"""
import logging
logger = logging.getLogger(__name__)
import os
import re
from openai import AsyncOpenAI

openai_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))

NAME_ONBOARDING_PROMPT = (
    "Welcome to Sakhi — your post-care companion! 🌺\n\n"
    "Before I can help you, I need to know your name. "
    "What should I call you? (Please type just your name, e.g., Deepthi)"
)

ONBOARDING_COMPLETE_REPLY = (
    "Thank you! Your profile is all set. ✅\n\n"
    "I am Sakhi, your post-care companion. I'm here to help you with "
    "questions about your treatment and recovery, using guidance "
    "approved by your doctor.\n\n"
    "You can ask me about:\n"
    "- 💊 Medications and dosages\n"
    "- 🍎 Diet and nutrition\n"
    "- 🏃 Activity and exercise\n"
    "- 🩺 Symptoms and concerns\n"
    "- 📋 Recovery milestones\n\n"
    "How can I help you today?"
)


def build_clinic_selection_prompt(clinics: list[dict]) -> str:
    """
    Build a numbered list of clinics for the patient to choose from.
    """
    if not clinics:
        return (
            "I'm sorry, there are no clinics registered in the system yet. "
            "Please contact your hospital for assistance."
        )

    lines = ["Which hospital/clinic are you associated with? Please reply with the number:\n"]
    for i, clinic in enumerate(clinics, 1):
        name = clinic.get("name", "Unknown Clinic")
        city = clinic.get("city", "")
        label = f"{i}. {name}"
        if city:
            label += f" ({city})"
        lines.append(label)

    return "\n".join(lines)


def extract_clinic_selection(message: str, clinics: list[dict]) -> dict | None:
    """
    Parse user's reply to select a clinic.
    Accepts: number (e.g., "1"), or clinic name.
    Returns the selected clinic dict, or None if invalid.
    """
    cleaned = message.strip()

    # Try number selection
    try:
        num = int(cleaned)
        if 1 <= num <= len(clinics):
            return clinics[num - 1]
    except ValueError:
        pass

    # Try name match (case-insensitive)
    cleaned_lower = cleaned.lower()
    for clinic in clinics:
        clinic_name = (clinic.get("name") or "").lower()
        if clinic_name and (cleaned_lower in clinic_name or clinic_name in cleaned_lower):
            return clinic

    return None


def is_onboarding_input_invalid(message: str) -> bool:
    """
    Returns True if the message looks like a medical query, general question,
    or follow-up query, and thus should NOT be accepted as name/gender/location.
    """
    cleaned = message.strip().lower()
    if not cleaned:
        return True

    # Check for question mark
    if "?" in cleaned:
        return True

    # Common question words, medical terms, and general queries as whole words
    invalid_words = {
        "what", "how", "why", "when", "who", "where", "which", "whose", "whom",
        "explain", "describe", "ivf", "iui", "pregnancy", "pregnant", "fertility", "infertility",
        "symptom", "symptoms", "treatment", "treatments", "doctor", "doctors", "hospital", "hospitals",
        "clinic", "clinics", "cost", "costs", "price", "prices", "fee", "fees", "charge", "charges",
        "medicine", "medicines", "pill", "pills", "drug", "drugs", "pain", "bleeding", "bleed",
        "period", "periods", "cycle", "cycles", "ovulation", "sperm", "egg", "eggs", "embryo",
        "uterus", "fallopian", "ovary", "ovaries", "ovarian", "hormone", "hormones", "thyroid",
        "pcos", "pcod", "miscarriage", "miscarriages", "journey", "success", "rate", "rates",
        "help", "info", "information", "details", "detail", "tell", "side", "effect", "effects",
        "fever", "bath", "walk", "eat", "diet", "mango", "food", "water", "sleep",
    }

    # Words that make a message a question ONLY if it starts with them
    invalid_starters = {
        "is", "are", "am", "does", "do", "did", "can", "could", "would", "should",
        "has", "have", "had", "will", "shall",
    }

    # Split the message into words using regex to handle punctuation
    words = re.findall(r"\b[a-z']+\b", cleaned)
    if not words:
        return True

    # Check first word
    if words[0] in invalid_starters:
        return True

    # Check all words
    for word in words:
        if word in invalid_words:
            return True

    # Also check for common phrases
    phrases = [
        "tell me", "can i", "is it", "how much", "how many",
        "what is", "explain me", "tell about",
    ]
    for phrase in phrases:
        if phrase in cleaned:
            return True

    return False


async def extract_name_from_onboarding(message: str) -> str | None:
    if is_onboarding_input_invalid(message):
        return None
    cleaned = message.strip()
    if not cleaned:
        return None
    try:
        response = await openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an onboarding assistant. The user is registering their profile and was asked for their name.\n"
                        "Read the user's message and extract their name.\n"
                        "Rules:\n"
                        "1. If the message is a general query, medical question, follow-up query, or contains question marks, return 'NONE'.\n"
                        "2. If the user does not state a name or indicates they do not want to state it, return 'NONE'.\n"
                        "3. The user may reply in English, Telugu, or Tinglish (e.g. 'naa peru Deepthi'). Extract the core name correctly.\n"
                        "4. Otherwise, return only the extracted name as a single clean word (capitalized, e.g. 'Deepthi' or 'Harini'). Do not include any punctuation or other words."
                    )
                },
                {"role": "user", "content": cleaned}
            ],
            temperature=0.1,
            max_tokens=15,
        )
        result = response.choices[0].message.content.strip()
        if result == "NONE" or not result or len(result.split()) > 2:
            return None
        return result
    except Exception as e:
        logger.error(f"Error in extract_name_from_onboarding: {e}")
        return cleaned if len(cleaned.split()) <= 2 else None
