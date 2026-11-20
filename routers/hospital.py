from fastapi import APIRouter
from services.places_service import find_nearby_hospitals, get_hospital_details
from services.hospital_message_builder import build_hospital_list_message, build_hospital_detail_card

router = APIRouter(prefix="/api", tags=["hospital"])

@router.get("/hospitals")
async def api_get_hospitals(zipcode: str):
    """Returns nearby hospitals formatted for WhatsApp/Chat."""
    hospitals = await find_nearby_hospitals(zipcode, specialty="General", radius_meters=10000)
    list_message = build_hospital_list_message(hospitals, zipcode)
    return {"message": list_message}

@router.get("/hospital_details")
async def api_get_hospital_details(place_id: str):
    """Returns hospital detail card with direct WhatsApp contact."""
    hospital_details = await get_hospital_details(place_id)
    detail_card = build_hospital_detail_card(hospital_details)
    return {"message": detail_card}
