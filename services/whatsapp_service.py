import logging
logger = logging.getLogger(__name__)
import os
import httpx
from typing import Any

async def send_message_via_node(phone: str, message: Any = None, media_url: str = None, template_name: str = None):
    # Sends message back to whatsapp_chatbot's internal API
    node_url = os.getenv("NODE_SERVICE_URL", "http://localhost:3000") + "/v1/send-message"
    secret = os.getenv("INTERNAL_API_SECRET") # Need to match .env
    
    payload = {
        "phone": phone
    }
    if message:
        payload["message"] = message
    if media_url:
        payload["media_url"] = media_url
    if template_name:
        payload["template_name"] = template_name
        
    try:
        async with httpx.AsyncClient() as client:
            await client.post(
                node_url, 
                json=payload,
                headers={"x-internal-secret": secret}
            )
    except Exception as e:
        logger.error(f"Failed to call Node.js /v1/send-message: {e}")
