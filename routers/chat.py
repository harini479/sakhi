import logging
logger = logging.getLogger(__name__)
import asyncio
from datetime import datetime, timezone
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from models.schemas import ChatRequest
from services.onboarding_service import (
    is_onboarding_input_invalid,
    extract_name_from_onboarding,
    build_clinic_selection_prompt,
    extract_clinic_selection,
    NAME_ONBOARDING_PROMPT,
    ONBOARDING_COMPLETE_REPLY,
)
from services.clinical_chat_service import process_clinical_chat
from modules.user_profile import (
    get_user_profile,
    get_user_by_phone,
    create_partial_user,
    update_user_context,
    get_user_context,
    update_user_profile,
)
from modules.clinic_registry import get_all_clinics, get_doctors_for_clinic
from modules.clinic_patient import (
    get_patient_clinics,
    get_patient_doctor,
    register_patient_to_clinic,
)
from modules.conversation import save_user_message
from services.chat_flow_service import process_normal_chat_flow
from services.routing_engine import get_routing_context, _get_patient_details
from services.post_care_service import evaluate_hard_stop
from modules.user_rewards import get_user_rewards
from modules.lead_manager import handle_lead_flow, _get_chat_state
from services.escalation_service import record_escalation


router = APIRouter(prefix="/sakhi/chat", tags=["chat"])


