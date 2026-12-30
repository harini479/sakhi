import re
import time
import logging
from datetime import datetime, timezone
from typing import Dict, Any
from fastapi import APIRouter, BackgroundTasks
from supabase_client import supabase_select

logger = logging.getLogger(__name__)

from modules.user_profile import (
    get_user_by_phone,
    create_partial_user,
    update_user_profile,
    get_user_context,
    update_user_context
)
from modules.lead_manager import _get_chat_state
from services.post_care_service import evaluate_hard_stop
from services.routing_engine import get_routing_context, _get_patient_details
from services.onboarding_service import (
    NAME_ONBOARDING_PROMPT,
    extract_name_from_onboarding,
    is_onboarding_input_invalid
)
from services.chat_flow_service import process_normal_chat_flow
from services.escalation_service import record_escalation
from services.zipcode_resolver import resolve_zipcode
from services.places_service import find_nearby_hospitals, get_hospital_details
from services.hospital_message_builder import (
    build_hospital_list_message, 
    build_hospital_detail_card, 
    is_hospital_selection, 
    extract_place_id
)
from services.whatsapp_service import send_message_via_node
from services.idempotency import check_and_record_message_id

router = APIRouter(prefix="/webhook", tags=["webhook"])

awaiting_pincode_users = {}

@router.post("/whatsapp_incoming")
async def whatsapp_incoming(req: Dict[str, Any], background_tasks: BackgroundTasks):
    """
    Webhook to receive parsed messages from the Node.js whatsapp_chatbot,
    deduplicate, and run hospital discovery / clinical companion flows.
    """
    global awaiting_pincode_users
        
    message_info = req.get("message_info", {})
    if not message_info:
        return {"status": "error", "message": "No message_info provided"}

    # ── STEP 0: Webhook Deduplication / Idempotency Check ───────────────────
    message_id = message_info.get("message_id") or message_info.get("id") or req.get("id")
    if message_id and check_and_record_message_id(message_id):
        logger.info(f"Duplicate WhatsApp webhook message {message_id} ignored.")
        return {"status": "duplicate_ignored"}

    text = message_info.get("text", "")
    phone = message_info.get("from")
    raw = message_info.get("raw", {})
    
    logger.info(f"Incoming WhatsApp message from {phone}: {text[:50] if text else 'Interactive Reply'}")

    # ── STEP 1: Handle Hospital List Tap (Returns Direct WhatsApp Contact) ──
    list_reply = raw.get("interactive", {}).get("list_reply")
    if list_reply and is_hospital_selection(list_reply):
        place_id = extract_place_id(list_reply.get("id"))
        hospital_details = await get_hospital_details(place_id)
        detail_card = build_hospital_detail_card(hospital_details)
        
        # Send message back via node.js webhook
        await send_message_via_node(phone, message=detail_card)
        return {"status": "success"}

    # ── STEP 2: Pincode Resolution for Active Hospital Searches ─────────────
    is_awaiting = False
    if phone in awaiting_pincode_users:
        if time.time() - awaiting_pincode_users[phone] < 300: # 5 mins
            is_awaiting = True
        else:
            del awaiting_pincode_users[phone]
            
    if is_awaiting:
        zipcode = resolve_zipcode(text, phone)
        if zipcode:
            del awaiting_pincode_users[phone]
            hospitals = await find_nearby_hospitals(zipcode, specialty="General", radius_meters=10000)
            list_message = build_hospital_list_message(hospitals, zipcode)
            await send_message_via_node(phone, message=list_message)
            return {"status": "success"}

    # ── STEP 3: Conversational Chat Flow (Sakhi Intelligence Pipeline) ──────
    if not text:
        return {"status": "continue_chat"}

    try:
        # ── 3.1. RESOLVE OR ONBOARD USER ────────────────────────────────────
        user = await get_user_by_phone(phone)
        patient = await _get_patient_details(phone)
        patient_name = patient.get("name") if patient else None

        if not user:
            # Brand new user not in sakhi_users
            if patient and patient_name:
                # Registered clinic patient: auto-link profile using clinic record
                user = await create_partial_user(phone)
                user_id = user.get("user_id") or user.get("id")
                await update_user_profile(user_id, {"name": patient_name})
                user["name"] = patient_name
            else:
                # Brand new user: trigger onboarding flow
                user = await create_partial_user(phone)
                user_id = user.get("user_id") or user.get("id")
                await update_user_context(user_id, {"onboarding_step": "name"})
                await send_message_via_node(phone, message=NAME_ONBOARDING_PROMPT)
                return {
                    "status": "onboarding",
                    "response": {
                        "reply": NAME_ONBOARDING_PROMPT,
                        "mode": "onboarding",
                        "intent": "ask_name",
                        "route": "onboarding"
                    }
                }

        user_id = user.get("user_id") or user.get("id")
        user_context = await get_user_context(user_id) if user_id else {}
        current_name = user.get("name")

        # Sync existing clinic patient's name if missing in user profile
        if not current_name and patient and patient_name:
            await update_user_profile(user_id, {"name": patient_name})
            user["name"] = patient_name
            current_name = patient_name

        # If user is in onboarding step (awaiting name):
        if not current_name or (user_context and user_context.get("onboarding_step") == "name"):
            if is_onboarding_input_invalid(text):
                await update_user_context(user_id, {"onboarding_step": "name", "initial_question": text})
                reask_prompt = "I'd love to help you with that! 🌸 But first, what should I call you? (Please reply with just your name, e.g., Deepthi)"
                await send_message_via_node(phone, message=reask_prompt)
                return {
                    "status": "onboarding",
                    "response": {
                        "reply": reask_prompt,
                        "mode": "onboarding",
                        "intent": "ask_name_again",
                        "route": "onboarding"
                    }
                }

            extracted_name = await extract_name_from_onboarding(text)
            if extracted_name:
                await update_user_profile(user_id, {"name": extracted_name})
                await update_user_context(user_id, {"onboarding_step": None})
                user["name"] = extracted_name

                if patient and patient.get("id"):
                    welcome_msg = f"Nice to meet you, {extracted_name}! 🌺 Your profile is linked with your clinic records. How are you feeling today?"
                else:
                    welcome_msg = f"Nice to meet you, {extracted_name}! 🌺 I am Sakhi, your companion for fertility and wellness. How can I help you today?"

                await send_message_via_node(phone, message=welcome_msg)
                return {
                    "status": "onboarding_complete",
                    "response": {
                        "reply": welcome_msg,
                        "mode": "onboarding_complete",
                        "intent": "onboarding_complete",
                        "route": "onboarding"
                    }
                }
            else:
                reask_prompt = "I didn't quite catch that. Could you please share your name with me? (e.g., Deepthi)"
                await send_message_via_node(phone, message=reask_prompt)
                return {
                    "status": "onboarding",
                    "response": {
                        "reply": reask_prompt,
                        "mode": "onboarding",
                        "intent": "ask_name_again",
                        "route": "onboarding"
                    }
                }

        # ── 3.1b. Synced 30-day Coupon Access Gate (Web / Android / WhatsApp) ─
        if "sakhi_access_expires_at" in user:
            raw_expiry = user.get("sakhi_access_expires_at")
            has_access = False
            if raw_expiry:
                try:
                    exp_s = str(raw_expiry).strip()
                    if exp_s.endswith("Z"):
                        exp_s = exp_s[:-1] + "+00:00"
                    exp_dt = datetime.fromisoformat(exp_s)
                    if exp_dt.tzinfo is None:
                        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                    has_access = exp_dt > datetime.now(timezone.utc)
                except Exception:
                    has_access = False

            if not has_access:
                candidate = text.strip().upper()
                if re.match(r"^(ASHA|SAKHI|JS)-[A-Z0-9-]{2,}$", candidate):
                    try:
                        rpc_res = supabase_select(
                            "",
                            rpc="redeem_coupon",
                            payload={
                                "p_code": candidate,
                                "p_user_id": str(user_id),
                                "p_phone": phone or None,
                            },
                        )
                        if isinstance(rpc_res, list) and rpc_res:
                            rpc_res = rpc_res[0]
                        if isinstance(rpc_res, dict) and rpc_res.get("ok"):
                            unlock_msg = (
                                f"Welcome! Your access code ({rpc_res.get('code')}) is activated. "
                                f"You now have {rpc_res.get('duration_days', 30)} days of full access to Sakhi "
                                f"on WhatsApp, the Android app, and JanmaSethu.com! How can I help you today?"
                            )
                            await send_message_via_node(phone, message=unlock_msg)
                            return {"status": "unlocked", "response": {"reply": unlock_msg, "mode": "unlocked"}}
                        else:
                            err_msg = (rpc_res or {}).get("message") or "Invalid or expired access code."
                            await send_message_via_node(phone, message=f"{err_msg} Please check your ASHA QR card and try again.")
                            return {"status": "locked", "response": {"reply": err_msg, "mode": "locked"}}
                    except Exception as coupon_err:
                        logger.error(f"WhatsApp coupon redeem error for {phone}: {coupon_err}")

                locked_msg = (
                    "Sakhi Chat requires an active access code. Please scan your ASHA QR code "
                    "(https://janmasethu.com/join) or reply here with your access code "
                    "to unlock 30 days of access."
                )
                await send_message_via_node(phone, message=locked_msg)
                return {
                    "status": "locked",
                    "response": {
                        "reply": locked_msg,
                        "mode": "locked",
                        "intent": "access_required",
                        "route": "coupon_gate",
                    },
                }

        # ── 3.2. Mid-Triage State Intercept (Hard Stop Evaluation) ───────────
        chat_state = await _get_chat_state(user_id) if user_id else {}
        if chat_state and chat_state.get("waiting_for_triage_reply"):
            triage_response = await evaluate_hard_stop(user_id, text, chat_state)
            triage_reply = triage_response.get("reply")
            if triage_reply:
                await send_message_via_node(phone, message=triage_reply)
            if triage_response.get("mode") == "escalation":
                background_tasks.add_task(
                    record_escalation,
                    user_id,
                    phone or "",
                    triage_response.get("mode"),
                    triage_response.get("intent", ""),
                    triage_reply or ""
                )
            return {"status": "success", "response": triage_response}

        # ── 3.2b. Prescription / Lab-Test Consult Handoff ───────────────────
        try:
            from services.consult_handoff import (
                build_consult_handoff_payload,
                is_prescription_or_consult_request,
            )
            if is_prescription_or_consult_request(text):
                handoff = await build_consult_handoff_payload(
                    message=text,
                    language="en",
                    channel="whatsapp",
                )
                await send_message_via_node(phone, message=handoff["reply"])
                return {"status": "success", "response": handoff}
        except Exception as e:
            logger.error(f"Error in WhatsApp consult handoff: {e}")

        # ── 3.3. Database-Grounded Routing Engine (Pre-Care vs Post-Care) ────
        routing_ctx = await get_routing_context(phone or "", text)
        if routing_ctx.get("reply"):
            reply = routing_ctx.get("reply")
            await send_message_via_node(phone, message=reply)
            if routing_ctx.get("mode") == "escalation":
                background_tasks.add_task(
                    record_escalation,
                    user_id,
                    phone or "",
                    routing_ctx.get("mode"),
                    routing_ctx.get("intent", ""),
                    reply or ""
                )
            return {"status": "success", "response": routing_ctx}

        # ── 3.4. Normal Chat Flow (Medical RAG / Smalltalk / Hospital) ───────
        injected_context = routing_ctx.get("injected_context")
        response_payload = await process_normal_chat_flow(
            user_id=user_id,
            message=text,
            language="en",
            user=user,
            background_tasks=background_tasks,
            injected_context=injected_context
        )

        # If hospital search asked for pincode, remember user for next message
        if response_payload.get("route") == "hospital_search" and response_payload.get("intent") == "ask pincode":
            awaiting_pincode_users[phone] = time.time()

        reply_text = response_payload.get("reply")
        if reply_text:
            await send_message_via_node(phone, message=reply_text)

        # Send media attachments if present (WhatsApp requires http/https URLs, not data: URIs)
        infographic_url = response_payload.get("infographic_url")
        if infographic_url and str(infographic_url).startswith(("http://", "https://")):
            await send_message_via_node(phone, media_url=infographic_url)
        if response_payload.get("youtube_link"):
            await send_message_via_node(phone, message=response_payload["youtube_link"])

        if response_payload.get("mode") == "escalation":
            background_tasks.add_task(
                record_escalation,
                user_id,
                phone or "",
                response_payload.get("mode"),
                response_payload.get("intent", ""),
                reply_text or ""
            )

        return {"status": "success", "response": response_payload}

    except Exception as e:
        logger.error(f"Error processing WhatsApp message for {phone}: {e}", exc_info=True)
        fallback_msg = "I'm sorry, I encountered an issue processing your message. Please try again in a moment. 🌸"
        await send_message_via_node(phone, message=fallback_msg)
        return {"status": "error", "message": str(e)}
