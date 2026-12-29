import logging
logger = logging.getLogger(__name__)
import os
import httpx
from typing import Any

async def send_message_via_node(
    phone: str,
    message: Any = None,
    media_url: str = None,
    template_name: str = None,
    template_lang: str = None,
    template_components: list = None,
):
    # Sends message back to whatsapp_chatbot's internal API
    node_url = os.getenv("NODE_SERVICE_URL", "http://localhost:3000") + "/v1/send-message"
    secret = os.getenv("INTERNAL_API_SECRET") # Need to match .env
    
    payload = {
        "phone": phone
    }
    if message:
        if isinstance(message, str):
            payload["message"] = {"type": "text", "text": {"body": message}}
        else:
            payload["message"] = message
    if media_url:
        payload["media_url"] = media_url
    if template_name:
        payload["template_name"] = template_name
        if template_lang:
            payload["template_lang"] = template_lang
        if template_components:
            payload["template_components"] = template_components
        
    headers = {}
    if secret:
        headers["x-internal-secret"] = secret

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                node_url, 
                json=payload,
                headers=headers
            )
            logger.info(f"[WHATSAPP SERVICE] Dispatched to Node.js ({node_url}) for {phone}, Status: {resp.status_code}")
    except Exception as e:
        logger.error(f"Failed to call Node.js /v1/send-message: {e}")
