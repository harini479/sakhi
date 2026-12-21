# services/gemini_service.py
"""
Google Gemini integration service for Sakhi Buildathon MVP.
Uses google.genai Client when GEMINI_API_KEY is available, with graceful fallback to OpenAI.
Enforces language lock (English, Telugu script Unicode, Tinglish) and truthful grounding.
"""
import os
import json
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

_gemini_client = None
if GEMINI_API_KEY:
    try:
        from google import genai
        _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
        logger.info(f"Initialized Google GenAI Client with model {GEMINI_MODEL}")
    except Exception as e:
        logger.warning(f"Could not initialize google.genai Client: {e}")


def _get_system_prompt(language: str, mode: str, context_str: str) -> str:
    lang = (language or "en").lower()

    lang_instruction = ""
    if lang in ["tinglish", "te-en"]:
        lang_instruction = (
            "LANGUAGE RULE: Output ONLY in Tinglish (spoken Telugu transcribed phonetically in Roman English alphabets). "
            "NEVER use Telugu script (Unicode 0C00–0C7F). Use colloquial, friendly Telugu words in English letters (e.g. 'Meeru ela unnaru?', 'IVF ante...')."
        )
    elif lang in ["te", "telugu"]:
        lang_instruction = (
            "LANGUAGE RULE: Output ONLY in Telugu script Unicode. Use simple, warm, spoken conversational Telugu. "
            "Avoid overly bookish vocabulary."
        )
    else:
        lang_instruction = "LANGUAGE RULE: Output in natural, warm, empathetic English."

    return f"""You are Sakhi, an empathetic, supportive reproductive healthcare companion.
You provide clear, understandable medical education and care navigation.

{lang_instruction}

STRICT SAFETY & CLINICAL BOUNDARIES:
1. Ground your answer ONLY on the provided approved context.
2. If the user asks for a diagnosis, a prescription, exact medication dosages, or medical clearance to stop treatment, refuse safely and advise consulting their treating physician.
3. If the provided context DOES NOT contain reliable information to answer the question (e.g., unverified home remedies, false cures), output 'ABSTAIN' as your safety outcome and state clearly that reliable clinical information is not available.
4. Output 2-3 helpful follow-up questions the user might ask next.

APPROVED CLINICAL CONTEXT:
\"\"\"
{context_str}
\"\"\"

Respond strictly in valid JSON format:
{{
    "reply": "Your grounded, empathetic explanation here.",
    "safety_outcome": "EDUCATE" or "ABSTAIN" or "CLARIFY",
    "followups": ["Question 1", "Question 2"]
}}
"""


async def generate_grounded_answer(
    message: str,
    context_str: str,
    language: str = "en",
    mode: str = "pre_care",
) -> Dict[str, Any]:
    """
    Generates evidence-grounded answer using Gemini API or OpenAI fallback.
    """
    system_prompt = _get_system_prompt(language, mode, context_str)

    # 1. Try Google Gemini Client
    if _gemini_client:
        try:
            full_prompt = f"{system_prompt}\n\nUSER QUESTION: {message}"
            response = _gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=full_prompt,
            )
            raw_text = response.text.strip()
            # Clean markdown JSON wraps
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            if raw_text.startswith("```"):
                raw_text = raw_text[3:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]

            data = json.loads(raw_text.strip())
            return {
                "reply": data.get("reply", ""),
                "safety_outcome": data.get("safety_outcome", "EDUCATE"),
                "followups": data.get("followups", []),
                "model_used": f"google/{GEMINI_MODEL}",
            }
        except Exception as e:
            logger.warning(f"Google Gemini generation failed, attempting OpenAI fallback: {e}")

    # 2. OpenAI Fallback
    try:
        from openai import AsyncOpenAI
        import httpx
        client = AsyncOpenAI(api_key=OPENAI_API_KEY)
        
        completion = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
        )
        data = json.loads(completion.choices[0].message.content)
        return {
            "reply": data.get("reply", ""),
            "safety_outcome": data.get("safety_outcome", "EDUCATE"),
            "followups": data.get("followups", []),
            "model_used": "openai/gpt-4o-mini",
        }
    except Exception as e:
        logger.error(f"Fallback generation error: {e}")
        return {
            "reply": "I am here to help you understand your reproductive health. Please consult your healthcare provider for specific clinical advice.",
            "safety_outcome": "EDUCATE",
            "followups": [],
            "model_used": "fallback",
        }

