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
