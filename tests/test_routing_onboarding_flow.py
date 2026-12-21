import httpx
import json
import random
import sys
import os
sys.path.insert(0, os.path.abspath("."))
from dotenv import load_dotenv
load_dotenv()

BASE = "http://127.0.0.1:8000"

def run_tests():
    # Reset any lingering triage state for 7207180691 so Test 1 starts fresh
    try:
        import asyncio
        from modules.user_profile import get_user_by_phone
        from modules.lead_manager import _update_chat_state
        async def reset_state():
            user = await get_user_by_phone("7207180691")
            if user:
                await _update_chat_state(user["user_id"], {"waiting_for_triage_reply": False, "escalation_trigger": None})
        asyncio.run(reset_state())
    except Exception as e:
        print(f"State reset warning: {e}")

    # TEST 1: Registered Patient (7207180691) says "hi"
    print("\n==========================================")
    print("TEST 1: Patient 7207180691 says 'hi'")
    print("==========================================")
    r = httpx.post(f"{BASE}/sakhi/chat", json={"phone_number": "7207180691", "message": "hi"}, timeout=30)
    print(f"Status: {r.status_code}")
    data = r.json()
    rep = data.get('reply', '')
    print(f"Reply: {rep.encode('ascii', 'ignore').decode('ascii')}")
    print(f"Route: {data.get('route')}")
    print(f"Mode: {data.get('mode')}")
    assert data.get("route") == "post-care", f"Expected post-care, got {data.get('route')}"
    assert data.get("mode") == "post_care_greeting"

    # TEST 2: Patient 7207180691 reports a symptom
    print("\n==========================================")
    print("TEST 2: Patient 7207180691 says 'I have fever'")
    print("==========================================")
    r = httpx.post(f"{BASE}/sakhi/chat", json={"phone_number": "7207180691", "message": "I have fever"}, timeout=30)
    print(f"Status: {r.status_code}")
    data = r.json()
    rep = data.get('reply', '')
    print(f"Reply: {rep.encode('ascii', 'ignore').decode('ascii')}")
    print(f"Route: {data.get('route')}")
    print(f"Mode: {data.get('mode')}")
    assert data.get("route") == "post-care"

    # TEST 3: Brand New User (Not in sakhi_users, not in clinic)
    rand_suffix = random.randint(10000000, 99999999)
    new_phone = f"91{rand_suffix}"
    print("\n==========================================")
    print(f"TEST 3: New User {new_phone} Onboarding Flow")
    print("==========================================")
    r = httpx.post(f"{BASE}/sakhi/chat", json={"phone_number": new_phone, "message": "Hello"}, timeout=30)
    step1_reply = r.json().get('reply', '')
    print(f"Step 1 (First Contact) Reply: {step1_reply.encode('ascii', 'ignore').decode('ascii')}")
    print(f"Mode: {r.json().get('mode')}")
    assert r.json().get("mode") == "onboarding"
    assert "What should I call you?" in r.json().get("reply", "")

    # Step 2: Send invalid name (a question)
    r = httpx.post(f"{BASE}/sakhi/chat", json={"phone_number": new_phone, "message": "What is IVF?"}, timeout=30)
    step2_reply = r.json().get('reply', '')
    print(f"Step 2 (Question instead of name) Reply: {step2_reply.encode('ascii', 'ignore').decode('ascii')}")
    assert r.json().get("mode") == "onboarding"

    # Step 3: Provide Name
    r = httpx.post(f"{BASE}/sakhi/chat", json={"phone_number": new_phone, "message": "My name is Deepthi"}, timeout=30)
    step3_reply = r.json().get('reply', '')
    print(f"Step 3 (Name provided) Reply: {step3_reply.encode('ascii', 'ignore').decode('ascii')}")
    assert r.json().get("mode") == "onboarding_complete"
    assert "Deepthi" in r.json().get("reply", "")

    # Step 4: Now ask a medical question as an onboarded NON-patient
    r = httpx.post(f"{BASE}/sakhi/chat", json={"phone_number": new_phone, "message": "What is IVF?"}, timeout=30)
    step4_reply = r.json().get('reply', '')
    print(f"Step 4 (General Question) Reply: {step4_reply[:120].encode('ascii', 'ignore').decode('ascii')}...")
    print(f"Route: {r.json().get('route')}")
    # Non-patients MUST be in pre-care!
    assert r.json().get("route") != "post-care", f"Expected pre-care or general, got {r.json().get('route')}"

    print("\n>>> ALL TESTS PASSED SUCCESSFULLY! <<<")

if __name__ == "__main__":
    run_tests()
