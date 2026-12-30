import logging
logger = logging.getLogger(__name__)
import asyncio
import re
import httpx
import os
from fastapi import BackgroundTasks, HTTPException
from datetime import datetime

from modules.conversation import save_user_message, save_sakhi_message, get_last_messages
from modules.user_profile import get_user_profile, update_user_context, get_user_context
from modules.guardrails import get_guardrails
from modules.detect_lang import detect_language
from modules.response_builder import (
    classify_message,
    contains_devanagari_unicode,
    contains_telugu_unicode,
    force_rewrite_to_english,
    force_rewrite_to_hindi,
    force_rewrite_to_hinglish,
    force_rewrite_to_telugu,
    force_rewrite_to_tinglish,
    generate_intent_label,
    generate_medical_response,
    generate_smalltalk_response,
    has_heavy_bookish_telugu,
    is_mostly_english,
    process_background_followups,
)
from modules.user_rewards import award_points, store_new_question, classify_for_reward, RewardType
from modules.text_utils import extract_followup_questions
from modules.masking_service import MaskingService

# We initialize guardrails here instead of passing it around, similar to what main.py did.
guardrails = get_guardrails()

async def _safe_save_user_message(user_id: str, message: str, language: str) -> None:
    try:
        save_user_message(user_id, message, language)
    except Exception as e:
        logger.error(f"Failed to save user message in background: {e}")

async def _safe_save_sakhi_message(user_id: str, message: str, language: str) -> None:
    try:
        save_sakhi_message(user_id, message, language)
    except Exception as e:
        logger.error(f"Failed to save Sakhi message in background: {e}")

async def _push_initial_question_reply(
    user_id: str,
    initial_question: str,
    language: str,
) -> None:
    callback_url = os.getenv("MIDDLEWARE_CALLBACK_URL")
    if not callback_url:
        logger.info("Initial buffered question replay skipped: MIDDLEWARE_CALLBACK_URL is not set")
        return

    try:
        logger.info(f"Initial buffered question replay scheduled for user {user_id}")
        await asyncio.sleep(2.0)

        user = await get_user_profile(user_id)
        if not user:
            logger.info(f"Initial buffered question replay skipped: user {user_id} not found")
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
            logger.info(f"Pushing initial buffered question reply to {callback_url} for user {user_id}")
            resp = await client.post(callback_url, json=final_payload)
            resp.raise_for_status()
            logger.info(f"Initial buffered question reply delivered successfully (Status: {resp.status_code})")
    except Exception as e:
        logger.error(f"Failed to process initial buffered question: {e}")


async def _finalize_visible_reply(user_id: str, text: str, fallback_name: str | None = None) -> str:
    """
    Convert any leaked masking tokens back to user-visible text before responding.
    """
    final_text = text

    safe_name = fallback_name.strip() if fallback_name and fallback_name.strip() else None
    if safe_name:
        final_text = re.sub(r"\{\{\s*PERSON_[a-zA-Z0-9]+\s*\}\}", safe_name, final_text)

    # Last-mile safety: no masking token should be visible to the user.
    final_text = re.sub(r"<\s*[A-Z]+_[a-zA-Z0-9]+\s*>", "", final_text)
    final_text = re.sub(r"\s+([,!.?])", r"\1", final_text)
    final_text = re.sub(r"[ \t]{2,}", " ", final_text)
    final_text = re.sub(r"\n{3,}", "\n\n", final_text)
    return final_text.strip()


def _resolve_target_language(requested_language: str | None, detected_lang: str | None) -> str:
    """Resolve response language honoring explicit UI selection while preserving auto-detection."""
    req = (requested_language or "").strip().lower()
    det = (detected_lang or "").strip().lower()

    if req in ("te", "telugu"):
        return "Tinglish" if det == "tinglish" else "Telugu"
    if req in ("hi", "hindi"):
        return "Hinglish" if det == "hinglish" else "Hindi"
    if req == "tinglish":
        return "Tinglish"
    if req == "hinglish":
        return "Hinglish"

    if det == "tinglish":
        return "Tinglish"
    if det == "hinglish":
        return "Hinglish"
    if det in ("telugu", "te"):
        return "Telugu"
    if det in ("hindi", "hi"):
        return "Hindi"
    return "English"


