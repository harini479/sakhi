import logging
logger = logging.getLogger(__name__)
import os
import time
import httpx
from typing import List, Dict, Any, Optional

cache = {}
CACHE_TTL_MS = 30 * 60 * 1000

async def geocode_zipcode(zipcode: str) -> Optional[Dict[str, float]]:
    api_key = os.getenv("GOOGLE_PLACES_API_KEY")
    if not api_key:
        logger.info("GOOGLE_PLACES_API_KEY is missing.")
        return None

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={"address": zipcode, "region": "in", "key": api_key}
            )
            data = response.json()
            if data.get("status") == "OK" and data.get("results"):
                location = data["results"][0]["geometry"]["location"]
                return {"lat": location["lat"], "lng": location["lng"]}
    except Exception as e:
        logger.error(f"Geocoding API error: {e}")
    return None

async def find_nearby_hospitals(zipcode: str, specialty: str = "General", radius_meters: int = 10000) -> List[Dict[str, Any]]:
    if not zipcode:
        return []

    cache_key = f"{zipcode}_{specialty}"
    cached = cache.get(cache_key)
    if cached and (time.time() * 1000 - cached["timestamp"] < CACHE_TTL_MS):
        return cached["data"]

    api_key = os.getenv("GOOGLE_PLACES_API_KEY")
    if not api_key:
        return []

    location = await geocode_zipcode(zipcode)
    if not location:
        return []

    query = f"{specialty} hospitals near {zipcode}" if specialty and specialty.lower() != "general" else f"hospitals near {zipcode}"
    
    request_body = {
        "textQuery": query,
        "maxResultCount": 10,
        "locationBias": {
            "circle": {
                "center": {
                    "latitude": location["lat"],
                    "longitude": location["lng"]
                },
                "radius": float(os.getenv("HOSPITAL_SEARCH_RADIUS_METERS", radius_meters))
            }
        }
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://places.googleapis.com/v1/places:searchText",
                json=request_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,places.location,places.rating,places.userRatingCount,places.currentOpeningHours,places.types,places.googleMapsUri"
                }
            )
            data = response.json()
            results = data.get("places", [])
            
            hospitals = []
            for place in results:
                hospitals.append({
                    "placeId": place.get("id"),
                    "name": place.get("displayName", {}).get("text", "Unknown Hospital"),
                    "address": place.get("formattedAddress", "Address not available"),
                    "location": {"lat": place["location"]["latitude"], "lng": place["location"]["longitude"]} if place.get("location") else None,
                    "rating": place.get("rating", 0),
                    "totalRatings": place.get("userRatingCount", 0),
                    "isOpen": place.get("currentOpeningHours", {}).get("openNow", None),
                    "types": place.get("types", []),
                    "googleMapsUri": place.get("googleMapsUri")
                })
            
            hospitals.sort(key=lambda x: (x["rating"], x["totalRatings"]), reverse=True)
            
            cache[cache_key] = {"timestamp": time.time() * 1000, "data": hospitals}
            return hospitals
    except Exception as e:
        logger.error(f"Places API error: {e}")
        return []

async def get_hospital_details(place_id: str) -> Optional[Dict[str, Any]]:
    api_key = os.getenv("GOOGLE_PLACES_API_KEY")
    if not api_key or not place_id:
        return None

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"https://places.googleapis.com/v1/places/{place_id}",
                headers={
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": "id,displayName,formattedAddress,nationalPhoneNumber,internationalPhoneNumber,rating,userRatingCount,currentOpeningHours,googleMapsUri"
                }
            )
            place = response.json()
            return {
                "placeId": place.get("id"),
                "name": place.get("displayName", {}).get("text", "Unknown Hospital"),
                "address": place.get("formattedAddress", "Address not available"),
                "phoneNumber": place.get("internationalPhoneNumber") or place.get("nationalPhoneNumber") or "Not available",
                "rating": place.get("rating", 0),
                "totalRatings": place.get("userRatingCount", 0),
                "isOpen": place.get("currentOpeningHours", {}).get("openNow", None),
                "url": place.get("googleMapsUri") or f"https://www.google.com/maps/place/?q=place_id:{place_id}"
            }
    except Exception as e:
        logger.error(f"Place Details API error: {e}")
        return None
