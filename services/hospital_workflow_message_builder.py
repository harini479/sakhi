from typing import List
from datetime import datetime

def build_doctor_selection_list(doctors: List[str]) -> dict:
    """
    doctors: ["Dr. Ramesh Kumar (uuid-xxx)", "Dr. Priya S (uuid-yyy)"]
    Returns: WhatsApp interactive list
    """
    rows = []
    for raw in doctors[:10]:  # WhatsApp list max 10 rows
        # Parse "Name (uuid)" format from WorkflowService
        if "(" in raw and raw.endswith(")"):
            name, doc_id = raw.rsplit("(", 1)
            doc_id = doc_id.rstrip(")")
        else:
            name, doc_id = raw, raw
        rows.append({
            "id": f"wf_doctor_{doc_id.strip()}",
            "title": name.strip()[:24],
            "description": "Tap to select"
        })

    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "👨‍⚕️ Available Doctors"},
            "body": {"text": "Please select a doctor for your appointment:"},
            "footer": {"text": "Tap below to view doctors"},
            "action": {
                "button": "View Doctors",
                "sections": [{"title": "Our Doctors", "rows": rows}]
            }
        }
    }

def build_date_selection_buttons(dates: List[str]) -> dict:
    """
    dates: ["2026-07-22", "2026-07-23", "2026-07-24"]
    Returns: WhatsApp interactive reply buttons (max 3)
    """
    buttons = []
    for d in dates[:3]:
        try:
            display = datetime.strptime(d, "%Y-%m-%d").strftime("%a, %d %b")
        except Exception:
            display = d
        buttons.append({
            "type": "reply",
            "reply": {"id": f"wf_date_{d}", "title": display[:20]}
        })

    return {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": "📅 Select a preferred appointment date:"},
            "action": {"buttons": buttons}
        }
    }

def build_slot_selection_list(slots: List[str]) -> dict:
    """
    slots: ["09:00", "10:30", "14:00"]
    Returns: WhatsApp interactive list
    """
    rows = []
    for slot in slots[:10]:
        try:
            display = datetime.strptime(slot, "%H:%M").strftime("%I:%M %p")
        except Exception:
            display = slot
        rows.append({
            "id": f"wf_slot_{slot}",
            "title": display[:24],
            "description": "Available"
        })

    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "🕐 Choose a Time Slot"},
            "body": {"text": "Please select your preferred appointment time:"},
            "footer": {"text": "Tap below to view slots"},
            "action": {
                "button": "View Slots",
                "sections": [{"title": "Available Slots", "rows": rows}]
            }
        }
    }

def build_booking_confirmation(data: dict) -> dict:
    """Returns plain text confirmation message."""
    appt_id = data.get("appointmentId", "N/A")
    doctor = data.get("doctor", "N/A")
    date_raw = data.get("date", "")
    time_slot = data.get("time", "N/A")
    try:
        date_display = datetime.strptime(date_raw, "%Y-%m-%d").strftime("%A, %d %B %Y")
    except Exception:
        date_display = date_raw

    return {
        "type": "text",
        "text": {
            "body": (
                f"✅ *Appointment Confirmed!*\n\n"
                f"🏥 Your appointment has been successfully booked.\n\n"
                f"👨‍⚕️ Doctor: *{doctor}*\n"
                f"📅 Date: *{date_display}*\n"
                f"🕐 Time: *{time_slot}*\n"
                f"🔖 Booking ID: *{appt_id}*\n\n"
                f"⏰ You will receive a reminder before your appointment.\n"
                f"To reschedule, type *reschedule*.\n"
                f"For help, type *support*."
            )
        }
    }

def build_slot_conflict_message(conflict_msg: str, available_slots: List[str]) -> dict:
    """Informs patient of a conflict and re-presents available slots."""
    rows = []
    for slot in available_slots[:10]:
        try:
            display = datetime.strptime(slot, "%H:%M").strftime("%I:%M %p")
        except Exception:
            display = slot
        rows.append({
            "id": f"wf_slot_{slot}",
            "title": display[:24],
            "description": "Available"
        })

    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "⚠️ Slot Unavailable"},
            "body": {"text": f"{conflict_msg}\n\nPlease choose another time:"},
            "footer": {"text": "Tap to view available slots"},
            "action": {
                "button": "View Slots",
                "sections": [{"title": "Available Slots", "rows": rows}]
            }
        }
    }

def build_registration_prompt(step: str, patient_name: str = None) -> dict:
    """Returns the next registration question."""
    if step == "FIRST_NAME":
        text = (
            "Before we confirm your appointment, we need a few quick details.\n\n"
            "What is your *first name*?"
        )
    elif step == "LAST_NAME":
        text = f"Thanks, {patient_name}! What is your *last name*? (or type *skip*)"
    elif step == "DOB":
        text = "What is your *date of birth*? (format: DD/MM/YYYY, or type *skip*)"
    else:
        text = ""
        
    return {
        "type": "text",
        "text": {
            "body": text
        }
    }

def build_session_expired_message() -> dict:
    return {
        "type": "text",
        "text": {
            "body": (
                "⏰ Your booking session has expired (30 minutes).\n\n"
                "No worries — just search for a hospital again to restart.\n"
                "Type a pincode to find hospitals near you."
            )
        }
    }

def build_cancel_confirmation() -> dict:
    return {
        "type": "text",
        "text": {
            "body": "✅ Your booking has been cancelled. Type a pincode anytime to find hospitals near you."
        }
    }
