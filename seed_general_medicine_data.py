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
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Fever",
        "emergency_flag": False,
        "provisional_answer": "Most fevers are caused by infections and are self-limiting. Stay hydrated and monitor your temperature.",
        "clarifying_question": "What is your highest recorded temperature?",
        "escalation_trigger": "Temperature ≥39.5°C with confusion or persistent fever >72 hrs"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Chest Pain",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Difficulty Breathing",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Headache",
        "emergency_flag": False,
        "provisional_answer": "Many headaches are due to stress, dehydration, or viral illness.",
        "clarifying_question": "Did the headache start suddenly or gradually?",
        "escalation_trigger": "Sudden \"worst headache\", neurological symptoms"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Cough",
        "emergency_flag": False,
        "provisional_answer": "Viral coughs usually improve within 1–3 weeks with fluids and rest.",
        "clarifying_question": "Are you coughing up blood?",
        "escalation_trigger": "Hemoptysis, oxygen saturation <92%"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Sore Throat",
        "emergency_flag": False,
        "provisional_answer": "Most sore throats are viral and improve with supportive care.",
        "clarifying_question": "Are you having difficulty swallowing saliva?",
        "escalation_trigger": "Airway compromise"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Vomiting",
        "emergency_flag": False,
        "provisional_answer": "Small frequent fluids can help prevent dehydration.",
        "clarifying_question": "How many times have you vomited today?",
        "escalation_trigger": "Persistent vomiting with dehydration"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Diarrhea",
        "emergency_flag": False,
        "provisional_answer": "Oral rehydration is important to prevent dehydration.",
        "clarifying_question": "Is there blood in the stool?",
        "escalation_trigger": "Bloody diarrhea or severe dehydration"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Abdominal Pain",
        "emergency_flag": False,
        "provisional_answer": "Abdominal pain has many causes and needs further assessment.",
        "clarifying_question": "Where exactly is the pain located?",
        "escalation_trigger": "Severe localized pain, rigid abdomen"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Dizziness",
        "emergency_flag": False,
        "provisional_answer": "Dizziness may result from dehydration, low blood pressure, or inner ear disorders.",
        "clarifying_question": "Did you lose consciousness?",
        "escalation_trigger": "Syncope, stroke symptoms"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "High Blood Pressure",
        "emergency_flag": False,
        "provisional_answer": "A single high reading does not always indicate an emergency.",
        "clarifying_question": "What is your current blood pressure reading?",
        "escalation_trigger": "BP ≥180/120 with symptoms"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Low Blood Sugar",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "Confusion, unconsciousness"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Allergic Rash",
        "emergency_flag": False,
        "provisional_answer": "Mild allergic rashes often improve with antihistamines.",
        "clarifying_question": "Are your lips or tongue swollen?",
        "escalation_trigger": "Angioedema or breathing difficulty"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Urinary Burning",
        "emergency_flag": False,
        "provisional_answer": "This may be due to a urinary tract infection.",
        "clarifying_question": "Do you have fever or flank pain?",
        "escalation_trigger": "Fever with flank pain"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Back Pain",
        "emergency_flag": False,
        "provisional_answer": "Mechanical back pain is common and often improves with rest and activity modification.",
        "clarifying_question": "Do you have leg weakness or loss of bladder control?",
        "escalation_trigger": "Cauda equina symptoms"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Fainting",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Seizure",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Stroke Symptoms",
        "emergency_flag": True,
        "provisional_answer": "",
        "clarifying_question": "",
        "escalation_trigger": "ALL"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Palpitations",
        "emergency_flag": False,
        "provisional_answer": "Many palpitations are benign but require assessment.",
        "clarifying_question": "Are you also experiencing chest pain or dizziness?",
        "escalation_trigger": "Syncope, chest pain"
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "scenario": "Fatigue",
        "emergency_flag": False,
        "provisional_answer": "Fatigue has many possible medical causes requiring evaluation.",
        "clarifying_question": "How long have you been experiencing fatigue?",
        "escalation_trigger": "Severe weakness with altered mental status"
    }
]

