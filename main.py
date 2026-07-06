# main.py
from typing import Dict, Any
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import asyncio
import re
from modules.user_profile import (
    create_user,
    update_preferred_language,
    update_relation,
    get_user_profile,
    get_user_profile,
    resolve_user_id_by_phone,
    get_user_by_phone,
    create_partial_user,
    update_user_profile,
    update_user_context,
    get_user_context,
    login_user,
)
from modules.response_builder import (
    classify_message,
    contains_telugu_unicode,
    force_rewrite_to_telugu,
    force_rewrite_to_tinglish,
    generate_intent_label,
    generate_medical_response,
    generate_smalltalk_response,
    is_mostly_english,
    process_background_followups,
)

from modules.conversation import save_user_message, save_sakhi_message, get_last_messages
from modules.user_answers import save_bulk_answers
# Legacy SLM-first routing is intentionally disabled.
# from modules.model_gateway import get_model_gateway, Route
# from modules.slm_client import get_slm_client
from modules.guardrails import get_guardrails
from modules.security import get_security_manager
from modules.lead_manager import handle_lead_flow, _get_chat_state
from modules.user_rewards import (
    award_points,
    store_new_question,
    get_user_rewards,
    classify_for_reward,
    RewardType,
)
import asyncio

app = FastAPI()



# CORS Configuration - Allow Replit frontend to call this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins for development
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize guardrails singleton.
# Legacy SLM/model gateway instances are intentionally disabled.
# model_gateway = get_model_gateway()
# slm_client = get_slm_client()
guardrails = get_guardrails()


class RegisterRequest(BaseModel):
    name: str  # full name
    email: str
    password: str
    phone_number: str | None = None
    role: str | None = "USER"
    preferred_language: str | None = None
    user_relation: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    user_id: str | None = None
    phone_number: str | None = None
    message: str
    language: str = "en"


class AnswerItem(BaseModel):
    question_key: str
    selected_options: list[str]


class UserAnswersRequest(BaseModel):
    user_id: str
    answers: list[AnswerItem]


class UpdateRelationRequest(BaseModel):
    user_id: str
    relation: str


class UpdatePreferredLanguageRequest(BaseModel):
    user_id: str
    preferred_language: str


@app.get("/")
def home():
    return {"message": "Sakhi API working!"}


@app.post("/expert/redirect")
async def expert_redirect(req: Dict[str, Any]):
    """
    Placeholder endpoint for Expert Redirection.
    Will be connected to the external Expert Dashboard codebase later.
    """
    logger.info(f"Expert Redirection Triggered: {req}")
    return {"status": "pushed_to_dashboard", "message": "Your question has been sent to our medical experts."}


@app.post("/user/register")
async def register_user(req: RegisterRequest):
    try:
        user_row = await create_user(
            name=req.name,
            email=req.email,
            phone_number=req.phone_number,
            password=req.password,
            role=req.role,
            preferred_language=req.preferred_language,
            relation=req.user_relation,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    user_id = user_row.get("user_id")

    return {"status": "success", "user_id": user_id, "user": user_row}


@app.post("/user/login")
async def login(req: LoginRequest):
    """
    Authenticate user with email and password.
    """
    if not req.email or not req.password:
        raise HTTPException(status_code=400, detail="email and password are required")
    
    try:
        user = await login_user(req.email, req.password)
        
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        
        return {
            "status": "success",
            "user_id": user.get("user_id"),
            "user": user
        }
        
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))





from openai import AsyncOpenAI
import os

import re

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
    "\U0001F49B I am a Safe Space: Pour your heart out, ask me the \"silly\" questions, or just vent. I am here to listen without judgment.\n\n"
    "\U0001F469\u200D\u2695\uFE0F I offer Doctor-Approved Trust: While I speak to you like a friend, my wisdom comes from validated medical professionals, so you can trust the guidance I give.\n\n"
    "\U0001F9E0 I bring Visual Clarity: Confused by medical terms? I use simple infographics to make complex topics clear and easy to understand.\n\n"
    "My goal is to restore your faith and give you strength when you need it most. I am ready to listen whenever you are ready to talk.\n\n"
)


async def _safe_save_user_message(user_id: str, message: str, language: str) -> None:
    try:
        await save_user_message(user_id, message, language)
    except Exception as e:
        print(f"Failed to save user message in background: {e}")


