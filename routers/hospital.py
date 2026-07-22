from fastapi import APIRouter
from services.places_service import find_nearby_hospitals, get_hospital_details
from services.hospital_message_builder import build_hospital_list_message, build_hospital_detail_card

router = APIRouter(prefix="/api", tags=["hospital"])

@router.get("/hospitals")
async def api_get_hospitals(zipcode: str):
    hospitals = await find_nearby_hospitals(zipcode, specialty="General", radius_meters=10000)
    list_message = build_hospital_list_message(hospitals, zipcode)
    return {"message": list_message}

@router.get("/hospital_details")
async def api_get_hospital_details(place_id: str):
    hospital_details = await get_hospital_details(place_id)
    detail_card = build_hospital_detail_card(hospital_details)
    return {"message": detail_card}

from pydantic import BaseModel
from services import hospital_backend_client as hb_client
from services import workflow_session_store as session_store
from services.hospital_workflow_message_builder import (
    build_doctor_selection_list, build_date_selection_buttons,
    build_slot_selection_list, build_booking_confirmation,
    build_slot_conflict_message, build_registration_prompt,
    build_session_expired_message, build_cancel_confirmation
)

class WorkflowRequest(BaseModel):
    phone: str
    reply_id: str = ""
    text: str = ""

@router.post("/workflow_step")
async def api_workflow_step(req: WorkflowRequest):
    phone = req.phone
    reply_id = req.reply_id
    text = req.text
    
    if reply_id.startswith("book_appt_"):
        place_id = reply_id.replace("book_appt_", "")
        session_store.create_session(phone, "appointment", place_id)
        result = await hb_client.run_workflow_step(phone, "appointment", "START", {}, "")
        doctors = result.get("data", {}).get("doctors", [])
        return {"handled": True, "message": build_doctor_selection_list(doctors)}
        
    if reply_id.startswith("wf_") or session_store.has_active_session(phone):
        session = session_store.get_session(phone)
        if not session:
            return {"handled": True, "message": build_session_expired_message()}
            
        if text and text.strip().lower() in ("cancel", "stop"):
            session_store.clear_session(phone)
            return {"handled": True, "message": build_cancel_confirmation()}
            
        reg_step = session.get("regStep")
        if reg_step:
            reg_data = session.get("regData", {})
            if reg_step == "FIRST_NAME":
                reg_data["firstName"] = text.strip()
                session_store.update_session(phone, regStep="LAST_NAME", regData=reg_data)
                return {"handled": True, "message": build_registration_prompt("LAST_NAME", text.strip())}
            elif reg_step == "LAST_NAME":
                reg_data["lastName"] = None if text.strip().lower() == "skip" else text.strip()
                session_store.update_session(phone, regStep="DOB", regData=reg_data)
                return {"handled": True, "message": build_registration_prompt("DOB")}
            elif reg_step == "DOB":
                dob_input = text.strip()
                dob_iso = None
                if dob_input.lower() != "skip":
                    try:
                        from datetime import datetime
                        dob_iso = datetime.strptime(dob_input, "%d/%m/%Y").strftime("%Y-%m-%d")
                    except ValueError:
                        return {"handled": True, "message": {"type": "text", "text": {"body": "❌ Invalid format. Please use DD/MM/YYYY or type *skip*."}}}
                try:
                    await hb_client.register_patient(phone, reg_data.get("firstName"), reg_data.get("lastName"), dob_iso)
                except Exception as e:
                    session_store.clear_session(phone)
                    return {"handled": True, "message": {"type": "text", "text": {"body": "Sorry, we couldn't register your details. Please try again."}}}
                
                session_store.update_session(phone, regStep=None, step="CONFIRM_BOOKING")
                slot = session.get("collectedData", {}).get("slot") or reply_id.replace("wf_slot_", "")
                result = await hb_client.run_workflow_step(phone, session["workflow"], "CONFIRM_BOOKING", session["collectedData"], slot)
                return await _build_workflow_response(result, session, phone)
                
        if reply_id.startswith("wf_doctor_"):
            doc_id = reply_id.replace("wf_doctor_", "")
            result = await hb_client.run_workflow_step(phone, session["workflow"], "SELECT_DOCTOR", session["collectedData"], doc_id)
            session_store.update_session(phone, step="SELECT_SLOT", collectedData={**session["collectedData"], "doctorId": doc_id})
        elif reply_id.startswith("wf_date_"):
            date_val = reply_id.replace("wf_date_", "")
            result = await hb_client.run_workflow_step(phone, session["workflow"], "SELECT_SLOT", session["collectedData"], date_val)
            session_store.update_session(phone, step="CONFIRM_BOOKING", collectedData={**session["collectedData"], "date": date_val})
        elif reply_id.startswith("wf_slot_"):
            slot_val = reply_id.replace("wf_slot_", "")
            session_store.update_session(phone, collectedData={**session["collectedData"], "slot": slot_val})
            patient_exists = await hb_client.check_patient_exists(phone)
            if not patient_exists:
                session_store.update_session(phone, regStep="FIRST_NAME")
                return {"handled": True, "message": build_registration_prompt("FIRST_NAME")}
            result = await hb_client.run_workflow_step(phone, session["workflow"], "CONFIRM_BOOKING", session["collectedData"], slot_val)
        else:
            return {"handled": False}
            
        return await _build_workflow_response(result, session, phone)
        
    return {"handled": False}

async def _build_workflow_response(result: dict, session: dict, phone: str) -> dict:
    status = result.get("status")
    data = result.get("data", {})
    next_step = result.get("nextStep")
    
    if status == "success":
        session_store.clear_session(phone)
        return {"handled": True, "message": build_booking_confirmation(data)}
        
    msg = {"type": "text", "text": {"body": "Processing..."}}
    if data.get("status") == "select_doctor":
        msg = build_doctor_selection_list(data.get("doctors", []))
    elif data.get("status") == "select_date":
        msg = build_date_selection_buttons(data.get("dates", []))
    elif data.get("status") == "select_slot":
        msg = build_slot_selection_list(data.get("slots", []))
    elif data.get("status") == "slot_conflict":
        msg = build_slot_conflict_message(data.get("message", "That slot is taken."), data.get("slots", []))
        
    if next_step:
        session_store.update_session(phone, step=next_step, collectedData=result.get("collectedData", {}))
        
    return {"handled": True, "message": msg}
