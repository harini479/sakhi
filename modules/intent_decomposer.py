# modules/intent_decomposer.py
"""
Intent Decomposition Layer — Splits multi-intent patient messages
into individual intents (max 3) for independent processing.
"""
import json
import logging
from typing import Optional

from openai import AsyncOpenAI
from modules.concurrency import guarded_llm_call

logger = logging.getLogger(__name__)

# Re-use the existing OpenAI client from response_builder
import os
import httpx

_api_key = os.getenv("OPENAI_API_KEY")
_openai_http = httpx.AsyncClient(
    limits=httpx.Limits(max_keepalive_connections=50, max_connections=200),
    timeout=httpx.Timeout(30.0, connect=5.0),
)
_client = AsyncOpenAI(api_key=_api_key, http_client=_openai_http)

MAX_INTENTS = 3

DECOMPOSITION_PROMPT = """You are a clinical message analyzer for a post-care medical companion.

Your task: Analyze the patient's message and decompose it into separate medical intents/concerns.

Rules:
1. Each intent should be a distinct medical concern, symptom, or question.
2. Return at most 3 intents. If there are more than 3, return exactly 3 and set "too_many" to true.
3. If the message contains only ONE concern, return a list with that single intent.
4. Greetings, pleasantries, and thank-yous are NOT intents — ignore them.
5. Keep each intent as a concise, clear statement of the concern.

Return ONLY a JSON object:
{"intents": ["intent 1", "intent 2", ...], "too_many": false}
"""


async def decompose_intents(
    message: str,
    history: Optional[list[dict]] = None,
) -> dict:
    """
    Splits a patient message into individual intents.

    Returns:
        {
            "intents": ["Can I eat mango?", "I have fever"],
            "too_many": False,
            "error": None
        }
    """
    # Fast path: very short messages are almost always single-intent
    word_count = len(message.split())
    if word_count <= 8:
        return {"intents": [message], "too_many": False, "error": None}

    try:
        # Build context from history if available
        context_str = ""
        if history:
            recent = history[-3:]  # Only last 3 for decomposition
            context_str = "Recent conversation:\n" + "\n".join([
                f"{'Patient' if m.get('role') == 'user' else 'Sakhi'}: {m.get('content', '')}"
                for m in recent
            ]) + "\n\n"

        completion = await guarded_llm_call(_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": DECOMPOSITION_PROMPT},
                {"role": "user", "content": context_str + "Patient message: " + message},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
            max_tokens=200,
        ))

        data = json.loads(completion.choices[0].message.content)
        intents = data.get("intents", [message])
        too_many = data.get("too_many", False)

        # Enforce max
        if len(intents) > MAX_INTENTS:
            intents = intents[:MAX_INTENTS]
            too_many = True

        # Never return empty
        if not intents:
            intents = [message]

        return {"intents": intents, "too_many": too_many, "error": None}

    except Exception as e:
        logger.error(f"Intent decomposition error: {e}")
        # Fail safe: treat entire message as single intent
        return {"intents": [message], "too_many": False, "error": str(e)}


TOO_MANY_INTENTS_MESSAGE = (
    "I noticed you have several questions. "
    "To give you the most accurate guidance, "
    "could you please focus on your most important concern first? "
    "I'll be happy to address the others one at a time."
)
