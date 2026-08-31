import logging
logger = logging.getLogger(__name__)
import uuid
import json
import asyncio
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse

from models.schemas import ChatRequest
from services.onboarding_service import (
    is_onboarding_input_invalid,
    extract_name_from_onboarding,
    extract_gender_from_onboarding,
    extract_location_from_onboarding,
    NAME_ONBOARDING_PROMPT,
    ONBOARDING_COMPLETE_REPLY
)
from services.chat_flow_service import _push_initial_question_reply, process_normal_chat_flow
from modules.user_profile import (
    get_user_profile,
    get_user_by_phone,
    create_partial_user,
    update_user_context,
    get_user_context,
    update_user_profile
)
from services.routing_engine import get_routing_context
from services.post_care_service import evaluate_hard_stop
from modules.conversation import save_user_message
from modules.user_rewards import get_user_rewards
from modules.lead_manager import handle_lead_flow, _get_chat_state
from services.escalation_service import record_escalation

router = APIRouter(prefix="/sakhi/chat", tags=["chat"])

@router.post("")
async def sakhi_chat(req: ChatRequest, background_tasks: BackgroundTasks, request: Request):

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
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to register user: {e}")
        else:
             raise HTTPException(status_code=400, detail="user_id or phone_number is required")

    user_id = user.get("user_id")

    # 2. Check onboarding status
    current_name = user.get("name")
    current_gender = True
    current_location = True

    logger.info(f"DEBUG: User={user_id}, Name={current_name}")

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
            # Store message in conversation history (it will be encrypted by save_user_message)
            masked_msg = msg
            save_user_message(user_id, masked_msg, req.language)
            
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
                routing_ctx = await get_routing_context(req.phone_number or "", initial_question)
                
                # If routing engine handled it completely (Post-Care)
                if routing_ctx.get("reply"):
                    response = routing_ctx
                else:
                    injected_context = routing_ctx.get("injected_context")
                    response = await process_normal_chat_flow(
                        user_id, 
                        initial_question, 
                        req.language, 
                        updated_user, 
                        background_tasks,
                        injected_context=injected_context
                    )
                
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

    # 2.2 Normal Chat Flow (Execute Directly without Redis/ARQ)
    try:
        routing_ctx = await get_routing_context(req.phone_number or "", msg)
        
        # If the routing engine handled the post-care flow entirely, it returns a reply
        if routing_ctx.get("reply"):
            if routing_ctx.get("mode") == "escalation":
                background_tasks.add_task(record_escalation, user_id, req.phone_number or "", routing_ctx.get("mode"), routing_ctx.get("intent", ""), routing_ctx.get("reply", ""))
            return routing_ctx
            
        injected_context = routing_ctx.get("injected_context")
        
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