async def _safe_save_sakhi_message(user_id: str, message: str, language: str) -> None:
    try:
        await save_sakhi_message(user_id, message, language)
    except Exception as e:
        print(f"Failed to save Sakhi message in background: {e}")


async def _push_initial_question_reply(
    user_id: str,
    initial_question: str,
    language: str,
) -> None:
    import httpx
    from datetime import datetime

    callback_url = os.getenv("MIDDLEWARE_CALLBACK_URL")
    if not callback_url:
        print("Initial buffered question replay skipped: MIDDLEWARE_CALLBACK_URL is not set")
        return

    try:
        print(f"Initial buffered question replay scheduled for user {user_id}")
        await asyncio.sleep(2.0)

        user = await get_user_profile(user_id)
        if not user:
            print(f"Initial buffered question replay skipped: user {user_id} not found")
            return

        bg = BackgroundTasks()
        response_payload = await process_normal_chat_flow(
            user_id=user_id,
            message=initial_question,
            language=language,
            user=user,
            background_tasks=bg,
        )

        for task in bg.tasks:
            await task()

        final_payload = {
            "user_id": user_id,
            "data_type": "initial_question_answer",
            "timestamp": datetime.utcnow().isoformat(),
            "payload": response_payload,
            "language": response_payload.get("language", language),
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            print(f"Pushing initial buffered question reply to {callback_url} for user {user_id}")
            resp = await client.post(callback_url, json=final_payload)
            resp.raise_for_status()
            print(f"Initial buffered question reply delivered successfully (Status: {resp.status_code})")
    except Exception as e:
        print(f"Failed to process initial buffered question: {e}")


async def _finalize_visible_reply(user_id: str, text: str, fallback_name: str | None = None) -> str:
    """
    Convert any leaked masking tokens back to user-visible text before responding.
    """
    if not text:
        return text

    sec_manager = get_security_manager()
    unmask_async = getattr(sec_manager, "unmask_pii_async", None)
    if asyncio.iscoroutinefunction(unmask_async):
        final_text = await unmask_async(text, user_id)
    else:
        final_text = sec_manager.unmask_pii(text, user_id)

    safe_name = fallback_name.strip() if fallback_name and fallback_name.strip() else None
    if safe_name:
        final_text = re.sub(r"\{\{\s*PERSON_[a-zA-Z0-9]+\s*\}\}", safe_name, final_text)

    # Last-mile safety: no masking token should be visible to the user.
    final_text = re.sub(r"\{\{\s*[A-Z]+_[a-zA-Z0-9]+\s*\}\}", "", final_text)
    final_text = re.sub(r"\s+([,!.?])", r"\1", final_text)
    final_text = re.sub(r"[ \t]{2,}", " ", final_text)
    final_text = re.sub(r"\n{3,}", "\n\n", final_text)
    return final_text.strip()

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
        print(f"Error in extract_name_from_onboarding: {e}")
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
        print(f"Error in extract_gender_from_onboarding: {e}")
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
        print(f"Error in extract_location_from_onboarding: {e}")
        return cleaned if len(cleaned.split()) <= 2 else None


async def process_normal_chat_flow(
    user_id: str,
    message: str,
    language: str,
    user: dict,
    background_tasks: BackgroundTasks
) -> dict:
    # --- ZIP CODE EXTRACTION ---
    zip_match = re.search(r'\b\d{6}\b', message)
    if zip_match:
        extracted_zip = zip_match.group(0)
        await update_user_context(user_id, {"zip_code": extracted_zip})

    # ===== GUARDRAILS: Detect Intent & Handle Out-of-Scope =====
    # Check if user is asking about off-topic things (sports, movies, etc.)
    redirect_response = guardrails.get_redirect_for_out_of_scope(message)
    if redirect_response:
        # Politely redirect to fertility/pregnancy topics
        background_tasks.add_task(_safe_save_user_message, user_id, message, language)
        background_tasks.add_task(_safe_save_sakhi_message, user_id, redirect_response, language)
        return {
            "reply": redirect_response,
            "mode": "general",
            "language": language,
            "intent": "out_of_scope"
        }

    asyncio.create_task(_safe_save_user_message(user_id, message, language))

    # Conversation history for both context and RAG modes
    history = await get_last_messages(user_id, limit=5)

    try:
        classification = await classify_message(message, history)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed during initial processing: {e}")

    detected_lang = classification.get("language", "en").lower()
    signal = classification.get("signal", "NO")
    specialty = classification.get("specialty", "General")

    if detected_lang == "tinglish":
        target_lang = "Tinglish"   # respond in Tinglish
    elif detected_lang in ["telugu", "te"]:
        target_lang = "Telugu"
    else:
        target_lang = "English"


    # Fetch user name for personalization
    real_name = user.get("name")
    user_name = real_name.strip() if real_name and real_name.strip() else None

    print(f"DEBUG: Final user_name passed to LLM: '{user_name}'")

    # ===== HOSPITAL SEARCH =====
    if signal == "HOSPITAL_SEARCH":
        current_context = await get_user_context(user_id)
        zip_code = current_context.get("zip_code")
        
        if zip_code:
            search_query = f"{specialty}+hospitals" if specialty and specialty.lower() != "general" else "hospitals"
            map_url = f"https://www.google.com/maps/search/{search_query}+near+{zip_code}"
            
            reply_text = f"Here are the {specialty} hospitals near you: {map_url}" if specialty and specialty.lower() != "general" else f"Here are the hospitals near you: {map_url}"
            if target_lang == "Telugu":
                reply_text = f"మీకు సమీపంలోని హాస్పిటల్స్ ఇక్కడ ఉన్నాయి: {map_url}"
            elif target_lang == "Tinglish":
                reply_text = f"Meeku daggara lo unna hospitals ivi: {map_url}"
            
            background_tasks.add_task(_safe_save_sakhi_message, user_id, reply_text, target_lang)
            return {
                "reply": reply_text,
                "mode": "general",
                "language": target_lang,
                "route": "hospital_search",
                "intent": "hospital search",
                "specialty": specialty,
                "zip_code": zip_code
            }
        else:
            reply_text = "Could you please provide your 6-digit pincode so I can find hospitals near you?"
            if target_lang == "Telugu":
                reply_text = "దయచేసి మీ 6-అంకెల పిన్‌కోడ్‌ను ఇవ్వండి, తద్వారా నేను మీకు సమీపంలోని హాస్పిటల్స్‌ను కనుగొనగలను."
            elif target_lang == "Tinglish":
                reply_text = "Dhayachesi mee 6-digit pincode ivvandi, appudu nenu meeku daggara lo unna hospitals ni vetukuthanu."
                
            background_tasks.add_task(_safe_save_sakhi_message, user_id, reply_text, target_lang)
            return {
                "reply": reply_text,
                "mode": "general",
                "language": target_lang,
                "route": "hospital_search",
                "intent": "ask pincode"
            }

    # ===== GPT DIRECT (Small talk, no SLM) =====
    if signal == "SMALLTALK":
        try:
            smalltalk_task = asyncio.create_task(
                generate_smalltalk_response(
                    prompt=message,
                    target_lang=target_lang,
                    user_name=user_name,
                    history=history,
                )
            )
            intent_task = asyncio.create_task(generate_intent_label(message, target_lang=target_lang))
            final_ans, intent_label = await asyncio.gather(smalltalk_task, intent_task)

            final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)

            # HARD ENFORCEMENT: Tinglish check for SLM
            if target_lang.lower() == "tinglish":
                 if contains_telugu_unicode(final_ans) or is_mostly_english(final_ans):
                     print("⚠️ SLM Validation Failure. Forcing Rewrite.")
                     final_ans = await force_rewrite_to_tinglish(final_ans, user_name=real_name)
                     final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to generate GPT chat response: {e}")
        
        background_tasks.add_task(_safe_save_sakhi_message, user_id, final_ans, target_lang)
        
        # Light cleanup of output
        final_ans = guardrails.clean_output(final_ans)
        
        # STRIP FOLLOW-UP QUESTIONS for small talk (SLM_DIRECT should not have follow-ups)
        final_ans = re.sub(r'(?i)\n\s*follow\s*-?\s*ups?\s*:.*$', '', final_ans, flags=re.DOTALL).strip()
        
        # NUCLEAR CLEANUP for specific banned words
        final_ans = re.sub(r'(?i)\b(aam|aayi)\b[,.]*', '', final_ans).strip()

        reward_type = classify_for_reward(route="openai_direct")
        asyncio.create_task(award_points(user_id, reward_type))

        return {
            "reply": final_ans,
            "mode": "general",
            "language": target_lang,
            "route": "openai_direct",
            "intent": intent_label
        }
    
    # ===== LEGACY SLM_RAG PATH DISABLED =====
    elif False:
        # Perform RAG search using TRANSLATED QUERY for better recall
        try:
            # We pass the translated english query to the search function
            # Use english_intent_query for RAG search as it yields better semantic matches
            search_query = english_intent_query if english_intent_query else message
            kb_results, best_score = await hybrid_search_query(search_query) 
            context_text = format_hybrid_context(kb_results, best_score)
            
            # 0.85 Hard Gate check
            if best_score < INTEGRITY_THRESHOLD:
                try:
                    print(f"⚠️ INTEGRITY GATE TRIPPED: Score {best_score:.2f} < {INTEGRITY_THRESHOLD}")
                except UnicodeEncodeError:
                    print(f"INTEGRITY GATE TRIPPED: Score {best_score:.2f} < {INTEGRITY_THRESHOLD}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to perform RAG search: {e}")
        
        # Generate response using SLM with context
        try:
            effective_lang = "English" if target_lang in ["Tinglish", "Telugu"] else target_lang

            final_ans = await slm_client.generate_rag_response(
                context=context_text,
                message=message, # Keep original message for personality/tone matching
                language=effective_lang,
                user_name=user_name,
                history=history,
            )
            
            final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)

            # FORCE REWRITE
            if target_lang == "Tinglish":
                 print(f"ℹ️  Tinglish requested. Converting English SLM response to Tinglish...")
                 final_ans = await force_rewrite_to_tinglish(final_ans, user_name=real_name)
                 final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
            elif target_lang == "Telugu":
                 print(f"ℹ️  Telugu requested. Converting English SLM response to Telugu...")
                 final_ans = await force_rewrite_to_telugu(final_ans, user_name=real_name)
                 final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to generate SLM RAG response: {e}")
        
        try:
            await save_sakhi_message(user_id, final_ans, target_lang)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to save Sakhi message: {e}")
        
        # Extract metadata from KB results
        infographic_url = None
        youtube_link = None
        if kb_results:
            for item in kb_results:
                metadata = item.get("metadata") or {}
                if metadata.get("infographic_url"):
                    infographic_url = metadata["infographic_url"]
                if metadata.get("youtube_link"):
                    youtube_link = metadata["youtube_link"]
                
                # Fallback for old FAQ structure if any
                if item.get("source_type") == "FAQ":
                    if item.get("infographic_url"):
                        infographic_url = item["infographic_url"]
                    if item.get("youtube_link"):
                        youtube_link = item["youtube_link"]
                
                if infographic_url or youtube_link:
                    break
        
        response_payload = {
            "reply": final_ans,
            "mode": "medical",
            "language": target_lang,
            "youtube_link": youtube_link,
            "infographic_url": infographic_url,
            "route": "slm_rag",
            "intent": intent_label
        }
        
        # Light cleanup of output
        cleaned_reply = guardrails.clean_output(final_ans)
        
        # NUCLEAR CLEANUP
        cleaned_reply = re.sub(r'(?i)\b(aam|aayi)\b[,.]*', '', cleaned_reply).strip()
        response_payload["reply"] = cleaned_reply
        
        # Award points asynchronously
        best_similarity = 0.0
        if kb_results:
             best_similarity = max((item.get("similarity", 0) for item in kb_results), default=0.0)

        reward_type = classify_for_reward(route="slm_rag", rag_similarity=best_similarity)
        asyncio.create_task(award_points(user_id, reward_type))
        
        # Store new questions for KB expansion
        if reward_type == RewardType.NEW_QUESTION:
            asyncio.create_task(store_new_question(user_id, message, best_similarity))
        
        try:
            print(f"Response Payload: {response_payload}")
        except UnicodeEncodeError:
            print(f"Response Payload sent (contains special characters)")
            
        # BACKGROUND TASK: Generate answers for follow-ups
        from modules.text_utils import extract_followup_questions
        follow_ups = extract_followup_questions(final_ans)
        if follow_ups:
            background_tasks.add_task(
                process_background_followups,
                follow_up_questions=follow_ups,
                user_id=user_id,
                user_name=user_name,
                target_lang=target_lang,
                history=history
            )
            
        return response_payload

    # ===== ROUTE 3: OPENAI_RAG (Complex medical or default, RAG + GPT-4) =====
    try:
        medical_task = asyncio.create_task(
            generate_medical_response(
                prompt=message,
                target_lang=target_lang,
                history=history,
                user_name=user_name,
            )
        )
        intent_task = asyncio.create_task(generate_intent_label(message, target_lang=target_lang))
        (final_ans, _kb), intent_label = await asyncio.gather(medical_task, intent_task)

        final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate medical response: {e}")

    background_tasks.add_task(_safe_save_sakhi_message, user_id, final_ans, target_lang)

    # Extract infographic_url and youtube_link if available in kb_results
    infographic_url = None
    youtube_link = None

    if _kb:
        for item in _kb:
            metadata = item.get("metadata") or {}
            if metadata.get("infographic_url"):
                infographic_url = metadata["infographic_url"]
            if metadata.get("youtube_link"):
                youtube_link = metadata["youtube_link"]
                
            if item.get("source_type") == "FAQ":
                if item.get("infographic_url"):
                    infographic_url = item["infographic_url"]
                if item.get("youtube_link"):
                    youtube_link = item["youtube_link"]
            if infographic_url or youtube_link:
                break

    response_payload = {
        "reply": final_ans, 
        "mode": "medical", 
        "language": target_lang,
        "youtube_link": youtube_link,
        "infographic_url": infographic_url,
        "route": "openai_rag",
        "intent": intent_label
    }
    
    # Light cleanup of output
    response_payload["reply"] = guardrails.clean_output(final_ans)
    
    best_similarity = 0.0
    if _kb:
        best_similarity = max((item.get("similarity", item.get("_fusion_score", 0)) for item in _kb), default=0.0)

    reward_type = classify_for_reward(route="openai_rag", rag_similarity=best_similarity)
    asyncio.create_task(award_points(user_id, reward_type))
    if reward_type == RewardType.NEW_QUESTION:
        asyncio.create_task(store_new_question(user_id, message, best_similarity))
    
    # Safe logging to avoid Unicode errors on Windows console
    try:
        print(f"Response Payload: {response_payload}")
    except UnicodeEncodeError:
        print(f"Response Payload sent (contains special characters)")
        
    # BACKGROUND TASK: Generate answers for follow-ups
    from modules.text_utils import extract_followup_questions
    follow_ups = extract_followup_questions(final_ans)
    if follow_ups:
        background_tasks.add_task(
            process_background_followups,
            follow_up_questions=follow_ups,
            user_id=user_id,
            user_name=user_name,
            target_lang=target_lang,
            history=history
        )
        
    return response_payload


