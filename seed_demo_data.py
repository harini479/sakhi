import asyncio
import os
from rag import async_generate_embedding
from supabase_client import supabase_insert, supabase_select
import uuid

CLINIC_ID = "1c5b8ed4-0fbf-4131-be3c-f1c4e18ef34d"
DOCTOR_ID = "550e8400-e29b-41d4-a716-446655440001"

# Demo Patients
PATIENTS = [
    {
        "mobile": "+919988776655",
        "name": "IUI Demo Patient",
        "uhid": "DEMO-IUI-001",
        "treatment_title": "IUI Cycle",
        "department": "Fertility"
    },
    {
        "mobile": "+919988776644",
        "name": "IVF Demo Patient",
        "uhid": "DEMO-IVF-001",
        "treatment_title": "IVF Stimulation Phase",
        "department": "Fertility"
    },
    {
        "mobile": "+919988776633",
        "name": "Pregnancy Demo Patient",
        "uhid": "DEMO-PREG-001",
        "treatment_title": "First Trimester",
        "department": "Obstetrics"
    }
]

# Clinical Rules (The Triage Matrix)
RULES = [
    # ---------------- IUI RULES ----------------
    {
        "department": "Fertility",
        "treatment_stage": "IUI Cycle",
        "scenario": "Mild cramping after IUI procedure",
        "emergency_flag": False,
        "clarifying_question": "Are you experiencing severe pain, heavy bleeding, or a fever above 100.4°F?",
        "escalation_trigger": "Severe pain, heavy bleeding, fever",
        "final_answer": "Mild cramping is very common for 1-2 days after an IUI. You can take Paracetamol for comfort and rest. Avoid strenuous exercise."
    },
    {
        "department": "Fertility",
        "treatment_stage": "IUI Cycle",
        "scenario": "Light spotting after IUI",
        "emergency_flag": False,
        "clarifying_question": "Is the bleeding heavy (soaking a pad in an hour) or accompanied by sharp pelvic pain?",
        "escalation_trigger": "Heavy bleeding, sharp pelvic pain",
        "final_answer": "A small amount of light spotting (pink or brown) is normal after the catheter is inserted during IUI. Wear a pantyliner and avoid intercourse for 24 hours."
    },
    # ---------------- IVF RULES ----------------
    {
        "department": "Fertility",
        "treatment_stage": "IVF Stimulation Phase",
        "scenario": "Bloating and discomfort during stimulation injections",
        "emergency_flag": False,
        "clarifying_question": "Are you experiencing shortness of breath, severe abdominal pain, nausea, or rapid weight gain (more than 2 lbs in a day)?",
        "escalation_trigger": "Shortness of breath, severe pain, rapid weight gain, OHSS symptoms",
        "final_answer": "Mild to moderate bloating is a normal response as your ovaries enlarge from the stimulation medications. Drink plenty of electrolyte fluids and eat small, frequent meals."
    },
    {
        "department": "Fertility",
        "treatment_stage": "IVF Stimulation Phase",
        "scenario": "Missed an injection dose",
        "emergency_flag": True,
        "clarifying_question": "",
        "escalation_trigger": "Missed dosage requires immediate adjustment",
        "final_answer": "Missing an injection during the stimulation phase can affect your cycle. I am alerting the clinic immediately so a nurse can advise you on how to adjust your dosage timing."
    },
    # ---------------- PREGNANCY RULES ----------------
    {
        "department": "Obstetrics",
        "treatment_stage": "First Trimester",
        "scenario": "Morning sickness, nausea, and vomiting",
        "emergency_flag": False,
        "clarifying_question": "Are you unable to keep any fluids down for over 12 hours, feeling dizzy, or experiencing dark urine?",
        "escalation_trigger": "Severe dehydration, hyperemesis gravidarum, unable to keep fluids down",
        "final_answer": "Nausea is a common symptom in the first trimester. Try eating dry crackers before getting out of bed, eat small frequent meals, and take ginger or vitamin B6. Stay hydrated with small sips of water."
    },
    {
        "department": "Obstetrics",
        "treatment_stage": "First Trimester",
        "scenario": "Lower abdominal cramping (mild)",
        "emergency_flag": False,
        "clarifying_question": "Is the cramping severe, strictly on one side, or accompanied by any vaginal bleeding?",
        "escalation_trigger": "Severe one-sided pain, bleeding (possible ectopic or miscarriage)",
        "final_answer": "Mild, intermittent cramping without bleeding is often caused by your uterus expanding. Rest and stay hydrated. However, always monitor for changes."
    }
]