_GENERIC_MEDIA_WORDS = {
    "pregnancy", "pregnant", "fertility", "infertility", "baby", "babies", "child",
    "doctor", "doctors", "normal", "safe", "safety", "good", "best", "common",
    "during", "before", "after", "when", "what", "why", "how", "can", "does",
    "will", "should", "could", "would", "take", "make", "time", "day", "days",
    "month", "months", "week", "weeks", "year", "years", "level", "levels",
    "help", "affect", "cause", "causes", "tips", "important", "routine",
    "chance", "chances", "couple", "couples", "women", "woman", "men", "man",
    "people", "need", "want", "get", "getting", "trying", "have", "has",
    "usually", "really", "actually", "medical", "social", "general", "guide",
    "understanding", "about", "with", "from", "your", "that", "this", "there",
    "much", "many", "amount", "daily", "feel", "feeling", "every", "very",
    "first", "second", "third", "also", "more", "most", "some", "into", "over",
}


def _is_strong_faq_media_match(query_text: str, item: dict) -> bool:
    """
    Only attach a curated FAQ infographic / video when the FAQ genuinely matches
    the user's specific topic — never on a loose word like 'pregnancy' alone.
    """
    score = float(item.get("similarity") or item.get("_fusion_score") or 0.0)
    if score < 0.62:
        return False

    q_tokens = set(re.findall(r"[a-z0-9]{3,}", (query_text or "").lower())) - _GENERIC_MEDIA_WORDS
    faq_text = f"{item.get('question') or ''} {(item.get('metadata') or {}).get('question') or ''}"
    faq_tokens = set(re.findall(r"[a-z0-9]{3,}", faq_text.lower())) - _GENERIC_MEDIA_WORDS

    if not faq_tokens or not q_tokens:
        return score >= 0.78

    overlap = q_tokens & faq_tokens
    if not overlap:
        return False

    # Require at least 1 specific keyword match AND decent coverage for multi-word FAQ topics
    return len(overlap) >= 1 and (len(overlap) / len(faq_tokens) >= 0.34 or score >= 0.75)


