# tests/test_onboarding_validation.py
import httpx
import random
import sys

BASE_URL = "http://127.0.0.1:8000/sakhi/chat"

# Using a longer timeout to allow for LLM and embedding generation latency
TIMEOUT = 30.0

def test_validation_flow():
    # 1. Generate a unique phone number for testing
    phone = f"99{random.randint(10000000, 99999999)}"
    print(f"Starting test for new phone number: {phone}")

    # 2. Register user
    print("\n--- Step 1: Initial Trigger ---")
    resp = httpx.post(BASE_URL, json={"message": "Hello", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply}")
    assert "What should I call you?" in reply
    assert data.get("mode") == "onboarding"

    # 3. Test Invalid Name (Query)
    print("\n--- Step 2: Send Invalid Name ('What is IVF?') ---")
    resp = httpx.post(BASE_URL, json={"message": "What is IVF?", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply}")
    assert "Yeah, I will answer it but first of all" in reply
    assert data.get("mode") == "onboarding"

    # 4. Test Valid Conversational Name
    print("\n--- Step 3: Send Conversational Name ('My name is Deepthi') ---")
    resp = httpx.post(BASE_URL, json={"message": "My name is Deepthi", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply}")
    assert "Nice to meet you, Deepthi!" in reply
    assert data.get("mode") == "onboarding"

    # 5. Test Invalid Gender (Query)
    print("\n--- Step 4: Send Invalid Gender ('Where is the clinic?') ---")
    resp = httpx.post(BASE_URL, json={"message": "Where is the clinic?", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply}")
    assert "Yeah, I will answer it but first of all" in reply
    assert "Can you let me know your gender" in reply
    assert data.get("mode") == "onboarding"

    # 6. Test Valid Conversational/Tinglish Gender
    print("\n--- Step 5: Send Conversational Gender ('nenu female') ---")
    resp = httpx.post(BASE_URL, json={"message": "nenu female", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply}")
    assert "what's your location" in reply
    assert data.get("mode") == "onboarding"

    # 7. Test Invalid Location (Query)
    print("\n--- Step 6: Send Invalid Location ('How to cure infertility?') ---")
    resp = httpx.post(BASE_URL, json={"message": "How to cure infertility?", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply}")
    assert "Yeah, I will answer it but first of all" in reply
    assert "what's your location (City/Town)?" in reply
    assert data.get("mode") == "onboarding"

    # 8. Test Valid Conversational/Tinglish Location
    print("\n--- Step 7: Send Conversational Location ('Vizag lo untanu') ---")
    resp = httpx.post(BASE_URL, json={"message": "Vizag lo untanu", "phone_number": phone}, timeout=TIMEOUT)
    print(f"Status: {resp.status_code}")
    data = resp.json()
    reply = data.get("reply", "").encode('ascii', 'ignore').decode('ascii')
    print(f"Reply: {reply[:150]}...")
    assert "You are all setup." in reply
    assert data.get("mode") == "onboarding_complete"

    print("\nAll validation and LLM-extraction test cases passed successfully!")

if __name__ == "__main__":
    try:
        test_validation_flow()
    except Exception as e:
        print(f"\nTest failed: {e}")
        sys.exit(1)
