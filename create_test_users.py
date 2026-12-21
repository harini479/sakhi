import asyncio
import uuid
import urllib.parse
from supabase_client import async_supabase_insert, async_supabase_select

CLINIC_ID = "1c5b8ed4-0fbf-4131-be3c-f1c4e18ef34d"
DOCTOR_ID = "550e8400-e29b-41d4-a716-446655440001"

TEST_USERS = [
    {
        "mobile": "+918888888881",
        "name": "GenMed Patient",
        "uhid": "TEST-GEN-02",
        "department": "General Medicine",
        "treatment_name": "Initial Assessment"
    },
    {
        "mobile": "+918888888882",
        "name": "IVF Patient",
        "uhid": "TEST-IVF-02",
        "department": "Fertility",
        "treatment_name": "IVF Stimulation Phase"
    },
    {
        "mobile": "+918888888883",
        "name": "IUI Patient",
        "uhid": "TEST-IUI-02",
        "department": "Fertility",
        "treatment_name": "IUI Cycle"
    },
    {
        "mobile": "+918888888884",
        "name": "Obstetrics Patient",
        "uhid": "TEST-OBS-01",
        "department": "Obstetrics",
        "treatment_name": "First Trimester"
    },
    {
        "mobile": "+918888888885",
        "name": "Pregnancy Patient",
        "uhid": "TEST-PRG-01",
        "department": "Pregnancy",
        "treatment_name": "Trimester_1"
    }
]

async def create_users():
    for user in TEST_USERS:
        encoded_mobile = urllib.parse.quote(user['mobile'])
        existing = await async_supabase_select("opdesk_sakhi_clinic_patients", filters=f"mobile=eq.{encoded_mobile}")
        if existing:
            patient_id = existing[0]['id']
            print(f"Patient {user['mobile']} already exists.")
        else:
            patient_id = str(uuid.uuid4())
            await async_supabase_insert("opdesk_sakhi_clinic_patients", {
                "id": patient_id,
                "name": user["name"],
                "mobile": user["mobile"],
                "clinic_id": CLINIC_ID,
                "assigned_doctor_id": DOCTOR_ID,
                "uhid": user["uhid"],
                "status": "Active"
            })
            print(f"Created patient {user['mobile']}")
        
        existing_treatments = await async_supabase_select("opdesk_sakhi_clinic_treatments", filters=f"patient_id=eq.{patient_id}")
        if not existing_treatments:
            treatment_id = str(uuid.uuid4())
            await async_supabase_insert("opdesk_sakhi_clinic_treatments", {
                "id": treatment_id,
                "patient_id": patient_id,
                "clinic_id": CLINIC_ID,
                "doctor_id": DOCTOR_ID,
                "treatment_name": user["treatment_name"],
                "status": "Active",
                "description": "Active"
            })
            print(f"Added treatment {user['treatment_name']} to {user['mobile']}")

if __name__ == "__main__":
    asyncio.run(create_users())
