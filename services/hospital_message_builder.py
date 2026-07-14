from typing import List, Dict, Any, Optional

def build_hospital_list_message(hospitals: List[Dict[str, Any]], zipcode: str) -> Dict[str, Any]:
    if not hospitals:
        return {
            "type": "text",
            "text": {
                "body": f"I couldn't find any hospitals near pincode {zipcode} at the moment."
            }
        }
    
    top_hospitals = hospitals[:10]
    rows = []
    
    for hospital in top_hospitals:
        desc_parts = []
        if hospital.get("rating", 0) > 0:
            desc_parts.append(f"⭐ {hospital['rating']} ({hospital.get('totalRatings', 0)})")
        
        if hospital.get("isOpen") is not None:
            desc_parts.append("🟢 Open Now" if hospital["isOpen"] else "🔴 Closed")
            
        description = " · ".join(desc_parts)[:72]
        hospital_id = f"hospital_{hospital.get('placeId')}"
        
        rows.append({
            "id": hospital_id,
            "title": hospital.get("name", "")[:24],
            "description": description or "Tap for details"
        })
        
    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {
                "type": "text",
                "text": "🏥 Hospitals Near You"
            },
            "body": {
                "text": f"We found {len(hospitals)} hospitals near your area ({zipcode}). Tap one for more details."
            },
            "footer": {
                "text": "Tap the button below to view"
            },
            "action": {
                "button": "View Hospitals",
                "sections": [
                    {
                        "title": "Nearby Hospitals"[:24],
                        "rows": rows
                    }
                ]
            }
        }
    }

def build_hospital_detail_card(hospital: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not hospital:
        return {
            "type": "text",
            "text": {
                "body": "Sorry, I couldn't fetch details for this hospital right now."
            }
        }
        
    parts = []
    parts.append(f"🏥 *{hospital.get('name', 'Unknown')}*")
    parts.append("")
    parts.append(f"📍 {hospital.get('address') or 'Address not available'}")
    
    if hospital.get("rating", 0) > 0:
        parts.append(f"⭐ {hospital['rating']}/5 ({hospital.get('totalRatings', 0)} reviews)")
        
    if hospital.get("isOpen") is not None:
        parts.append("🟢 Open Now" if hospital["isOpen"] else "🔴 Closed")
        
    phone = hospital.get("phoneNumber")
    clean_phone = ""
    if phone and phone != "Not available":
        parts.append(f"📞 {phone}")
        # Clean phone for wa.me link (remove +, spaces, etc.)
        clean_phone = ''.join(filter(str.isdigit, phone))
        
    url = hospital.get("url")
    if url:
        parts.append("")
        parts.append("🗺️ *View on Maps:*")
        parts.append(url)
        
    body_text = "\n".join(parts)
    
    if clean_phone:
        return {
            "type": "interactive",
            "interactive": {
                "type": "cta_url",
                "body": {
                    "text": body_text
                },
                "action": {
                    "name": "cta_url",
                    "parameters": {
                        "display_text": "Chat Now",
                        "url": f"https://wa.me/{clean_phone}?text=Hi"
                    }
                }
            }
        }
    
    return {
        "type": "text",
        "text": {
            "body": body_text,
            "preview_url": True
        }
    }

def is_hospital_selection(interactive_reply: Dict[str, Any]) -> bool:
    if not interactive_reply:
        return False
    
    reply_id = interactive_reply.get("id")
    if reply_id and isinstance(reply_id, str) and reply_id.startswith("hospital_"):
        return True
    return False

def extract_place_id(reply_id: str) -> str:
    if not reply_id or not reply_id.startswith("hospital_"):
        return ""
    return reply_id.replace("hospital_", "")
