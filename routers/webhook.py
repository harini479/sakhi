import time
from typing import Dict, Any
from fastapi import APIRouter

from services.intent_detector import detect_medical_intent
from services.zipcode_resolver import resolve_zipcode
from services.places_service import find_nearby_hospitals, get_hospital_details
from services.hospital_message_builder import (
    build_hospital_list_message, 
    build_hospital_detail_card, 
    is_hospital_selection, 
    extract_place_id
)
from services.whatsapp_service import send_message_via_node
from services import hospital_backend_client as hb_client
from services import workflow_session_store as session_store
from services.hospital_workflow_message_builder import (
    build_doctor_selection_list, build_date_selection_buttons,
    build_slot_selection_list, build_booking_confirmation,
    build_slot_conflict_message, build_registration_prompt,
    build_session_expired_message, build_cancel_confirmation
)

router = APIRouter(prefix="/webhook", tags=["webhook"])

awaiting_pincode_users = {}

@router.post("/whatsapp_incoming")
async def whatsapp_incoming(req: Dict[str, Any]):
    """
    Webhook to receive parsed messages from the Node.js whatsapp_chatbot 
    and run intent logic, places API, etc.
    """
    global awaiting_pincode_users
        
    message_info = req.get("message_info", {})
    if not message_info:
        return {"status": "error", "message": "No message_info provided"}
        
    text = message_info.get("text", "")
    phone = message_info.get("from")
    raw = message_info.get("raw", {})
    
    # Handle hospital list tap
    if raw.get("interactive", {}).get("list_reply"):
        list_reply = raw["interactive"]["list_reply"]
        if is_hospital_selection(list_reply):
            place_id = extract_place_id(list_reply.get("id"))
            hospital_details = await get_hospital_details(place_id)
            detail_card = build_hospital_detail_card(hospital_details)
            
            # Send message back via node.js webhook
            await send_message_via_node(phone, message=detail_card)
            return {"status": "success"}

    # ── STEP: Detect "Book Appointment" button tap ──────────────────────────
    button_reply = raw.get("interactive", {}).get("button_reply", {})
    if button_reply.get("id", "").startswith("book_appt_"):
        place_id = button_reply["id"].replace("book_appt_", "")
        session_store.create_session(phone, "appointment", place_id)
        result = await hb_client.run_workflow_step(phone, "appointment", "START", {}, "")
        doctors = result.get("data", {}).get("doctors", [])
        await send_message_via_node(phone, message=build_doctor_selection_list(doctors))
        return {"status": "success"}

    # ── STEP: Route workflow interactive replies ────────────────────────────
    reply_id = (
        raw.get("interactive", {}).get("button_reply", {}).get("id", "")
        or raw.get("interactive", {}).get("list_reply", {}).get("id", "")
    )

    if reply_id.startswith("wf_") or session_store.has_active_session(phone):
        session = session_store.get_session(phone)

        # Session expired mid-flow
        if not session:
            await send_message_via_node(phone, message=build_session_expired_message())
            return {"status": "session_expired"}

        # Cancel command
        if text and text.strip().lower() in ("cancel", "stop"):
            session_store.clear_session(phone)
            await send_message_via_node(phone, message=build_cancel_confirmation())
            return {"status": "cancelled"}

        reg_step = session.get("regStep")

        # ── REGISTRATION GATE ───────────────────────────────────────────────
        if reg_step:
            reg_data = session.get("regData", {})

            if reg_step == "FIRST_NAME":
                reg_data["firstName"] = text.strip()
                session_store.update_session(phone, regStep="LAST_NAME", regData=reg_data)
                await send_message_via_node(phone, message=build_registration_prompt("LAST_NAME", text.strip()))
                return {"status": "registering"}

            elif reg_step == "LAST_NAME":
                reg_data["lastName"] = None if text.strip().lower() == "skip" else text.strip()
                session_store.update_session(phone, regStep="DOB", regData=reg_data)
                await send_message_via_node(phone, message=build_registration_prompt("DOB"))
                return {"status": "registering"}

            elif reg_step == "DOB":
                dob_input = text.strip()
                dob_iso = None
                if dob_input.lower() != "skip":
                    try:
                        from datetime import datetime
                        dob_iso = datetime.strptime(dob_input, "%d/%m/%Y").strftime("%Y-%m-%d")
                    except ValueError:
                        await send_message_via_node(phone, message={"type": "text", "text": {"body": "❌ Invalid format. Please use DD/MM/YYYY or type *skip*."}})
                        return {"status": "registering"}

                # All data collected — register patient
                try:
                    await hb_client.register_patient(
                        phone,
                        reg_data.get("firstName"),
                        reg_data.get("lastName"),
                        dob_iso
                    )
                except Exception as e:
                    await send_message_via_node(phone, message={"type": "text", "text": {"body": "Sorry, we couldn't register your details. Please try again."}})
                    session_store.clear_session(phone)
                    return {"status": "error"}

                # Registration done — proceed to CONFIRM_BOOKING
                session_store.update_session(phone, regStep=None, step="CONFIRM_BOOKING")
                slot = session.get("collectedData", {}).get("slot") or reply_id.replace("wf_slot_", "")
                result = await hb_client.run_workflow_step(
                    phone, session["workflow"], "CONFIRM_BOOKING",
                    session["collectedData"], slot
                )
                return await _handle_workflow_result(phone, result, session)

        # ── NORMAL WORKFLOW STEP ROUTING ────────────────────────────────────
        if reply_id.startswith("wf_doctor_"):
            doc_id = reply_id.replace("wf_doctor_", "")
            result = await hb_client.run_workflow_step(
                phone, session["workflow"], "SELECT_DOCTOR", session["collectedData"], doc_id
            )
            session_store.update_session(phone, step="SELECT_SLOT",
                                         collectedData={**session["collectedData"], "doctorId": doc_id})

        elif reply_id.startswith("wf_date_"):
            date_val = reply_id.replace("wf_date_", "")
            result = await hb_client.run_workflow_step(
                phone, session["workflow"], "SELECT_SLOT", session["collectedData"], date_val
            )
            session_store.update_session(phone, step="CONFIRM_BOOKING",
                                         collectedData={**session["collectedData"], "date": date_val})

        elif reply_id.startswith("wf_slot_"):
            slot_val = reply_id.replace("wf_slot_", "")
            session_store.update_session(phone, collectedData={**session["collectedData"], "slot": slot_val})

            # Check if patient is registered before confirming
            patient_exists = await hb_client.check_patient_exists(phone)
            if not patient_exists:
                session_store.update_session(phone, regStep="FIRST_NAME")
                await send_message_via_node(phone, message=build_registration_prompt("FIRST_NAME"))
                return {"status": "registration_gate"}

            result = await hb_client.run_workflow_step(
                phone, session["workflow"], "CONFIRM_BOOKING", session["collectedData"], slot_val
            )

        else:
            # Text message during active session — treat as raw input for current step
            return {"status": "continue_chat"}

        return await _handle_workflow_result(phone, result, session)

    # Intent Detection
    intent = detect_medical_intent(text)
    
    is_awaiting = False
    if phone in awaiting_pincode_users:
        if time.time() - awaiting_pincode_users[phone] < 300: # 5 mins
            is_awaiting = True
        else:
            del awaiting_pincode_users[phone]
            
    if intent["isMedical"] or is_awaiting:
        # Try to resolve zipcode
        zipcode = resolve_zipcode(text, phone)
        if zipcode:
            if phone in awaiting_pincode_users:
                del awaiting_pincode_users[phone]
                
            # Find hospitals
            hospitals = await find_nearby_hospitals(zipcode, specialty="General", radius_meters=10000)
            list_message = build_hospital_list_message(hospitals, zipcode)
            await send_message_via_node(phone, message=list_message)
            
            if not intent["isMedical"]:
                return {"status": "success"}
        elif intent["isMedical"]:
            awaiting_pincode_users[phone] = time.time()
            # Ask for zipcode
            await send_message_via_node(phone, message="I'd love to find hospitals near you! 🏥\nCould you share your area pincode?")
            return {"status": "success"}

    # Normal processing (if not medical or already handled)
    return {"status": "continue_chat"}

async def _handle_workflow_result(phone: str, result: dict, session: dict) -> dict:
    """Dispatches the Hospital_Backend response to the correct WhatsApp message."""
    status = result.get("status")
    data = result.get("data", {})
    next_step = result.get("nextStep")

    if status == "success":
        confirmation = build_booking_confirmation(data)
        await send_message_via_node(phone, message=confirmation)
        session_store.clear_session(phone)
        return {"status": "booked"}

    if data.get("status") == "select_doctor":
        msg = build_doctor_selection_list(data.get("doctors", []))
        await send_message_via_node(phone, message=msg)

    elif data.get("status") == "select_date":
        msg = build_date_selection_buttons(data.get("dates", []))
        await send_message_via_node(phone, message=msg)

    elif data.get("status") == "select_slot":
        msg = build_slot_selection_list(data.get("slots", []))
        await send_message_via_node(phone, message=msg)

    elif data.get("status") == "slot_conflict":
        msg = build_slot_conflict_message(
            data.get("message", "That slot is taken."),
            data.get("slots", [])
        )
        await send_message_via_node(phone, message=msg)

    if next_step:
        session_store.update_session(phone, step=next_step,
                                     collectedData=result.get("collectedData", {}))

    return {"status": "pending"}