@app.post("/sakhi/chat")
async def sakhi_chat(req: ChatRequest, background_tasks: BackgroundTasks):
    # 1. Resolve or Create User
    user = None
    if req.user_id:
        user = await get_user_profile(req.user_id)
    elif req.phone_number:
        user = await get_user_by_phone(req.phone_number)

    # If new user (by phone), create them
    if not user:
        if req.phone_number:
            try:
                user = await create_partial_user(req.phone_number)
                user_id = user.get("user_id")
                msg = req.message.strip()
                
                # Check if this first message is a question/query
                if is_onboarding_input_invalid(msg):
                    await update_user_context(user_id, {"initial_question": msg})
                    return {
                        "reply": NAME_ONBOARDING_PROMPT,
                        "mode": "onboarding",
                        "intent": "The intent is to onboarding the user",
                        "language": "en",
                        "youtube_link": None,
                        "infographic_url": None,
                        "route": "onboarding"
                    }
                if False:
                    return {
                        "reply": "Welcome to Sakhi! I'm here to support you on your health journey. ❤️ \n Let's get started! What should I call you? (Please type just your name, e.g., Deepthi)",
                        "mode": "onboarding",
                        "intent": "The intent is to onboarding the user",
                        "language": "en",
                        "youtube_link": None,
                        "infographic_url": None,
                        "route": "onboarding"
                    }
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to register user: {e}")
        else:
             raise HTTPException(status_code=400, detail="user_id or phone_number is required")

    user_id = user.get("user_id")

    # 2. Check onboarding status
    current_name = user.get("name")
    current_gender = True
    current_location = True

    print(f"DEBUG: User={user_id}, Name={current_name}")

    msg = req.message.strip()

    # Intercept queries/questions sent during onboarding
    if not current_name or not current_gender or not current_location:
        if is_onboarding_input_invalid(msg):
            await update_user_context(user_id, {"initial_question": msg})
            if not current_name:
                return {
                    "reply": NAME_ONBOARDING_PROMPT,
                    "mode": "onboarding",
                    "intent": "The intent is to ask for name",
                    "language": "en",
                    "youtube_link": None,
                    "infographic_url": None,
                    "route": "onboarding"
                }
            elif not current_gender:
                return {
                    "reply": f"Yeah, I will answer it but first of all I need to know some details regarding about you. Can you let me know your gender ? (Please reply with 'Male' or 'Female')",
                    "mode": "onboarding",
                    "intent": "The intent is to ask for gender",
                    "language": "en",
                    "youtube_link": None,
                    "infographic_url": None,
                    "route": "onboarding"
                }
            elif not current_location:
                return {
                    "reply": f"Yeah, I will answer it but first of all I need to know some details regarding about you. And finally, what's your location (City/Town)? (e.g., Vizag)",
                    "mode": "onboarding",
                    "intent": "The intent is to ask for location",
                    "language": "en",
                    "youtube_link": None,
                    "infographic_url": None,
                    "route": "onboarding"
                }

    # STATE 1: WAITING FOR NAME (User sent Name)
    if not current_name:
        # Store REAL name in profile (Register Table)
        extracted_name = await extract_name_from_onboarding(msg)
        if extracted_name:
            await update_user_profile(user_id, {"name": extracted_name})
            context = await get_user_context(user_id)
            initial_question = context.get("initial_question")

            if initial_question:
                await update_user_context(user_id, {"initial_question": None})
                asyncio.create_task(
                    _push_initial_question_reply(
                        user_id,
                        initial_question,
                        req.language,
                    )
                )

            return {
                "reply": ONBOARDING_COMPLETE_REPLY,
                "mode": "onboarding_complete",
                "image": "Sakhi_intro.png",
                "intent": "The intent is to complete the onboarding",
                "language": "en",
                "youtube_link": None,
                "infographic_url": None,
                "route": "onboarding"
            }
        else:
            # Store MASKED name in conversation history (Con Table)
            sec_manager = get_security_manager()
            mask_name_async = getattr(sec_manager, "mask_name_direct_async", None)
            if asyncio.iscoroutinefunction(mask_name_async):
                masked_msg = await mask_name_async(msg, user_id)
            else:
                masked_msg = sec_manager.mask_name_direct(msg, user_id)
            await save_user_message(user_id, masked_msg, req.language)
            
            return {
                "reply": NAME_ONBOARDING_PROMPT,
                "mode": "onboarding",
                "intent": "The intent is to ask for name again",
                "language": "en",
                "youtube_link": None,
                "infographic_url": None,
                "route": "onboarding"
            }

    # STATE 2: WAITING FOR GENDER (User sent Gender)
    elif not current_gender:
        gender_val = await extract_gender_from_onboarding(msg)
        if gender_val:
            await update_user_profile(user_id, {"gender": gender_val})
            return {
                "reply": "Got it. And finally, what's your location (City/Town)? (e.g., Vizag)",
                "mode": "onboarding",
                "intent": "The intent is to ask for location",
                "language": "en",
                "youtube_link": None,
                "infographic_url": None,
                "route": "onboarding"
            }
        else:
            return {
                "reply": f"Can you let me know your gender, {current_name}? (Please reply with 'Male' or 'Female')",
                "mode": "onboarding",
                "intent": "The intent is to ask for gender again",
                "language": "en",
                "youtube_link": None,
                "infographic_url": None,
                "route": "onboarding"
            }

    # STATE 3: WAITING FOR LOCATION (User sent Location)
    elif not current_location:
        extracted_location = await extract_location_from_onboarding(msg)
        if extracted_location:
            # Update both keys to be safe
            await update_user_profile(user_id, {"location": extracted_location}) 
            
            # Fetch user context to check for initial_question
            context = await get_user_context(user_id)
            initial_question = context.get("initial_question")
            
            if initial_question:
                # Clear initial_question from context
                await update_user_context(user_id, {"initial_question": None})
                
                # Fetch updated user profile to ensure we pass correct details
                updated_user = await get_user_profile(user_id)
                
                # Process the initial question through normal flow!
                response = await process_normal_chat_flow(user_id, initial_question, req.language, updated_user, background_tasks)
                
                # Prepend "You are all setup.\n\n"
                response["reply"] = f"You are all setup.\n\n{response['reply']}"
                response["mode"] = "onboarding_complete"
                return response
            else:
                long_intro = (
                    "Thank you! Your profile is all set.\n"
                    "Welcome to JanmaSethu. I know that the journey to parenthood is filled with ups and downs, endless questions, and moments where you just need someone to listen.\n\n"
                    "That is why I am here.\n\n"
                    "I am Sakhi, and I want you to think of me not just as a tool, but as your trusted companion. I am your judgment-free friend, here to hold your hand through it all—from pre-parenthood to pregnancy and beyond.\n\n"
                    "How can I help you today?\n\n"
                    "💛 I am a Safe Space: Pour your heart out, ask me the \"silly\" questions, or just vent. I am here to listen without judgment.\n\n"
                    "👩‍⚕️ I offer Doctor-Approved Trust: While I speak to you like a friend, my wisdom comes from validated medical professionals, so you can trust the guidance I give.\n\n"
                    "🧠 I bring Visual Clarity: Confused by medical terms? I use simple infographics to make complex topics clear and easy to understand.\n\n"
                    "My goal is to restore your faith and give you strength when you need it most. I am ready to listen whenever you are ready to talk.\n\n"
                )
                
                return {
                    "reply": long_intro,
                    "mode": "onboarding_complete",
                    "image": "Sakhi_intro.png",
                    "intent": "The intent is to complete the onboarding",
                    "language": "en",
                    "youtube_link": None,
                    "infographic_url": None,
                    "route": "onboarding"
                }
        else:
            return {
                "reply": f"Got it, {current_name}. And what's your location (City/Town)? (e.g., Vizag)",
                "mode": "onboarding",
                "intent": "The intent is to ask for location again",
                "language": "en",
                "youtube_link": None,
                "infographic_url": None,
                "route": "onboarding"
            }

    # 2.0 Check /rewards command
    if msg.lower() == "/rewards":
        total = await get_user_rewards(user_id)
        return {
            "reply": f"🏆 You have earned {total} reward points! Keep asking questions to earn more.",
            "mode": "rewards",
            "intent": "The intent is to show rewards"
        }

    # 2.1 Check Lead Feature Flow (/newlead or in-progress)
    try:
        # Check separate state table, do NOT rely on user['context']
        chat_state = await _get_chat_state(user_id)
        if chat_state is None:
             chat_state = {}
        
        # Check if user triggered new lead OR is currently in a lead flow step
        if msg.lower() == "/newlead" or (chat_state.get("lead_flow") and chat_state["lead_flow"].get("step")):
             return await handle_lead_flow(user_id, msg, user)
    except Exception as e:
        print(f"❌ ERROR in Lead Flow: {e}")
        # Improve error visibility - likely DB schema missing
        if "sakhi_chat_states" in str(e):
             print("⚠️ HINT: Did you run setup_leads_strict.sql? The 'sakhi_chat_states' table might be missing.")
        pass

    # 2.2 Normal Chat Flow
    return await process_normal_chat_flow(user_id, msg, req.language, user, background_tasks)