# --- MEDICAL KNOWLEDGE DATA ---
MEDICAL_KNOWLEDGE = [
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Fever",
        "sub_category": "Viral Fever",
        "content": "Fever is a normal immune response. Maintain hydration, rest adequately, monitor temperature, and consider paracetamol for comfort if appropriate. Seek medical review if fever persists beyond 72 hours, exceeds 39.5°C, or is associated with confusion, severe breathing difficulty, or persistent vomiting."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Respiratory",
        "sub_category": "Cough",
        "content": "Most acute coughs are viral and improve within 1–3 weeks. Maintain hydration, avoid smoking, and monitor symptoms. Seek urgent care for coughing blood, significant breathlessness, chest pain, or low oxygen saturation."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Respiratory",
        "sub_category": "Sore Throat",
        "content": "Viral sore throats usually improve with fluids, warm salt-water gargles, and analgesics if appropriate. Seek urgent evaluation if there is difficulty swallowing saliva, breathing difficulty, or neck swelling."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Neurology",
        "sub_category": "Headache",
        "content": "Mild headaches often improve with hydration, adequate sleep, stress reduction, and simple analgesics when appropriate. Immediate assessment is required for sudden severe headache, confusion, weakness, seizures, or visual loss."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Gastroenterology",
        "sub_category": "Vomiting",
        "content": "Prevent dehydration with frequent small sips of oral rehydration solution. Medical evaluation is advised if vomiting is persistent, contains blood, or prevents fluid intake."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Gastroenterology",
        "sub_category": "Diarrhea",
        "content": "Oral rehydration remains the primary treatment for acute diarrhea. Seek medical attention for blood in stool, severe dehydration, high fever, or prolonged symptoms."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Gastroenterology",
        "sub_category": "Abdominal Pain",
        "content": "Assessment depends on pain location, severity, duration, and associated symptoms. Sudden severe pain, abdominal rigidity, persistent vomiting, or gastrointestinal bleeding require urgent medical evaluation."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Cardiology",
        "sub_category": "Chest Pain",
        "content": "Chest pain should always be evaluated carefully. Pain associated with breathlessness, sweating, radiation to the arm or jaw, or fainting requires immediate emergency assessment."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Cardiology",
        "sub_category": "High Blood Pressure",
        "content": "Blood pressure should be measured correctly after resting. Persistent elevation requires medical evaluation. Blood pressure ≥180/120 mmHg with symptoms is a medical emergency."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Endocrinology",
        "sub_category": "Hypoglycemia",
        "content": "Consume fast-acting carbohydrates if the patient is conscious and able to swallow. Loss of consciousness or persistent confusion requires emergency medical care."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Dermatology",
        "sub_category": "Allergic Rash",
        "content": "Mild allergic rashes may improve with antihistamines and avoidance of the suspected trigger. Swelling of the face, tongue, or throat or difficulty breathing suggests anaphylaxis and requires immediate emergency treatment."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Urology",
        "sub_category": "Urinary Tract Infection",
        "content": "Increase fluid intake and seek evaluation for urinary symptoms lasting more than 48 hours, fever, flank pain, or recurrent infections."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Musculoskeletal",
        "sub_category": "Low Back Pain",
        "content": "Most mechanical back pain improves with gentle activity, posture correction, and analgesia if appropriate. Leg weakness, numbness in the saddle area, or bladder/bowel dysfunction require emergency assessment."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Neurology",
        "sub_category": "Dizziness",
        "content": "Common causes include dehydration, low blood pressure, inner ear disorders, or medication effects. Sudden neurological deficits or loss of consciousness require immediate evaluation."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "Cardiology",
        "sub_category": "Palpitations",
        "content": "Palpitations may be benign or due to arrhythmias. Persistent episodes associated with chest pain, fainting, or severe dizziness require urgent medical assessment."
    },
    {
        "department": "General Medicine",
        "treatment_stage": "Initial Assessment",
        "category": "General Health",
        "sub_category": "Fatigue",
        "content": "Persistent fatigue should be evaluated for anemia, thyroid disease, infection, metabolic disorders, sleep disorders, and mental health conditions. Seek prompt evaluation if accompanied by significant weight loss, fever, or progressive weakness."
    }
]

async def seed_data():
    load_dotenv(override=True)
    
    # 1. Get Existing Clinic
    logger.info("Fetching existing clinic...")
    clinics = await async_supabase_select("clinics", limit=1)
    if not clinics or len(clinics) == 0:
        logger.error("No clinic found in the database. Please run seed_clinical_data.py first or create a clinic.")
        return
    clinic_id = clinics[0]["id"]
    logger.info(f"Using Clinic ID: {clinic_id}")

    # 2. Create a Dummy Doctor for General Medicine
    doctor_id = str(uuid.uuid4())
    logger.info(f"Creating Dummy Doctor: Dr. Sample Physician ({doctor_id})")
    try:
        await async_supabase_insert("opdesk_sakhi_clinic_users", {
            "id": doctor_id,
            "email": f"dr.physician.{doctor_id[:8]}@example.com",
            "password_hash": "dummy_hash",
            "role": "Doctor",
            "clinic_id": clinic_id,
            "first_name": "Sample",
            "last_name": "Physician",
            "specialization": "General Medicine",
            "department": "General",
            "phone_number": "+910000000001",
            "is_active": True
        })
    except Exception as e:
        logger.error(f"Could not create doctor: {e}")
        return

    # 3. Seed Clinical Rules
    logger.info("Seeding Clinical Rules for General Medicine...")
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
    logger.info("Seeding Medical Knowledge for General Medicine...")
    for know in MEDICAL_KNOWLEDGE:
        logger.info(f"  -> Generating embedding for knowledge: '{know['sub_category']}'")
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

    logger.info("Done seeding general medicine data!")
    logger.info(f"Clinic ID: {clinic_id}")
    logger.info(f"New General Physician Doctor ID: {doctor_id}")

if __name__ == "__main__":
    asyncio.run(seed_data())
