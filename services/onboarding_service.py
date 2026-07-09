import logging
logger = logging.getLogger(__name__)
import os
import re
from openai import AsyncOpenAI

openai_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))

NAME_ONBOARDING_PROMPT = (
    "Yeah, I would love to answer it but before that all I need to know is your name. "
    "What should I call you? (Please type just your name, e.g., Deepthi)"
)

ONBOARDING_COMPLETE_REPLY = (
    "Thank you! Your profile is all set.\n"
    "Welcome to JanmaSethu. I know that the journey to parenthood is filled with ups and downs, endless questions, and moments where you just need someone to listen.\n\n"
    "That is why I am here.\n\n"
    "I am Sakhi, and I want you to think of me not just as a tool, but as your trusted companion. I am your judgment-free friend, here to hold your hand through it all - from pre-parenthood to pregnancy and beyond.\n\n"
    "How can I help you today?\n\n"
    "💛 I am a Safe Space: Pour your heart out, ask me the \"silly\" questions, or just vent. I am here to listen without judgment.\n\n"
    "👩‍⚕️ I offer Doctor-Approved Trust: While I speak to you like a friend, my wisdom comes from validated medical professionals, so you can trust the guidance I give.\n\n"
    "🧠 I bring Visual Clarity: Confused by medical terms? I use simple infographics to make complex topics clear and easy to understand.\n\n"
    "My goal is to restore your faith and give you strength when you need it most. I am ready to listen whenever you are ready to talk.\n\n"
)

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
        "help", "info", "information", "details", "detail", "tell", "side", "effect", "effects"
    }
    
    # Words that make a message a question ONLY if it starts with them
    invalid_starters = {
        "is", "are", "am", "does", "do", "did", "can", "could", "would", "should", "has", "have", "had", "will", "shall"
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
            
    # Also check for common phrases like "tell me", "can i", "is it"
    phrases = ["tell me", "can i", "is it", "how much", "how many", "what is", "explain me", "tell about"]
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

async def extract_gender_from_onboarding(message: str) -> str | None:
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
                        "You are an onboarding assistant. The user was asked for their gender.\n"
                        "Read the user's message and determine if they specified their gender.\n"
                        "Rules:\n"
                        "1. If the message is a general question, follow-up query, or contains question marks, return 'NONE'.\n"
                        "2. If they specify female (e.g. 'I am female', 'female', 'woman', 'f', 'nenu female'), return 'Female'.\n"
                        "3. If they specify male (e.g. 'I am male', 'male', 'man', 'm'), return 'Male'.\n"
                        "4. If they specify other, return 'Other'.\n"
                        "5. Otherwise, return 'NONE'."
                    )
                },
                {"role": "user", "content": cleaned}
            ],
            temperature=0.1,
            max_tokens=10,
        )
        result = response.choices[0].message.content.strip()
        if result in ["Female", "Male", "Other"]:
            return result
        return None
    except Exception as e:
        logger.error(f"Error in extract_gender_from_onboarding: {e}")
        # Only fallback to simple parsing if the message is very short (likely just a direct answer)
        if len(cleaned.split()) <= 3:
            lower = cleaned.lower()
            if "female" in lower or lower == "f":
                return "Female"
            if "male" in lower or lower == "m":
                return "Male"
            if "other" in lower or lower == "o":
                return "Other"
        return None

async def extract_location_from_onboarding(message: str) -> str | None:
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
                        "You are an onboarding assistant. The user was asked for their location (City/Town).\n"
                        "Read the user's message and extract their location.\n"
                        "Rules:\n"
                        "1. If the message is a general query, medical question, follow-up, or contains question marks, return 'NONE'.\n"
                        "2. The user may reply in English, Telugu, or Tinglish (e.g. 'Vizag lo untanu', 'from Hyderabad'). Extract the core location correctly.\n"
                        "3. Return the name of the city/town/location as a single clean word (capitalized, e.g. 'Vizag' or 'Hyderabad').\n"
                        "4. If no clear location is specified, return 'NONE'."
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
        logger.error(f"Error in extract_location_from_onboarding: {e}")
        return cleaned if len(cleaned.split()) <= 2 else None
