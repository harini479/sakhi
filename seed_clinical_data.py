import asyncio
import os
import uuid
import logging
from dotenv import load_dotenv

# Ensure we run from the correct directory so imports work
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from supabase_client import async_supabase_insert, async_supabase_select
from rag import async_generate_embedding

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- CLINICAL RULES DATA ---
CLINICAL_RULES = [
    {
        "department": "Pregnancy",
        "treatment_stage": "Initial Assessment",
        "scenario": "Mild nausea and vomiting",
        "emergency_flag": False,
        "provisional_answer": "Mild nausea is common in early pregnancy. Small frequent meals and adequate hydration may help while we assess your symptoms.",
        "clarifying_question": "Are you able to keep fluids down?",
        "escalation_trigger": "Unable to tolerate fluids for >24 hours, signs of dehydration, vomiting blood"
    },
    {
        "department": "Pregnancy",
        "treatment_stage": "Initial Assessment",
        "scenario": "Headache",
        "emergency_flag": False,
        "provisional_answer": "Headaches can occur during pregnancy due to hormonal changes, dehydration, or fatigue.",
        "clarifying_question": "Is the headache mild or severe?",
        "escalation_trigger": "Severe headache, blurred vision, BP ≥140/90, swelling, confusion"
    },
    {
        "department": "Pregnancy",
        "treatment_stage": "Initial Assessment",
        "scenario": "Decreased fetal movement",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "Pregnancy",
        "treatment_stage": "Initial Assessment",
        "scenario": "Vaginal bleeding",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "IVF",
        "treatment_stage": "Initial Assessment",
        "scenario": "Mild spotting",
        "emergency_flag": False,
        "provisional_answer": "Light spotting may occur after embryo transfer and does not always indicate a problem.",
        "clarifying_question": "How many days has it been since embryo transfer?",
        "escalation_trigger": "Heavy bleeding, severe pain, syncope"
    },
    {
        "department": "PCOS",
        "treatment_stage": "Initial Assessment",
        "scenario": "Irregular periods",
        "emergency_flag": False,
        "provisional_answer": "Irregular menstrual cycles are common in PCOS and should be evaluated in the context of your overall symptoms.",
        "clarifying_question": "When was your last menstrual period?",
        "escalation_trigger": "Heavy bleeding, pregnancy, severe pelvic pain"
    }
]

# --- MEDICAL KNOWLEDGE DATA ---
MEDICAL_KNOWLEDGE = [
    {
        "department": "Pregnancy",
        "treatment_stage": "Initial Assessment",
        "category": "Common Symptoms",
        "sub_category": "Headache",
        "content": "Mild headaches during the second trimester may be related to hormonal changes, dehydration, or fatigue. Encourage adequate hydration, rest, regular meals, and discuss appropriate pain relief with the treating clinician if symptoms persist. Seek immediate medical evaluation for severe headache, visual disturbances, elevated blood pressure, or neurological symptoms."
    },
    {
        "department": "Pregnancy",
        "treatment_stage": "Initial Assessment",
        "category": "Common Symptoms",
        "sub_category": "Nausea & Vomiting",
        "content": "Nausea and vomiting are common during early pregnancy. Small frequent meals, avoiding triggers, and maintaining hydration are usually recommended. Persistent vomiting, inability to retain fluids, or signs of dehydration require medical assessment."
    },
    {
        "department": "IVF",
        "treatment_stage": "Initial Assessment",
        "category": "Post-Transfer Care",
        "sub_category": "Spotting",
        "content": "Light pink or brown spotting may occur after embryo transfer. Continue prescribed medications, avoid strenuous activity as instructed by the fertility specialist, and report heavy bleeding or severe pain promptly."
    },
    {
        "department": "PCOS",
        "treatment_stage": "Initial Assessment",
        "category": "Menstrual Health",
        "sub_category": "Irregular Menstrual Cycles",
        "content": "PCOS commonly presents with irregular or absent menstrual cycles due to ovulatory dysfunction. Management depends on reproductive goals, metabolic health, and associated symptoms, and should be individualized by the treating clinician."
    }
]

async def seed_data():
    load_dotenv(override=True)
    
    # 1. Create a Dummy Clinic
    clinic_id = str(uuid.uuid4())
    logger.info(f"Creating Dummy Clinic: {clinic_id}")
    try:
        await async_supabase_insert("clinics", {
            "id": clinic_id,
            "name": "Sakhi Sample Clinic",
        })
    except Exception as e:
        logger.error(f"Could not create dummy clinic (might exist or missing columns): {e}")
        # Try fetching the first existing clinic instead
        clinics = await async_supabase_select("clinics", limit=1)
        if clinics and len(clinics) > 0:
            clinic_id = clinics[0]["id"]
            logger.info(f"Using existing clinic instead: {clinic_id}")
        else:
            logger.error("Failed to setup a clinic.")
            return

    # 2. Create a Dummy Doctor
    doctor_id = str(uuid.uuid4())
    logger.info(f"Creating Dummy Doctor: Dr. Sample Gynecologist ({doctor_id})")
    try:
        await async_supabase_insert("opdesk_sakhi_clinic_users", {
            "id": doctor_id,
            "email": f"dr.sample.{doctor_id[:8]}@example.com",
            "password_hash": "dummy_hash",
            "role": "Doctor",
            "clinic_id": clinic_id,
            "first_name": "Sample",
            "last_name": "Gynecologist",
            "specialization": "Pregnancy",
            "department": "Pregnancy",
            "phone_number": "+910000000000",
            "is_active": True
        })
    except Exception as e:
        logger.error(f"Could not create doctor: {e}")
        return

    # 3. Seed Clinical Rules
    logger.info("Seeding Clinical Rules...")
    for rule in CLINICAL_RULES:
        logger.info(f"  -> Generating embedding for scenario: '{rule['scenario']}'")
        emb = await async_generate_embedding(rule["scenario"])
        
        insert_data = {
            "clinic_id": clinic_id,
            "doctor_id": doctor_id,
            "department": rule["department"],
            "treatment_stage": rule["treatment_stage"],
            "scenario": rule["scenario"],
            "emergency_flag": rule["emergency_flag"],
            "provisional_answer": rule["provisional_answer"],
            "clarifying_question": rule["clarifying_question"],
            "escalation_trigger": rule["escalation_trigger"],
            "embedding": emb
        }
        await async_supabase_insert("opdesk_sakhi_clinical_rules", insert_data)
        
    # 4. Seed Medical Knowledge
    logger.info("Seeding Medical Knowledge...")
    for know in MEDICAL_KNOWLEDGE:
        logger.info(f"  -> Generating embedding for knowledge: '{know['sub_category']}'")
        # For knowledge, we embed the actual medical content or category
        content_to_embed = f"{know['category']} - {know['sub_category']}: {know['content']}"
        emb = await async_generate_embedding(content_to_embed)
        
        insert_data = {
            "clinic_id": clinic_id,
            "doctor_id": doctor_id,
            "category": know["category"],
            "sub_category": know["sub_category"],
            "content": know["content"],
            "embedding": emb
        }
        await async_supabase_insert("opdesk_sakhi_medical_knowledge", insert_data)

    logger.info("Done seeding data!")
    logger.info(f"Clinic ID: {clinic_id}")
    logger.info(f"Doctor ID: {doctor_id}")

if __name__ == "__main__":
    asyncio.run(seed_data())