async def process_normal_chat_flow(
    user_id: str,
    message: str,
    language: str,
    user: dict,
    background_tasks: BackgroundTasks,
    injected_context: str | None = None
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
    history = get_last_messages(user_id, limit=5)
    
    # Initialize MaskingService per request
    masker = MaskingService()
    masked_message = masker.mask(message)
    
    # Mask history
    masked_history = []
    for h in history:
        mh = h.copy()
        if "content" in mh:
            mh["content"] = masker.mask(mh["content"])
        masked_history.append(mh)

    try:
        classification = await classify_message(masked_message, masked_history)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed during initial processing: {e}")

    detected_lang = classification.get("language", "en").lower()
    signal = classification.get("signal", "NO")
    specialty = classification.get("specialty", "General")
    english_query = (classification.get("english_query") or "").strip() or None

    target_lang = _resolve_target_language(language, detected_lang)


    # Fetch user name for personalization
    real_name = user.get("name")
    user_name = real_name.strip() if real_name and real_name.strip() else None

    logger.info(f"DEBUG: Final user_name passed to LLM: '{user_name}'")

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
            elif target_lang == "Hindi":
                reply_text = f"आपके नज़दीकी अस्पताल यहाँ हैं: {map_url}"
            elif target_lang == "Hinglish":
                reply_text = f"Aapke paas ke hospitals yahan hain: {map_url}"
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
            elif target_lang == "Hindi":
                reply_text = "कृपया अपना 6 अंकों का पिनकोड साझा करें, ताकि मैं आपके नज़दीकी अस्पताल खोज सकूँ।"
            elif target_lang == "Hinglish":
                reply_text = "Please apna 6-digit pincode share karein, taaki main aapke paas ke hospitals dhoondh sakoon."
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
                    prompt=masked_message,
                    target_lang=target_lang,
                    user_name=user_name,
                    history=masked_history,
                    injected_context=injected_context
                )
            )
            intent_task = asyncio.create_task(generate_intent_label(masked_message, target_lang=target_lang))
            final_ans, intent_label = await asyncio.gather(smalltalk_task, intent_task)
            
            final_ans = masker.unmask(final_ans)

            final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)

            # HARD ENFORCEMENT: Tinglish / Hinglish / Colloquial Telugu check for SLM
            t_lang_low = target_lang.lower()
            if t_lang_low == "tinglish":
                 if contains_telugu_unicode(final_ans) or is_mostly_english(final_ans):
                     logger.error("⚠️ SLM Validation Failure. Forcing Tinglish Rewrite.")
                     final_ans = await force_rewrite_to_tinglish(final_ans, user_name=real_name)
                     final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
            elif t_lang_low == "hinglish":
                 if contains_devanagari_unicode(final_ans) or is_mostly_english(final_ans):
                     logger.error("⚠️ SLM Validation Failure. Forcing Hinglish Rewrite.")
                     final_ans = await force_rewrite_to_hinglish(final_ans, user_name=real_name)
                     final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
            elif t_lang_low == "telugu":
                 if not contains_telugu_unicode(final_ans) or has_heavy_bookish_telugu(final_ans):
                     logger.error("⚠️ SLM Validation Failure. Forcing Colloquial Telugu Rewrite.")
                     final_ans = await force_rewrite_to_telugu(final_ans, user_name=real_name)
                     final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
            elif t_lang_low == "hindi":
                 if not contains_devanagari_unicode(final_ans):
                     logger.error("⚠️ SLM Validation Failure. Forcing Devanagari Hindi Rewrite.")
                     final_ans = await force_rewrite_to_hindi(final_ans, user_name=real_name)
                     final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
            elif t_lang_low == "english":
                 if contains_telugu_unicode(final_ans) or contains_devanagari_unicode(final_ans) or detect_language(final_ans) in ("hinglish", "tinglish"):
                     logger.error("⚠️ SLM Validation Failure. Forcing English Rewrite.")
                     final_ans = await force_rewrite_to_english(final_ans, user_name=real_name)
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

    # ===== ROUTE 3: OPENAI_RAG (Complex medical or default, RAG + GPT-4) =====
    try:
        medical_task = asyncio.create_task(
            generate_medical_response(
                prompt=masked_message,
                target_lang=target_lang,
                history=masked_history,
                user_name=user_name,
                injected_context=injected_context,
                search_query=english_query,
            )
        )
        intent_task = asyncio.create_task(generate_intent_label(masked_message, target_lang=target_lang))
        (final_ans, _kb), intent_label = await asyncio.gather(medical_task, intent_task)
        
        final_ans = masker.unmask(final_ans)

        final_ans = await _finalize_visible_reply(user_id, final_ans, fallback_name=real_name)
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate medical response: {e}")

    background_tasks.add_task(_safe_save_sakhi_message, user_id, final_ans, target_lang)

    # Extract infographic_url and youtube_link ONLY if the KB/FAQ match is strongly relevant
    infographic_url = None
    youtube_link = None
    relevance_query = f"{english_query or ''} {message or ''}".strip()

    if _kb:
        for item in _kb:
            if not _is_strong_faq_media_match(relevance_query, item):
                continue
            metadata = item.get("metadata") or {}
            if not infographic_url and metadata.get("infographic_url"):
                infographic_url = metadata["infographic_url"]
            if not youtube_link and metadata.get("youtube_link"):
                youtube_link = metadata["youtube_link"]

            if item.get("source_type") == "FAQ":
                if not infographic_url and item.get("infographic_url"):
                    infographic_url = item["infographic_url"]
                if not youtube_link and item.get("youtube_link"):
                    youtube_link = item["youtube_link"]
            if infographic_url or youtube_link:
                break

    # If no strongly relevant Sakhi FAQ infographic exists, build a free Visual Summary Card
    # via Gemini Flash-Lite (with instant zero-API local fallback). Optional paid image mode
    # activates only if GEMINI_IMAGE_MODE=paid is explicitly set in .env.
    infographic_source = "faq" if infographic_url else None
    summary_card = None
    cleaned_answer = guardrails.clean_output(final_ans)
    if not infographic_url:
        try:
            from services.infographic_generator import (
                generate_infographic_for_answer,
                generate_summary_card_for_answer,
            )
            generated_url = await generate_infographic_for_answer(
                question=message,
                answer=cleaned_answer,
                language=target_lang,
            )
            if generated_url:
                infographic_url = generated_url
                infographic_source = "gemini_paid_image"
            else:
                summary_card = await generate_summary_card_for_answer(
                    question=message,
                    answer=cleaned_answer,
                    language=target_lang,
                )
                if summary_card:
                    infographic_source = summary_card.get("source")
        except Exception as img_err:
            logger.warning(f"Infographic/summary card skipped: {img_err}")

    response_payload = {
        "reply": final_ans, 
        "mode": "medical", 
        "language": target_lang,
        "youtube_link": youtube_link,
        "infographic_url": infographic_url,
        "summary_card": summary_card,
        "infographic_source": infographic_source,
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
        logger.info(f"Response Payload: {response_payload}")
    except UnicodeEncodeError:
        logger.info(f"Response Payload sent (contains special characters)")
        
    # BACKGROUND TASK: Generate answers for follow-ups
    follow_ups = extract_followup_questions(final_ans)
    if follow_ups:
        background_tasks.add_task(
            process_background_followups,
            follow_up_questions=follow_ups,
            user_id=user_id,
            user_name=user_name,
            target_lang=target_lang,
            history=masked_history
        )
        
    return response_payload
