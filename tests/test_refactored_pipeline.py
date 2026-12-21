import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
import asyncio
from unittest.mock import AsyncMock, patch

from services.hospital_message_builder import build_hospital_detail_card
from services.idempotency import check_and_record_message_id
from modules.clinical_rule_search import evaluate_rule_confidence, is_emergency_rule
from services.post_care_service import process_symptom_track


def test_hospital_detail_card_whatsapp_link():
    """Verify hospital card provides direct WhatsApp link and removes booking button."""
    mock_hospital = {
        "name": "Apollo Cradle Jubilee Hills",
        "address": "Road No. 2, Banjara Hills, Hyderabad",
        "rating": 4.8,
        "totalRatings": 450,
        "isOpen": True,
        "phoneNumber": "+91 98765 43210",
        "url": "https://maps.google.com/?cid=12345"
    }

    card = build_hospital_detail_card(mock_hospital)
    assert card["type"] == "text"
    body = card["text"]["body"]
    
    assert "Apollo Cradle Jubilee Hills" in body
    assert "wa.me/919876543210" in body
    assert "WhatsApp Automation:" in body
    # Ensure no old booking buttons
    assert "interactive" not in card


def test_webhook_idempotency_deduplication():
    """Verify duplicate message IDs are dropped without re-processing."""
    msg_id = "test_wamid_unique_12345"
    
    # First call -> New message (False = not a duplicate)
    assert check_and_record_message_id(msg_id) is False
    
    # Second call with same message_id -> Duplicate detected (True = duplicate)
    assert check_and_record_message_id(msg_id) is True
    
    # Another unique message -> New message
    assert check_and_record_message_id("different_wamid_67890") is False


def test_clinical_rule_confidence_and_emergency():
    """Verify DB-grounded clinical rule evaluation logic."""
    # Emergency rule from DB
    emergency_rule = {
        "id": "rule_1",
        "emergency_flag": True,
        "provisional_answer": "Severe bleeding requires emergency care",
        "similarity": 0.85
    }
    best, conf = evaluate_rule_confidence([emergency_rule])
    assert conf == "high"
    assert is_emergency_rule(best) is True

    # Safe rule from DB
    safe_rule = {
        "id": "rule_2",
        "emergency_flag": False,
        "provisional_answer": "Mild cramping is common after embryo transfer",
        "similarity": 0.78
    }
    best_safe, conf_safe = evaluate_rule_confidence([safe_rule])
    assert conf_safe == "high"
    assert is_emergency_rule(best_safe) is False

    # No rule matched in DB
    best_none, conf_none = evaluate_rule_confidence([])
    assert conf_none == "none"
    assert best_none is None


@pytest.mark.asyncio
async def test_symptom_track_escalates_on_no_data():
    """Verify process_symptom_track directly escalates when DB returns no rules."""
    with patch("supabase_client.async_supabase_rpc", new_callable=AsyncMock) as mock_rpc, \
         patch("supabase_client.async_supabase_select", new_callable=AsyncMock) as mock_select, \
         patch("services.post_care_service.async_generate_embedding", new_callable=AsyncMock) as mock_emb:
        
        mock_emb.return_value = [0.1] * 1536
        mock_rpc.return_value = []
        mock_select.return_value = []
        
        res = await process_symptom_track(
            user_id="user_123",
            message="I have unusual throat itching",
            department="Fertility",
            treatment_stage="Post-IUI"
        )
        
        assert res["mode"] == "escalation"
        assert "escalation" in res["intent"]


@pytest.mark.asyncio
async def test_symptom_track_emergency_flag_from_db():
    """Verify process_symptom_track directly returns emergency mode when DB rule has emergency_flag=True."""
    emergency_db_rule = [{
        "id": "rule_emerg_1",
        "emergency_flag": True,
        "final_answer": "Go to hospital immediately",
        "similarity": 0.89
    }]
    
    with patch("supabase_client.async_supabase_rpc", new_callable=AsyncMock) as mock_rpc, \
         patch("services.post_care_service.async_generate_embedding", new_callable=AsyncMock) as mock_emb:
        
        mock_emb.return_value = [0.1] * 1536
        mock_rpc.return_value = emergency_db_rule
        
        res = await process_symptom_track(
            user_id="user_123",
            message="I am having heavy bleeding with fever",
            department="Fertility",
            treatment_stage="Post-OPU"
        )
        
        assert res["mode"] == "emergency"
        assert res["intent"] == "emergency"
        assert "doctor" in res["reply"].lower() or "hospital" in res["reply"].lower()
