import logging
import json
import re
from typing import Dict, Any

from openai import AsyncOpenAI
import httpx
import os

logger = logging.getLogger(__name__)

_api_key = os.getenv("OPENAI_API_KEY")
if not _api_key:
    logger.warning("OPENAI_API_KEY missing in intent_extractor")

_openai_http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    timeout=httpx.Timeout(30.0, connect=5.0),
)

client = AsyncOpenAI(
    api_key=_api_key,
    http_client=_openai_http_client,
)

SYSTEM_PROMPT = """
You are a highly precise medical named entity recognition and intent classification system.
Your job is to extract medical entities from the user's message and determine their primary intent.
DO NOT answer the user's question.

Extract the following:
1. "primary_intent": Must be exactly one of: "treatment_inquiry", "symptom_report" (use for symptoms, side effects, and medication issues), or "general_question".
2. "treatments_mentioned": An array of treatment, surgery, or procedure names mentioned (e.g., ["IVF", "knee surgery"]). If none, return [].
3. "symptoms_mentioned": An array of symptoms, physical discomforts, side effects, or medication issues mentioned (e.g., ["nausea", "pain", "missed dose", "bleeding"]). If none, return [].

OUTPUT FORMAT:
Return ONLY a valid JSON object matching this schema exactly:
{
  "primary_intent": "string",
  "treatments_mentioned": ["string"],
  "symptoms_mentioned": ["string"]
}
"""

async def extract_entities_and_intent(message: str) -> Dict[str, Any]:
    """
    Extracts intents, treatments, and symptoms from the user's message.
    """
    default_response = {
        "primary_intent": "general_question",
        "treatments_mentioned": [],
        "symptoms_mentioned": []
    }
    
    if not message or not message.strip():
        return default_response
        
    try:
        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": message},
            ],
            temperature=0.0,
            response_format={"type": "json_object"}
        )
        
        raw_content = response.choices[0].message.content.strip()
        parsed = json.loads(raw_content)
        
        # Ensure schema matches
        return {
            "primary_intent": parsed.get("primary_intent", "general_question"),
            "treatments_mentioned": parsed.get("treatments_mentioned", []),
            "symptoms_mentioned": parsed.get("symptoms_mentioned", [])
        }
    except Exception as e:
        logger.error(f"Error in extract_entities_and_intent: {e}")
        return default_response
