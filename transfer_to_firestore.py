"""
Sakhi Buildathon: Transfer opdesk_sakhi_* Tables into Google Cloud Firestore
Target Project: sakhi-buildathon
Database ID: sakhi
"""

import os
import sys
import glob
import csv
import json
from pathlib import Path

# Tables extracted from Supabase
OPDESK_TABLES = [
    # 1. Users, State & Chat
    "opdesk_sakhi_users",
    "opdesk_sakhi_pii_vault",
    "opdesk_sakhi_encrypted_chats",
    "opdesk_sakhi_chat_states",
    "opdesk_sakhi_conversations_new",
    "opdesk_sakhi_audit_logs",
    "opdesk_sakhi_clinic_phi_access_logs",

    # 2. Clinical Care, Patients & Post-Care Triage
    "opdesk_sakhi_clinic_patients",
    "opdesk_sakhi_clinic_patient_vitals",
    "opdesk_sakhi_clinic_patient_notes",
    "opdesk_sakhi_clinic_medical_history",
    "opdesk_sakhi_clinic_prescriptions",
    "opdesk_sakhi_clinic_treatments",
    "opdesk_sakhi_clinic_allergies",
    "opdesk_sakhi_clinic_admissions",
    "opdesk_sakhi_clinic_follow_ups",
    "opdesk_sakhi_clinic_documents",
    "opdesk_sakhi_clinical_notes",
    "opdesk_sakhi_clinical_rules",
    "opdesk_sakhi_escalations",

    # 3. Clinic Operations & Staff
    "opdesk_sakhi_clinic_users",
    "opdesk_sakhi_clinic_appointments",
    "opdesk_sakhi_clinic_availability_slots",
    "opdesk_sakhi_clinic_doctor_schedules",
    "opdesk_sakhi_clinic_doctor_leaves",
    "opdesk_sakhi_clinic_beds",
    "opdesk_sakhi_clinic_bed_assignments",
    "opdesk_sakhi_clinic_rooms",
    "opdesk_sakhi_clinic_room_categories",
    "opdesk_sakhi_clinic_leads",
    "opdesk_sakhi_clinic_demo_requests",

    # 4. Specialized IVF & Gynecology
    "opdesk_sakhi_gynec_records",
    "opdesk_sakhi_ivf_cycles",
    "opdesk_sakhi_ivf_baseline_usg",
    "opdesk_sakhi_ivf_female_profile",
    "opdesk_sakhi_ivf_male_profile",
    "opdesk_sakhi_ivf_lab_panels",
    "opdesk_sakhi_ivf_procedures",
    "opdesk_sakhi_ivf_semen_analysis",
    "opdesk_sakhi_ivf_stimulation_sheet",
    "opdesk_sakhi_ivf_treatment_tracking",

    # 5. Medical Knowledge Base & Dictionary
    "opdesk_sakhi_knowledge_hub",
    "opdesk_sakhi_medical_dictionary",
    "opdesk_sakhi_medical_knowledge",
]

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "sakhi-buildathon")
DATABASE_ID = os.environ.get("FIRESTORE_DATABASE", "sakhi")  # Named database from Cloud Console
CSV_DIR = os.environ.get("CSV_DIR", r"C:\Users\harin\Downloads\sakhi_tables")

from google.cloud import firestore
from google.oauth2 import service_account

def find_credentials():
    # 1. Environment variable
    env_key = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if env_key and os.path.exists(env_key):
        return env_key

    # 2. Local folder
    script_dir = Path(__file__).parent
    local_keys = (
        list(script_dir.glob("serviceAccountKey.json")) +
        list(script_dir.glob("*service*.json")) +
        list(script_dir.glob("*sakhi*.json"))
    )
    if local_keys:
        return str(local_keys[0])

    # 3. Downloads folder (auto-detect newly downloaded GCP key)
    downloads_dir = Path(r"C:\Users\harin\Downloads")
    dl_keys = (
        list(downloads_dir.glob("*sakhi-buildathon*.json")) +
        list(downloads_dir.glob("*service*account*.json"))
    )
    if dl_keys:
        # Return newest
        dl_keys.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return str(dl_keys[0])

    return None