@router.post("")
async def sakhi_chat(req: ChatRequest, background_tasks: BackgroundTasks, request: Request):
    import json
    try:
        with open("logs/incoming_webhooks.txt", "a") as f:
            f.write(json.dumps(req.dict()) + "\n")
    except Exception as e:
        print(f"Error logging chat request: {e}")

    # =========================================================================
    # 1. RESOLVE OR ONBOARD USER
    # =========================================================================
    phone = req.phone_number
    user = None
    if req.user_id:
        user = await get_user_profile(req.user_id)
    elif phone:
        user = await get_user_by_phone(phone)

    patient = await _get_patient_details(phone) if phone else None
    patient_name = patient.get("name") if patient else None

    # If new user (by phone), create them or onboard them
    if not user:
        if phone:
            if patient and patient_name:
                user = await create_partial_user(phone)
                user_id = user.get("user_id") or user.get("id")
                await update_user_profile(user_id, {"name": patient_name})
                user["name"] = patient_name
            else:
                user = await create_partial_user(phone)
                user_id = user.get("user_id") or user.get("id")
                await update_user_context(user_id, {"onboarding_step": "name"})
                return {
                    "reply": NAME_ONBOARDING_PROMPT,
                    "mode": "onboarding",
                    "intent": "ask_name",
                    "language": "en",
                    "route": "onboarding"
                }
        else:
            raise HTTPException(status_code=400, detail="user_id or phone_number is required")

    user_id = user.get("user_id") or user.get("id")
    msg = req.message.strip()

    # 1b. Synced 30-day Coupon Access Gate (Web / Android / WhatsApp)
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
            return JSONResponse(
                status_code=402,
                content={
                    "reply": "Sakhi Chat is locked. Please scan your ASHA QR link or enter your access code to unlock 30 days of free access.",
                    "mode": "locked",
                    "code": "ACCESS_REQUIRED",
                    "intent": "access_required",
                },
            )

    user_context = await get_user_context(user_id) if user_id else {}
    current_name = user.get("name")

    # Sync existing clinic patient's name if missing
    if not current_name and patient and patient_name:
        await update_user_profile(user_id, {"name": patient_name})
        user["name"] = patient_name
        current_name = patient_name

    # If user is in onboarding step (awaiting name):
    if not current_name or (user_context and user_context.get("onboarding_step") == "name"):
        if is_onboarding_input_invalid(msg):
            await update_user_context(user_id, {"onboarding_step": "name", "initial_question": msg})
            reask_prompt = "I'd love to help you with that! 🌸 But first, what should I call you? (Please reply with just your name, e.g., Deepthi)"
            return {
                "reply": reask_prompt,
                "mode": "onboarding",
                "intent": "ask_name_again",
                "language": "en",
                "route": "onboarding"
            }

        extracted_name = await extract_name_from_onboarding(msg)
        if extracted_name:
            await update_user_profile(user_id, {"name": extracted_name})
            await update_user_context(user_id, {"onboarding_step": None})
            user["name"] = extracted_name

            if patient and patient.get("id"):
                welcome_msg = f"Nice to meet you, {extracted_name}! 🌺 Your profile is linked with your clinic records. How are you feeling today?"
            else:
                welcome_msg = f"Nice to meet you, {extracted_name}! 🌺 I am Sakhi, your companion for fertility and wellness. How can I help you today?"

            return {
                "reply": welcome_msg,
                "mode": "onboarding_complete",
                "intent": "onboarding_complete",
                "language": "en",
                "route": "onboarding"
            }
        else:
            reask_prompt = "I didn't quite catch that. Could you please share your name with me? (e.g., Deepthi)"
            return {
                "reply": reask_prompt,
                "mode": "onboarding",
                "intent": "ask_name_again",
                "language": "en",
                "route": "onboarding"
            }

    # =========================================================================
    # 2. SPECIAL COMMANDS & LEAD FLOW / TRIAGE HARD-STOP
    # =========================================================================
    if msg.lower() == "/rewards":
        total = await get_user_rewards(user_id)
        return {
            "reply": f"🏆 You have earned {total} reward points! Keep asking questions to earn more.",
            "mode": "rewards",
            "intent": "The intent is to show rewards"
        }

    try:
        chat_state = await _get_chat_state(user_id)
        if chat_state is None:
            chat_state = {}
             
        # INTERCEPT: Mid-Triage State (Hard Stop Evaluation)
        if chat_state.get("waiting_for_triage_reply"):
            triage_response = await evaluate_hard_stop(user_id, msg, chat_state)
            if triage_response.get("mode") == "escalation":
                background_tasks.add_task(record_escalation, user_id, req.phone_number or "", triage_response.get("mode"), triage_response.get("intent", ""), triage_response.get("reply", ""))
            return triage_response
        
        # Check if user triggered new lead OR is currently in a lead flow step
        if msg.lower() == "/newlead" or (chat_state.get("lead_flow") and chat_state["lead_flow"].get("step")):
            return await handle_lead_flow(user_id, msg, user)
    except Exception as e:
        logger.error(f"❌ ERROR in State/Lead Flow: {e}")
        pass

    # Prescription / lab-test / doctor-call handoff -> show live available doctors
    try:
        from services.consult_handoff import (
            build_consult_handoff_payload,
            is_prescription_or_consult_request,
        )
        if is_prescription_or_consult_request(msg):
            return await build_consult_handoff_payload(
                message=msg,
                language=req.language,
                channel="web",
            )
    except Exception as e:
        logger.error(f"❌ ERROR in Consult Handoff: {e}")

    # Explicit onboarding check ONLY IF user is actively in onboarding step
    context = await get_user_context(user_id)
    if context and context.get("onboarding_step") == "clinic_selection":
        clinics = await get_all_clinics()
        selected_clinic = extract_clinic_selection(msg, clinics)
        if selected_clinic:
            clinic_id = selected_clinic.get("id")
            clinic_name = selected_clinic.get("name", "your clinic")
            clinic_docs = await get_doctors_for_clinic(clinic_id)
            doctor_id = clinic_docs[0].get("id") if clinic_docs else None
            await register_patient_to_clinic(user_id, clinic_id, doctor_id)
            await update_user_context(user_id, {
                "onboarding_step": None,
                "available_clinics": None,
                "active_clinic_id": clinic_id,
            })
            return {
                "reply": f"You're registered at {clinic_name}! ✅\n\n{ONBOARDING_COMPLETE_REPLY}",
                "mode": "onboarding_complete",
                "intent": "onboarding_complete",
                "language": "en",
                "route": "onboarding",
            }

    # =========================================================================
    # 3. ZERO-TRUST ROUTING ENGINE (Pre-Care vs Post-Care)
    # =========================================================================
    try:
        routing_ctx = await get_routing_context(req.phone_number or "", msg)
        
        # If the routing engine handled the post-care flow entirely, it returns a reply
        if routing_ctx.get("reply"):
            if routing_ctx.get("mode") == "escalation":
                background_tasks.add_task(record_escalation, user_id, req.phone_number or "", routing_ctx.get("mode"), routing_ctx.get("intent", ""), routing_ctx.get("reply", ""))
            return routing_ctx
            
        injected_context = routing_ctx.get("injected_context")
        
        # Normal Chat Flow for Pre-Care or general Q&A
        response_payload = await process_normal_chat_flow(
            user_id, 
            msg, 
            req.language, 
            user, 
            background_tasks,
            injected_context=injected_context
        )
        if response_payload.get("mode") == "escalation":
            background_tasks.add_task(record_escalation, user_id, req.phone_number or "", response_payload.get("mode"), response_payload.get("intent", ""), response_payload.get("reply", ""))
        return response_payload
    except Exception as e:
        logger.error(f"❌ ERROR in Chat Flow: {e}")
        raise HTTPException(status_code=500, detail="Internal Server Error processing chat")