# Knowledge Nodes (For Educational Track)
KNOWLEDGE = [
    {
        "category": "IUI Education",
        "sub_category": "Success Rates",
        "content": "The success rate of IUI depends on factors like age and underlying fertility issues. On average, it has a 10-20% success rate per cycle for women under 35. It is normal to require 3-4 cycles to achieve pregnancy."
    },
    {
        "category": "IVF Education",
        "sub_category": "Trigger Shot",
        "content": "The 'trigger shot' (usually hCG or Lupron) is the final injection taken precisely 36 hours before egg retrieval. It matures the eggs. Timing is absolutely critical for this injection."
    },
    {
        "category": "Pregnancy Education",
        "sub_category": "Diet in First Trimester",
        "content": "During the first trimester, focus on taking your prenatal vitamins (especially Folic Acid). Avoid raw meats, unpasteurized dairy, and high-mercury fish. Limit caffeine to under 200mg per day."
    }
]

async def seed_data():
    print("Starting Demo Data Seeding...")
    
    # 1. Seed Patients & Treatments (Already completed in first run)
    # for p in PATIENTS:
    #     patient_id = str(uuid.uuid4())
    #     print(f"Creating patient {p['name']} ({p['mobile']})...")
    #     supabase_insert("opdesk_sakhi_clinic_patients", {
    #         "id": patient_id,
    #         "name": p["name"],
    #         "mobile": p["mobile"],
    #         "clinic_id": CLINIC_ID,
    #         "assigned_doctor_id": DOCTOR_ID,
    #         "uhid": p["uhid"]
    #     })
    #     
    #     treatment_id = str(uuid.uuid4())
    #     supabase_insert("opdesk_sakhi_clinic_treatments", {
    #         "id": treatment_id,
    #         "patient_id": patient_id,
    #         "clinic_id": CLINIC_ID,
    #         "doctor_id": DOCTOR_ID,
    #         "treatment_name": p["treatment_title"],
    #         "status": "Active",
    #         "description": "Active"
    #     })

    # 2. Seed Clinical Rules
    print("Generating embeddings and seeding clinical rules...")
    for r in RULES:
        print(f"Processing Rule: {r['scenario']}")
        emb = await async_generate_embedding(r['scenario'])
        supabase_insert("opdesk_sakhi_clinical_rules", {
            "clinic_id": CLINIC_ID,
            "doctor_id": DOCTOR_ID,
            "department": r["department"],
            "treatment_stage": r["treatment_stage"],
            "scenario": r["scenario"],
            "emergency_flag": r["emergency_flag"],
            "clarifying_question": r["clarifying_question"],
            "escalation_trigger": r["escalation_trigger"],
            "final_answer": r["final_answer"],
            "embedding": emb
        })

    # 3. Seed Knowledge Nodes
    print("Generating embeddings and seeding medical knowledge...")
    for k in KNOWLEDGE:
        print(f"Processing Knowledge: {k['sub_category']}")
        text_to_embed = f"{k['category']} - {k['sub_category']}: {k['content']}"
        emb = await async_generate_embedding(text_to_embed)
        supabase_insert("opdesk_sakhi_medical_knowledge", {
            "clinic_id": CLINIC_ID,
            "doctor_id": DOCTOR_ID,
            "category": k["category"],
            "sub_category": k["sub_category"],
            "content": k["content"],
            "embedding": emb
        })
        
    print("✅ Demo Data Seeding Complete!")

if __name__ == "__main__":
    asyncio.run(seed_data())
