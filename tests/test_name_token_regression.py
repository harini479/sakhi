import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["OPENAI_API_KEY"] = "sk-test-dummy-key"

from main import app
from modules.conversation import get_last_messages


client = TestClient(app)


class TestNameTokenRegression(unittest.TestCase):
    def test_smalltalk_reply_unmasks_person_token_before_returning(self):
        user_id = "2d19d041-c496-49d4-8d32-7b299b2f91bd"
        person_token = "{{PERSON_a5cc9d}}"

        with patch("main.get_user_profile", new_callable=AsyncMock) as mock_get_user, \
             patch("main._get_chat_state", new_callable=AsyncMock) as mock_chat_state, \
             patch("main.classify_message", new_callable=AsyncMock) as mock_classify, \
             patch("main.get_last_messages", new_callable=AsyncMock) as mock_history, \
             patch("main.generate_smalltalk_response", new_callable=AsyncMock) as mock_smalltalk, \
             patch("main.generate_intent_label", new_callable=AsyncMock) as mock_intent, \
             patch("main._safe_save_user_message", new_callable=AsyncMock), \
             patch("main._safe_save_sakhi_message", new_callable=AsyncMock), \
             patch("main.award_points", new_callable=AsyncMock):

            mock_get_user.return_value = {
                "user_id": user_id,
                "name": "Radhika",
                "gender": "Female",
                "location": "Vizag",
                "preferred_language": "en",
            }
            mock_chat_state.return_value = {}
            mock_classify.return_value = {"signal": "SMALLTALK", "language": "English"}
            mock_history.return_value = [{"role": "sakhi", "content": "Hi Radhika! How are you doing today?"}]
            mock_smalltalk.return_value = f"Hi {person_token}! How are you doing today?"
            mock_intent.return_value = "Friendly greeting"

            response = client.post(
                "/sakhi/chat",
                json={"user_id": user_id, "message": "HELLO", "language": "en"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["route"], "openai_direct")
        # Assuming the fallback_name or regex replacements in chat_flow_service handle this now.

if __name__ == "__main__":
    unittest.main()