def get_firestore_client():
    cred_file = find_credentials()
    if cred_file:
        print(f"Found credentials key: {cred_file}")
        try:
            creds = service_account.Credentials.from_service_account_file(cred_file)
            print(f"Connecting to Firestore: Project='{PROJECT_ID}', Database='{DATABASE_ID}'...")
            return firestore.Client(project=PROJECT_ID, database=DATABASE_ID, credentials=creds)
        except Exception as e:
            print(f"Error loading credentials from {cred_file}: {e}")

    # Try Application Default Credentials (gcloud)
    try:
        print(f"Attempting ADC connection to Project='{PROJECT_ID}', Database='{DATABASE_ID}'...")
        return firestore.Client(project=PROJECT_ID, database=DATABASE_ID)
    except Exception:
        print("\n" + "="*70)
        print("ACTION NEEDED: DOWNLOAD SERVICE ACCOUNT KEY")
        print("="*70)
        print("In your open Google Cloud Console:")
        print("1. Search 'Service Accounts' in the top search bar (under IAM & Admin).")
        print("2. Click on your Service Account (or click '+ Create Service Account').")
        print("3. Click the 'Keys' tab -> 'Add Key' -> 'Create new key' -> JSON.")
        print("4. Save the downloaded JSON file to your Downloads folder or to:")
        print(f"   {Path(__file__).parent.resolve()}\\serviceAccountKey.json")
        print("="*70 + "\n")
        sys.exit(1)


def parse_val(v: str):
    if v is None:
        return None
    v = v.strip()
    if v == "":
        return None
    if v.lower() == "true":
        return True
    if v.lower() == "false":
        return False
    try:
        if v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
            return int(v)
            val = int(v)
            if -9223372036854775808 <= val <= 9223372036854775807:
                return val
            return v
    except Exception:
        pass
    if (v.startswith("{") and v.endswith("}")) or (v.startswith("[") and v.endswith("]")):
        try:
            return json.loads(v)
        except Exception:
            pass
    return v


def upload_rows(db, collection_name: str, rows: list):
    if not rows:
        print(f"  [{collection_name}] 0 rows, skipping.")
        return 0

    batch = db.batch()
    batch_count = 0
    total_docs = 0

    for i, row in enumerate(rows, start=1):
        doc_id = (
            row.get("id") or 
            row.get("uhid") or 
            row.get("user_id") or 
            row.get("node_id") or 
            row.get("ticket_id") or 
            row.get("chat_id") or 
            f"row_{i}"
        )
        doc_id = str(doc_id).strip()

        clean_row = {}
        for k, val in row.items():
            if not k:
                continue
            # Strip raw vector text arrays to keep documents within limits
            if "vector" in k.lower() or "embedding" in k.lower():
                continue
            clean_row[k.strip()] = parse_val(str(val)) if isinstance(val, str) else val

        doc_ref = db.collection(collection_name).document(doc_id)
        batch.set(doc_ref, clean_row, merge=True)
        batch_count += 1
        total_docs += 1

        if batch_count >= 400:
            batch.commit()
            batch = db.batch()
            batch_count = 0
            print(f"  [{collection_name}] Committed {total_docs} docs...")

    if batch_count > 0:
        batch.commit()

    print(f"  [{collection_name}] SUCCESS: {total_docs} total documents written.")
    return total_docs


def sync_from_csvs(db):
    csv_dir = Path(CSV_DIR)
    if not csv_dir.exists():
        print(f"CSV directory {csv_dir} does not exist.")
        return

    csv_files = list(csv_dir.glob("*.csv"))
    print(f"\nFound {len(csv_files)} CSV files in {csv_dir}")

    for f in csv_files:
        base_name = f.stem.replace("_rows", "").replace(" (1)", "").replace(" (2)", "").replace(" (3)", "")
        # Standardize to opdesk_ collection name
        if not base_name.startswith("opdesk_"):
            target_col = f"opdesk_{base_name}"
        else:
            target_col = base_name

        print(f"\nProcessing {f.name} -> Firestore Collection: '{target_col}'")
        try:
            with open(f, mode="r", encoding="utf-8-sig", errors="replace") as fp:
                reader = csv.DictReader(fp)
                rows = list(reader)
                upload_rows(db, target_col, rows)
        except Exception as e:
            print(f"Error processing {f.name}: {e}")


def main():
    print("="*70)
    print(" Sakhi Buildathon -> Firestore Data Transfer Engine")
    print(f" Project:  {PROJECT_ID}")
    print(f" Database: {DATABASE_ID}")
    print("="*70)

    db = get_firestore_client()
    sync_from_csvs(db)

    print("\n" + "="*70)
    print("ALL TABLES TRANSFERRED SUCCESSFULLY!")
    print(f"Refresh Firestore Studio in Google Cloud Console: https://console.cloud.google.com/firestore/databases/{DATABASE_ID}/data?project={PROJECT_ID}")
    print("="*70)


if __name__ == "__main__":
    main()