@app.post("/user/answers")
async def save_user_answers(req: UserAnswersRequest):
    if not req.user_id:
        raise HTTPException(status_code=400, detail="user_id is required")
    if not req.answers:
        raise HTTPException(status_code=400, detail="answers cannot be empty")

    for ans in req.answers:
        if not ans.question_key:
            raise HTTPException(status_code=400, detail="question_key is required for each answer")
        if not ans.selected_options:
            raise HTTPException(status_code=400, detail="selected_options must be non-empty for each answer")

    try:
        saved_count, _ = await save_bulk_answers(
            user_id=req.user_id,
            answers=[a.dict() for a in req.answers],
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return {"status": "success", "saved": saved_count}


@app.post("/user/relation")
async def set_user_relation(req: UpdateRelationRequest):
    if not req.user_id or not req.relation:
        raise HTTPException(status_code=400, detail="user_id and relation are required")

    try:
        await update_relation(req.user_id, req.relation)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return {"status": "success"}


@app.post("/user/preferred-language")
async def set_user_preferred_language(req: UpdatePreferredLanguageRequest):
    if not req.user_id or not req.preferred_language:
        raise HTTPException(status_code=400, detail="user_id and preferred_language are required")

    try:
        await update_preferred_language(req.user_id, req.preferred_language)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return {"status": "success"}
