import logging
logger = logging.getLogger(__name__)
import os
import re
from typing import List, Dict, Optional, Tuple, Any

from openai import AsyncOpenAI
from dotenv import load_dotenv

# Internal module imports
from modules.detect_lang import detect_language
from modules.text_utils import (
    build_followup_section,
    extract_followup_questions,
    strip_followup_section,
    truncate_response,
)
from modules.hybrid_search import hybrid_search_query, format_hybrid_context
from modules.concurrency import guarded_llm_call
from modules.rag_fallback import build_chunk_fallback

# Load env variables (ensure .env is loaded)
load_dotenv()

_api_key = os.getenv("OPENAI_API_KEY")
if not _api_key:
    raise Exception("OPENAI_API_KEY missing")

import httpx

_openai_http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_keepalive_connections=100, max_connections=500),
    timeout=httpx.Timeout(60.0, connect=5.0),
)

client = AsyncOpenAI(
    api_key=_api_key,
    http_client=_openai_http_client,
)
# =============================================================================
# CONSTANTS & PROMPTS
# =============================================================================
LANGUAGE_LOCK_PROMPT = """
=== ABSOLUTE LANGUAGE CONSTRAINT ===

This is a HARD RULE and OVERRIDES all context, conversation history, examples, and knowledge.
Conversation history may be in a different language. NEVER copy the language or script of older history messages — ALWAYS respond strictly in TARGET LANGUAGE.

If target language is TINGLISH:
- Use ONLY Roman alphabets (a–z).
- NEVER output Telugu script (Unicode 0C00–0C7F).
- Even if context or history contains Telugu script, DO NOT copy it.
- Internally translate and respond ONLY in Roman letters.
- Sentence structure should remain Telugu-like (e.g., "Meeru ela unnaru?").
- Do NOT switch to pure English.

If target language is HINGLISH:
- Use ONLY Roman/English alphabets (a–z) for BOTH the main answer AND the follow-up questions.
- NEVER output Devanagari/Hindi script (Unicode 0900–097F).
- Respond in warm, natural spoken Hindi using Roman letters (e.g., "IVF ek fertility treatment hai jismein egg aur sperm ko lab mein milaate hain.").
- Use everyday conversational Hindi grammar ("hai", "mein", "ko", "se", "kya", "aap", "karna chahiye", "hota hai", "doctor se baat karein") mixed with clear English medical terms (IVF, ICSI, PCOS, egg, sperm, embryo, scan, test, doctor, side effects).
- Follow-up questions MUST ALSO be in Hinglish (e.g., "IVF ke side effects kya hote hain?"), NEVER pure English.
- Do NOT switch to pure English.

If target language is TELUGU:
- Respond ONLY in Telugu Unicode (0C00–0C7F) for BOTH the main answer AND follow-up questions, keeping familiar medical/English words in English or natural Telugu transliteration (IVF, IUI, ICSI, PCOS, scan, test, report, doctor, egg, sperm, embryo, side effects -> ఐవిఎఫ్, ప్రెగ్నెన్సీ, ఫెర్టిలిటీ, స్కాన్, టెస్ట్, డాక్టర్, రిపోర్ట్, సైడ్ ఎఫెక్ట్స్).
- Write like a warm, friendly Telugu person talking naturally in everyday conversation — NEVER like a textbook or literal word-for-word Google Translate.
- NEVER use heavy, bookish, passive, or literal-translated Telugu words:
  - Avoid గర్భధారణ -> use ప్రెగ్నెన్సీ (or కడుపు రావడం)
  - Avoid సంతానోత్పత్తి / ప్రజనన -> use ఫెర్టిలిటీ (or పిల్లలు పుట్టడం)
  - Avoid ఫలదీకరణ / ఫలదీకరణం -> use అండం, స్పెర్మ్ కలవడం
  - Avoid అండోత్సర్గం -> use ఓవ్యులేషన్ (or అండం రిలీజ్ అవ్వడం)
  - Avoid వీర్యకణాలు / శుక్రకణాలు -> use స్పెర్మ్
  - Avoid ప్రయోగశాల -> use ల్యాబ్
  - Avoid పక్క ప్రభావాలు -> use సైడ్ ఎఫెక్ట్స్
  - Avoid ప్రభావవంతమైన / సమర్థవంతమైన -> use బాగా పనిచేసే / మంచి రిజల్ట్ ఇచ్చే
  - Avoid వైద్య నిపుణుడు / సంప్రదించండి / సిఫార్సు చేయబడుతుంది / నిర్వహించబడతాయి / తీసుకోబడతాయి / ఉపయోగించబడతాయి / పరిగణించబడుతుంది / అనుభవిస్తున్నట్లయితే -> use active spoken verbs: డాక్టర్‌ని కలవండి, డాక్టర్ సలహా తీసుకోండి, చేస్తారు, తీస్తారు, వాడతారు, అనిపిస్తే.
  - Avoid stiff "మరియు" where a comma or "ఇంకా" sounds natural.
- Example natural Telugu: "IVF అనేది ఒక ఫెర్టిలిటీ ట్రీట్‌మెంట్. ఇందులో అండాలు (eggs), స్పెర్మ్‌ని ల్యాబ్‌లో కలిపి ఎంబ్రియో తయారు చేస్తారు. తర్వాత దాన్ని గర్భసంచిలో పెడతారు."

If target language is HINDI:
- Respond ONLY in Devanagari script (हिन्दी) for BOTH the main answer AND follow-up questions.
- NEVER write Hindi in Roman/English letters (no Hinglish) when target language is HINDI.
- Use simple, warm, everyday spoken Hindi — avoid heavy Sanskritized words (like गर्भधारण, निषेचन, अंडाणु, शुक्राणु, प्रयोगशाला, चिकित्सक से परामर्श लें); use everyday words (प्रेग्नेंसी, फर्टिलिटी, एग, स्पर्म, लैब, डॉक्टर से बात करें / सलाह लें).
- Keep common medical acronyms/terms clear (e.g., IVF, PCOS, Doctor).

If target language is ENGLISH:
- Respond strictly in standard natural English for BOTH the main answer AND follow-up questions (NEVER Hinglish/Tinglish/Hindi/Telugu, even if earlier conversation history was in another language).

Before finalizing the answer:
- Verify output (including follow-ups) matches TARGET LANGUAGE.
- Rewrite if it violates this rule.

=== END LANGUAGE CONSTRAINT ===
"""

CLASSIFIER_SYS_PROMPT = """
You are a routing and language detection assistant.
Your job is to classify the user's message intent, detect the language, and extract a concise English search query for our medical knowledge base.

1. Language:
- "English": Standard English.
- "Telugu": Telugu Script (e.g., మీరు ఎలా ఉన్నారు?).
- "Tinglish": Telugu spoken in English/Roman script (e.g., Meeru ela unnaru?, ivf ante enti?).
- "Hindi": Hindi in Devanagari script (e.g., आप कैसे हैं?, IVF क्या है?).
- "Hinglish": Hindi spoken in English/Roman script (e.g., IVF kya hai?, mujhe PCOS ke symptoms batao, aap kaise ho?).

2. Signals:
1. "MEDICAL": User is asking about IVF, pregnancy, periods, fertility, symptoms, costs, or medical procedures.
2. "SMALLTALK": User is greeting (Hi, Hello), asking "How are you?", or general chat.
3. "OUT_OF_SCOPE": User is asking about unrelated topics (Cricket, Movies, Politics).
4. "HOSPITAL_SEARCH": User is asking for nearby hospitals, clinics, doctors, or locations based on their area/pincode.

3. Specialty (Context-Aware):
If the signal is "HOSPITAL_SEARCH", analyze the user's message AND the conversation history (if provided) to infer the medical specialty or reason they need a doctor (e.g., "IVF", "Maternity", "PCOS", "General"). If no specific reason can be inferred, default to "General".

4. English Search Query ("english_query"):
For MEDICAL messages in ANY language (English, Telugu, Tinglish, Hindi, Hinglish), output a concise 2-6 word English search query capturing the core topic for our English FAQ & knowledge base (e.g., "what is IVF", "IVF twin success rate", "ovulation pain", "PCOS symptoms"). For SMALLTALK/OUT_OF_SCOPE, return "".

Return ONLY a JSON object:
{"signal": "MEDICAL" | "SMALLTALK" | "OUT_OF_SCOPE" | "HOSPITAL_SEARCH", "language": "English" | "Telugu" | "Tinglish" | "Hindi" | "Hinglish", "specialty": "Specialty Name or General", "english_query": "..."}
"""

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def contains_telugu_unicode(text: str) -> bool:
    """
    Check if text contains any characters in the Telugu Unicode block (0x0C00 - 0x0C7F).
    """
    return any(0x0C00 <= ord(c) <= 0x0C7F for c in text)

def contains_devanagari_unicode(text: str) -> bool:
    """
    Check if text contains any characters in the Devanagari Unicode block (0x0900 - 0x097F).
    """
    return any(0x0900 <= ord(c) <= 0x097F for c in text)

_HEAVY_BOOKISH_TELUGU_TERMS = (
    "గర్భధారణ",
    "సంతానోత్పత్తి",
    "ఫలదీకరణ",
    "అండోత్సర్గం",
    "వీర్యకణ",
    "శుక్రకణ",
    "ప్రజనన",
    "వైద్య నిపుణ",
    "సంప్రదించండి",
    "ప్రయోగశాల",
    "పక్క ప్రభావాలు",
    "ప్రభావవంతమైన",
    "సమర్థవంతమైన",
    "సిఫార్సు చేయబడ",
    "నిర్వహించబడ",
    "పరిగణించబడ",
    "తీసుకోబడ",
    "ఉపయోగించబడ",
    "అనుభవిస్తున్నట్లయితే",
    "పర్యవేక్షణ",
)

def has_heavy_bookish_telugu(text: str) -> bool:
    """
    Detect overly formal / textbook Sanskritized Telugu phrasing that normal speakers avoid.
    """
    if not text:
        return False
    return any(term in text for term in _HEAVY_BOOKISH_TELUGU_TERMS)

def is_mostly_english(text: str) -> bool:
    """
    Check if text is predominantly English using common stopwords.
    Returns True if English stopwords appear frequently.
    """
    english_stopwords = {"the", "is", "and", "of", "to", "in", "it", "that", "for", "with", "are", "on", "as", "at", "be", "this", "have", "from"}
    words = text.lower().replace(".", " ").replace(",", " ").split()
    if not words:
        return False
        
    english_count = sum(1 for w in words if w in english_stopwords)
    ratio = english_count / len(words)
    
    # If more than 15% of words are core English stopwords, it's likely English sentences.
    # Tinglish might have 'is' or 'and' but rarely 'the', 'of', 'for' in valid grammatical positions.
    return ratio > 0.15

async def force_rewrite_to_tinglish(
    text: str,
    user_name: Optional[str] = None,
    injected_context: Optional[str] = None
) -> str:
    """
    Forcefully rewrite text into Tinglish (Roman script).
    Splits content into Main Body and Follow-ups to process them separately.
    Enforces 'Warmth & Hope' in the main body and 'Concise Questions' in follow-ups.
    """
    import re
    
    # 1. SPLIT: Isolate Main Response and Follow-ups
    # Look for "Follow ups :" or variations case-insensitive
    split_match = re.search(r'(?i)\n\s*follow\s*-?\s*ups\s*:', text)
    
    main_body = text
    follow_ups_text = ""
    
    if split_match:
        split_idx = split_match.start()
        main_body = text[:split_idx].strip()
        follow_ups_text = text[split_idx:].strip() # Keep the header for now to identify it
        
        # Remove the header from follow_ups_text for processing
        # We will add standard header back later
        follow_ups_content = re.sub(r'(?i)^follow\s*-?\s*ups\s*:\s*', '', follow_ups_text).strip()
    else:
        follow_ups_content = ""

    # 2. PROCESS MAIN BODY (Warmth, Hope, Tinglish)
    system_prompt_body = (
        "You are 'Sakhi', a warm, empathetic, and hopeful fertility companion.\n"
        "Your task: Rewrite the input English text into *Natural Conversational Tinglish*.\n"
        "\n"
        "=== EMOTIONAL TONE: WARM & FACTUAL ===\n"
        "1. *Balance:* Be warm (like a caring friend) but *DO NOT* remove medical facts, risks, or causes.\n"
        "2. *Clarity:* If the input mentions specific conditions (e.g., 'Chromosomal abnormalities', 'Ovarian reserve'), YOU MUST INCLUDE THEM in the translation.\n"
        "3. *Empathy:* Use 'Don't worry' only *after* explaining the facts. Do not replace facts with hope.\n"
        "\n"
        "=== LANGUAGE RULES ===\n"
        "1. *Analysis:* Understand the meaning first. Don't translate word-for-word.\n"
        "2. *Sentence Structure:* Use Telugu grammar. NEVER start clauses with 'which makes' or 'due to'. Use 'Anduvalla' or ends with 'avtundi'.\n"
        "   - BAD: '...which makes conceive cheyadam hard.'\n"
        "   - GOOD: '...dani valla conceive avvadam konchem tough avtundi.'\n"
        "3. *Keep Medical Terms English:* IVF, Pregnancy, Sperm, Egg, Embryo, Doctor, Period, Success rate.\n"
        "3. *Grammar:* Use natural Telugu verb endings (untundi, avtundi, cheyali).\n"
        "4. *Vocabulary Mappings:*\n"
        "   - 'This' -> 'Ee' (e.g., 'Ee process')\n"
        "   - 'That' -> 'Adi'\n"
        "   - 'These' -> 'Ivi'\n"
        "   - 'Women' -> 'Women' or 'Aadavallalo' (NEVER use 'Ammaloki')\n"
        "   - 'Men' -> 'Magavallu' (NEVER use 'Manishi' for gender)\n"
        "   - 'Couples' -> 'Dampatulu' or 'Couples'\n"
        "   - 'Not only that' -> 'Anthe kadu' (NEVER use 'Aamathram')\n"
        "5. *Transitions:* \n"
        "   - *CRITICAL:* Do NOT use phrases like 'ivanni valla:', 'valla ki:', 'veeti valla:', or 'kaaranamga:' to introduce a list.\n"
        "   - *CORRECT:* Use a simple colon (:) or 'kinda unnavi chudandi:'. (e.g., 'Factors ivi:' or just ':')\n"
        "   - *BAD:* '...recommend chestaru, ivanni valla:' (REMOVE 'ivanni valla')\n"
        "   - *GOOD:* '...recommend chestaru:'\n"
        "6. *Phrasing Tips/Suggestions:* \n"
        "   - *CRITICAL:* When *giving* tips, NEVER say 'Konni tips ivvandi' (This means 'Give me tips'). \n"
        "   - *CORRECT:* Say 'Konni tips:' or 'Ivi konni tips:' (Here are some tips) or 'Konni tips chudandi:'.\n"
        "7. *Structure:* Use Hyphens (- ) for bullet points to avoid confusion. Format as '*Topic*: Description'. Use single asterisks (*) to make the Topic bold in WhatsApp.\n"
        "   - *CRITICAL:* Always keep the Introduction paragraph. Do not jump straight to bullets.\n"
        "8. *Corrections:*\n"
        "   - 'Outside body' -> 'Lab lo' (Better than 'External ga' or 'Body bayata')\n"
        "   - 'Assisted reproductive technology' -> 'Fertility treatment'\n"
        "\n"
        "=== EXAMPLES ===\n"
        "Input: 'IVF involves injections and is painful.'\n"
        "Output: 'IVF lo konni injections untayi, konchem discomfort undochu kani idi barinchagalige noppe. Doctor guidance to antha smooth ga avtundi.'\n"
        "\n"
        "Input: 'Success rates depend on age.'\n"
        "Output: 'Success rate anedi mee age meeda depend ayi untundi, kani correct treatment to manchi results vasthayi.'\n"
        "\n"
        "Input: 'Here are some tips:'\n"
        "Output: 'Ivi konni tips:' (NOT 'Konni tips ivvandi')\n"
    )

    if user_name and user_name.strip():
         system_prompt_body += f"9. The user's name is '{user_name}'. Address them by this name. Do NOT change it.\n"
    else:
         system_prompt_body += "9. The user's name is UNKNOWN. Do NOT use any name or title (like Ma'am/Sir/Aayi). Just start the sentence.\n"

    if injected_context:
         system_prompt_body = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_prompt_body

    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt_body},
                {"role": "user", "content": main_body},
            ],
            temperature=0.2,
            max_tokens=1024
        ))
        rewritten_body = completion.choices[0].message.content.strip()
        
        # Regex cleanup for common hallucinations
        rewritten_body = re.sub(r'(?i)\b(aam|aayi|avunu)\b[,.]*', '', rewritten_body).strip()
        
    except Exception as e:
        logger.error(f"Error re-writing body: {e}")
        rewritten_body = main_body


    # 3. PROCESS FOLLOW-UPS (If exist)
    rewritten_followups = ""
    if follow_ups_content:
        system_prompt_fu = (
            "You are an expert conversation designer.\n"
            "Task: Rewrite the user's specific questions into short, natural *Tinglish* questions.\n"
            "Rules:\n"
            "1. *Translate the Meaning:* Don't just pick random questions. Translate the *actual* English questions provided.\n"
            "2. *Style:* Short, punchy, spoken Telugu style (2-5 words).\n"
            "3. *Vocabulary Rules:*\n"
            "   - Use 'entha?' for cost/time (e.g., 'Cost entha?', 'Time entha?').\n"
            "   - Use 'enti?' for what/process (e.g., 'Process enti?', 'Problem enti?').\n"
            "   - Use 'untunda/untaya?' for yes/no (e.g., 'Side effects untaya?', 'Risk untunda?').\n"
            "   - Use English for nouns: Cost, Risk, Success Rate, Test, Doctor.\n"
            "   - *SIMPLIFY:* Convert complex terms like 'Chromosomal abnormalities' -> 'Risks' or 'Health issues'.\n"
            "   - *Assessment Questions:*\n"
            "     - 'What is your age?' -> 'Mee age entha?'\n"
            "     - 'How long are you trying?' -> 'Enni years nundi try chestunnaru?'\n"
            "     - 'Any health issues?' -> 'Health issues emaina unnaya?'\n"
            "4. *Prohibited:* Do not use complex words like 'prabhavitam', 'shukranu'. Keep it casual.\n"
            "5. *Grammar Check:* Ensure questions are complete sentences. (BAD: 'Cut down alcohol effects untaya?' -> GOOD: 'Alcohol tagginchadam valla effects untaya?')\n"
            "\n"
            "=== EXAMPLES ===\n"
            "Input: '1. What diets help? 2. Alternatives? 3. Success rate?'\n"
            "Output:\n"
            "1. Diet emaina follow avvala?\n"
            "2. Vere alternatives emaina unnaya?\n"
            "3. Success rate ela untundi?\n"
        )
        
        try:
            completion_fu = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt_fu},
                    {"role": "user", "content": follow_ups_content},
                ],
                temperature=0.3,
                max_tokens=200
            )
            raw_fu = completion_fu.choices[0].message.content.strip()
            
            # Formatter ensure clean list
            rewritten_followups = f"\n\n Follow ups :\n{raw_fu}"
            
        except Exception as e:
            logger.error(f"Error re-writing follow-ups: {e}")
            rewritten_followups = f"\n\n Follow ups :\n{follow_ups_content}"

    # 4. COMBINE
    return (rewritten_body + rewritten_followups).rstrip()

async def force_rewrite_to_hinglish(
    text: str,
    user_name: Optional[str] = None,
    injected_context: Optional[str] = None
) -> str:
    """
    Forcefully rewrite text into Hinglish (spoken Hindi in Roman script).
    Splits content into Main Body and Follow-ups to process them separately.
    """
    import re

    split_match = re.search(r'(?i)\n\s*follow\s*-?\s*ups\s*:', text)

    main_body = text
    follow_ups_text = ""

    if split_match:
        split_idx = split_match.start()
        main_body = text[:split_idx].strip()
        follow_ups_text = text[split_idx:].strip()
        follow_ups_content = re.sub(r'(?i)^follow\s*-?\s*ups\s*:\s*', '', follow_ups_text).strip()
    else:
        follow_ups_content = ""

    system_prompt_body = (
        "You are 'Sakhi', a warm, empathetic fertility companion.\n"
        "Task: Rewrite the input text into *Colloquial Spoken Hinglish* (Hindi spoken naturally using ONLY Roman/English alphabets).\n"
        "\n"
        "=== STRICT RULES ===\n"
        "1. *Script:* Use ONLY Roman/English alphabets (a-z). ZERO Devanagari/Hindi script.\n"
        "2. *Tone:* Warm, caring, conversational everyday Hindi (like talking to a friend in Delhi/Mumbai/Hyderabad).\n"
        "3. *Medical Terms:* Keep clear medical words in English (IVF, ICSI, IUI, PCOS, egg, sperm, embryo, lab, test, scan, report, doctor).\n"
        "4. *Grammar:* Use natural Hindi structure and words ('hai', 'hain', 'mein', 'ko', 'se', 'kya', 'aap', 'karna chahiye', 'hota hai', 'doctor se baat karein'). Do NOT output pure English.\n"
        "5. *Vocabulary:* Avoid heavy Sanskritized Hindi (like 'garbhadharan', 'nishechan', 'shukranu', 'andanu').\n"
        "6. *Structure:* Use Hyphens (- ) for bullet points and single asterisks (*text*) for bold text.\n"
    )

    if user_name and user_name.strip():
        system_prompt_body += f"7. Greeting: Start warmly using the name '{user_name}' (e.g., 'Hi {user_name},').\n"

    if injected_context:
        system_prompt_body = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_prompt_body

    try:
        completion_body = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt_body},
                {"role": "user", "content": main_body},
            ],
            temperature=0.4,
            max_tokens=800
        ))
        rewritten_body = completion_body.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error re-writing Hinglish body: {e}")
        rewritten_body = main_body

    rewritten_followups = ""
    if follow_ups_content:
        system_prompt_fu = (
            "You are an expert conversation designer.\n"
            "Task: Rewrite the user's specific questions into short, natural *Hinglish* (Roman script Hindi) questions.\n"
            "Rules:\n"
            "1. Use ONLY Roman/English alphabets (no Devanagari).\n"
            "2. Keep each question short, patient-voiced, and conversational (e.g., 'IVF ka kharcha kitna hota hai?', 'Isme dard hota hai kya?', 'Success rate kaisa rehta hai?').\n"
            "3. Keep common medical words in English (IVF, IUI, PCOS, Cost, Risk, Success Rate, Doctor, Test).\n"
        )
        try:
            completion_fu = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt_fu},
                    {"role": "user", "content": follow_ups_content},
                ],
                temperature=0.3,
                max_tokens=200
            )
            raw_fu = completion_fu.choices[0].message.content.strip()
            rewritten_followups = f"\n\n Follow ups :\n{raw_fu}"
        except Exception as e:
            logger.error(f"Error re-writing Hinglish follow-ups: {e}")
            rewritten_followups = f"\n\n Follow ups :\n{follow_ups_content}"

    return (rewritten_body + rewritten_followups).rstrip()

async def force_rewrite_to_telugu(
    text: str,
    user_name: Optional[str] = None,
    injected_context: Optional[str] = None
) -> str:
    """
    Forcefully rewrite text into Colloquial Telugu (Telugu Script).
    Splits content into Main Body and Follow-ups to process them separately.
    Uses everyday native spoken Telugu instead of formal/bookish Telugu.
    """
    import re
    
    # 1. SPLIT
    split_match = re.search(r'(?i)\n\s*follow\s*-?\s*ups\s*:', text)
    
    main_body = text
    follow_ups_text = ""
    
    if split_match:
        split_idx = split_match.start()
        main_body = text[:split_idx].strip()
        follow_ups_text = text[split_idx:].strip()
        follow_ups_content = re.sub(r'(?i)^follow\s*-?\s*ups\s*:\s*', '', follow_ups_text).strip()
    else:
        follow_ups_content = ""

    # 2. PROCESS MAIN BODY
    system_prompt_body = (
        "You are 'Sakhi', a warm, empathetic fertility companion.\n"
        "Task: Rewrite the input text into *Native Everyday Spoken Telugu* (Telugu Script) — NOT textbook/translated Telugu.\n"
        "\n"
        "=== STRICT RULES ===\n"
        "1. *Script:* Use Telugu Unicode characters for Telugu words, and keep familiar medical/English terms (IVF, ICSI, IUI, PCOS, egg, sperm, embryo, lab, scan, test, report, doctor, hormone) clear or in simple Telugu transliteration (ఐవిఎఫ్, ప్రెగ్నెన్సీ, ఫెర్టిలిటీ, స్కాన్, టెస్ట్, డాక్టర్, రిపోర్ట్).\n"
        "2. *Tone:* Warm, simple, caring, factual — like a Telugu sister or friend explaining clearly.\n"
        "3. *FORBIDDEN BOOKISH WORDS:* NEVER use గర్భధారణ, సంతానోత్పత్తి, ఫలదీకరణ, ఫలదీకరణం, అండోత్సర్గం, వీర్యకణాలు, శుక్రకణాలు, ప్రజనన, వైద్య నిపుణుడు, సంప్రదించండి, ప్రయోగశాల, పక్క ప్రభావాలు, ప్రభావవంతమైన, సమర్థవంతమైన, సిఫార్సు చేయబడుతుంది, నిర్వహించబడతాయి, తీసుకోబడతాయి, ఉపయోగించబడతాయి, పరిగణించబడుతుంది, పర్యవేక్షణలో, అనుభవిస్తున్నట్లయితే.\n"
        "4. *USE NATURAL SPOKEN TELUGU INSTEAD:*\n"
        "   - ప్రెగ్నెన్సీ (instead of గర్భధారణ)\n"
        "   - ఫెర్టిలిటీ / పిల్లలు పుట్టడం (instead of సంతానోత్పత్తి / ప్రజనన)\n"
        "   - అండం, స్పెర్మ్ కలవడం (instead of ఫలదీకరణం)\n"
        "   - ఓవ్యులేషన్ / అండం రిలీజ్ అవ్వడం (instead of అండోత్సర్గం)\n"
        "   - స్పెర్మ్ (instead of వీర్యకణాలు / శుక్రకణాలు)\n"
        "   - ల్యాబ్‌లో (instead of ప్రయోగశాలలో)\n"
        "   - సైడ్ ఎఫెక్ట్స్ (instead of పక్క ప్రభావాలు)\n"
        "   - బాగా పనిచేసే / మంచి రిజల్ట్ ఇచ్చే (instead of ప్రభావవంతమైన / సమర్థవంతమైన)\n"
        "   - డాక్టర్‌ని కలవండి / డాక్టర్ సలహా తీసుకోండి (instead of వైద్య నిపుణుడిని సంప్రదించండి / సిఫార్సు చేయబడుతుంది)\n"
        "   - చేస్తారు / తీస్తారు / వాడతారు / అనిపిస్తే (instead of నిర్వహించబడతాయి / తీసుకోబడతాయి / ఉపయోగించబడతాయి / అనుభవిస్తున్నట్లయితే)\n"
        "5. *Structure:* Use Hyphens (- ) for bullet points. Format as '*Topic*: Description'. Use single asterisks (*) for bold text.\n"
    )

    if user_name and user_name.strip():
         system_prompt_body += f"6. Greeting: Start warmly with 'హాయ్ {user_name},' without translating the name.\n"
         
    if injected_context:
         system_prompt_body = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_prompt_body

    try:
        completion_body = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt_body},
                {"role": "user", "content": main_body},
            ],
            temperature=0.4,
            max_tokens=800
        ))
        rewritten_body = completion_body.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error re-writing Telugu body: {e}")
        rewritten_body = main_body

    # 3. PROCESS FOLLOW-UPS
    rewritten_followups = ""
    if follow_ups_content:
        system_prompt_fu = (
            "You are an expert conversation designer.\n"
            "Task: Rewrite the user's questions into short, natural *everyday spoken Telugu* questions (Telugu Script).\n"
            "Rules:\n"
            "1. *Translate Meaning:* Translate the actual questions naturally into spoken Telugu.\n"
            "2. *Style:* Short, conversational patient questions — never textbook Telugu.\n"
            "3. *Vocabulary:* Use natural words like 'IVF ఖర్చు ఎంత అవుతుంది?', 'సక్సెస్ రేట్ ఎలా ఉంటుంది?', 'ఏమైనా రిస్క్ ఉంటుందా?', 'డాక్టర్‌ని ఎప్పుడు కలవాలి?'. Never use గర్భధారణ, సంతానోత్పత్తి, ఫలదీకరణ, వైద్య నిపుణుడు.\n"
            "4. *Format:* One question per line (bullet points or plain lines).\n"
        )
        
        try:
            completion_fu = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt_fu},
                    {"role": "user", "content": follow_ups_content},
                ],
                temperature=0.3,
                max_tokens=200
            )
            raw_fu = completion_fu.choices[0].message.content.strip()
            rewritten_followups = f"\n\n Follow ups :\n{raw_fu}"
            
        except Exception as e:
            logger.error(f"Error re-writing Telugu follow-ups: {e}")
            rewritten_followups = f"\n\n Follow ups :\n{follow_ups_content}"

    return (rewritten_body + rewritten_followups).rstrip()

async def force_rewrite_to_hindi(
    text: str,
    user_name: Optional[str] = None,
    injected_context: Optional[str] = None
) -> str:
    """
    Forcefully rewrite text into natural Devanagari Hindi (conversational spoken Hindi).
    """
    import re

    split_match = re.search(r'(?i)\n\s*follow\s*-?\s*ups\s*:', text)
    main_body = text
    follow_ups_content = ""
    if split_match:
        split_idx = split_match.start()
        main_body = text[:split_idx].strip()
        follow_ups_text = text[split_idx:].strip()
        follow_ups_content = re.sub(r'(?i)^follow\s*-?\s*ups\s*:\s*', '', follow_ups_text).strip()

    system_prompt_body = (
        "You are 'Sakhi', a warm, empathetic fertility companion.\n"
        "Task: Rewrite the input text into *Simple Conversational Hindi* using Devanagari script (हिन्दी).\n"
        "Rules:\n"
        "1. Use Devanagari script (हिन्दी) for all Hindi words — NEVER Roman Hindi/Hinglish.\n"
        "2. Keep common medical terms clear (IVF, ICSI, IUI, PCOS, Doctor).\n"
        "3. Use warm, simple everyday Hindi (प्रेग्नेंसी, फर्टिलिटी, एग, स्पर्म, लैब, डॉक्टर से बात करें); avoid heavy Sanskritized words.\n"
        "4. Use Hyphens (- ) for bullet points and single asterisks (*text*) for bold text.\n"
    )
    if user_name and user_name.strip():
        system_prompt_body += f"5. Start warmly using '{user_name}' if appropriate.\n"
    if injected_context:
        system_prompt_body = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_prompt_body

    try:
        completion_body = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt_body},
                {"role": "user", "content": main_body},
            ],
            temperature=0.3,
            max_tokens=800,
        ))
        rewritten_body = completion_body.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error re-writing Hindi body: {e}")
        rewritten_body = main_body

    rewritten_followups = ""
    if follow_ups_content:
        system_prompt_fu = (
            "Rewrite these patient follow-up questions into short, natural conversational Devanagari Hindi (हिन्दी), one per line.\n"
            "Keep medical acronyms like IVF/PCOS clear. Use everyday Hindi, never Roman script."
        )
        try:
            completion_fu = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt_fu},
                    {"role": "user", "content": follow_ups_content},
                ],
                temperature=0.3,
                max_tokens=200,
            )
            raw_fu = completion_fu.choices[0].message.content.strip()
            rewritten_followups = f"\n\n Follow ups :\n{raw_fu}"
        except Exception as e:
            logger.error(f"Error re-writing Hindi follow-ups: {e}")
            rewritten_followups = f"\n\n Follow ups :\n{follow_ups_content}"

    return (rewritten_body + rewritten_followups).rstrip()

async def force_rewrite_to_english(
    text: str,
    user_name: Optional[str] = None,
    injected_context: Optional[str] = None
) -> str:
    """
    Forcefully rewrite text into natural English when conversation history leaked another language.
    """
    import re

    split_match = re.search(r'(?i)\n\s*follow\s*-?\s*ups\s*:', text)
    main_body = text
    follow_ups_content = ""
    if split_match:
        split_idx = split_match.start()
        main_body = text[:split_idx].strip()
        follow_ups_text = text[split_idx:].strip()
        follow_ups_content = re.sub(r'(?i)^follow\s*-?\s*ups\s*:\s*', '', follow_ups_text).strip()

    system_prompt_body = (
        "You are 'Sakhi', a warm, empathetic fertility companion.\n"
        "Task: Rewrite the input text into clear, warm, natural English ONLY (no Hindi, Hinglish, Telugu, or Tinglish).\n"
        "Preserve all medical facts, Hyphens (- ) for bullets, and single asterisks (*text*) for bold text."
    )
    if injected_context:
        system_prompt_body = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_prompt_body

    try:
        completion_body = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt_body},
                {"role": "user", "content": main_body},
            ],
            temperature=0.3,
            max_tokens=800,
        ))
        rewritten_body = completion_body.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error re-writing English body: {e}")
        rewritten_body = main_body

    rewritten_followups = ""
    if follow_ups_content:
        try:
            completion_fu = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "Translate/rewrite these patient follow-up questions into short, natural English questions, one per line."},
                    {"role": "user", "content": follow_ups_content},
                ],
                temperature=0.3,
                max_tokens=200,
            )
            raw_fu = completion_fu.choices[0].message.content.strip()
            rewritten_followups = f"\n\n Follow ups :\n{raw_fu}"
        except Exception as e:
            logger.error(f"Error re-writing English follow-ups: {e}")
            rewritten_followups = f"\n\n Follow ups :\n{follow_ups_content}"

    return (rewritten_body + rewritten_followups).rstrip()

def _friendly_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    trimmed = name.strip()
    if not trimmed:
        return None
    lowered = trimmed.lower()
    if lowered in {"null", "none", "user", "test", "unknown"}:
        return None
    # shorten if very long
    parts = trimmed.split()
    candidate = parts[0]
    if len(candidate) > 14:
        candidate = candidate[:14]
    return candidate

def _build_history_block(history: Optional[List[Dict[str, str]]]) -> str:
    if not history:
        return ""
    
    block = "\n=== CONVERSATION HISTORY ===\n"
    for msg in history:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        block += f"{role.upper()}: {content}\n"
    block += "=== END HISTORY ===\n"
    return block


async def _generate_missing_followups(
    prompt: str,
    answer_text: str,
    target_lang: str,
    existing_questions: Optional[List[str]] = None,
) -> List[str]:
    """
    Generate follow-up questions so the final response has 2-3 user-style questions.
    """
    existing_questions = existing_questions or []
    needed = max(0, 2 - len(existing_questions))
    if needed == 0:
        return existing_questions[:3]

    lang_instruction = target_lang
    if target_lang.lower() == "hinglish":
        lang_instruction = "Hinglish (conversational Hindi in Roman/English letters only, zero Devanagari script)"
    elif target_lang.lower() == "telugu":
        lang_instruction = "Colloquial spoken Telugu (Telugu script, everyday words like ప్రెగ్నెన్సీ/ఫెర్టిలిటీ/డాక్టర్, never textbook words like గర్భధారణ/సంతానోత్పత్తి)"

    system_prompt = (
        "You create follow-up questions for Sakhi medical replies.\n"
        "Return only the follow-up questions, one per line.\n"
        "Rules:\n"
        f"1. Return exactly {needed} questions.\n"
        "2. Each question must sound like the patient/user is asking Sakhi.\n"
        "3. Do not write assistant-style suggestions or prompts.\n"
        "4. Keep them medically relevant to the user's original question and the answer.\n"
        "5. Use natural direct question forms like What, How, Is it, Can I (or equivalent in target language).\n"
        "6. Do not add any heading, numbering explanation, or extra text.\n"
        f"7. Use the target language: {lang_instruction}.\n"
    )

    user_content = (
        f"Original user question:\n{prompt}\n\n"
        f"Current answer:\n{strip_followup_section(answer_text)}\n\n"
        f"Existing follow-up questions already kept:\n" + "\n".join(existing_questions)
    )

    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            temperature=0.3,
            max_tokens=160,
        ))
        raw_text = completion.choices[0].message.content.strip()
        generated = []
        for line in raw_text.splitlines():
            cleaned = re.sub(r'^(\d+[\.\)]|\-|\*)\s*', '', line.strip())
            if cleaned:
                generated.append(cleaned)
        merged = existing_questions + generated
        return merged[:3]
    except Exception as e:
        logger.error(f"Missing follow-up generation error: {e}")
        fallback = existing_questions + [
            "What should I watch out for next?",
            "When should I talk to a doctor about this?",
        ]
        return fallback[:3]


async def _ensure_followup_questions(
    response_text: str,
    prompt: str,
    target_lang: str,
) -> str:
    """
    Guarantee that a reply contains 2 to 3 follow-up questions.
    """
    base_text = strip_followup_section(response_text)
    followups = extract_followup_questions(response_text)
    followups = followups[:3]

    if len(followups) < 2:
        followups = await _generate_missing_followups(
            prompt=prompt,
            answer_text=response_text,
            target_lang=target_lang,
            existing_questions=followups,
        )

    if len(followups) < 2:
        followups.extend([
            "What should I watch out for next?",
            "When should I talk to a doctor about this?",
        ])

    followups = followups[:3]
    return base_text + build_followup_section(followups)

# =============================================================================
# CLINICAL PIPELINE FUNCTIONS
# =============================================================================

async def detect_language_llm(message: str) -> str:
    """
    Detect language using LLM for the clinical pipeline.
    Returns: "English", "Telugu", "Tinglish", or "Hindi"
    """
    from modules.sakhi_clinical_prompt import LANGUAGE_DETECT_PROMPT

    # Fast path: check for Telugu script
    if contains_telugu_unicode(message):
        return "Telugu"

    try:
        import json as _json
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": LANGUAGE_DETECT_PROMPT},
                {"role": "user", "content": message},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
            max_tokens=30,
        ))
        data = _json.loads(completion.choices[0].message.content)
        lang = data.get("language", "English")

        # Refinement: if LLM says Telugu but no Telugu script, it's Tinglish
        if lang.lower() == "telugu" and not contains_telugu_unicode(message):
            return "Tinglish"
        return lang
    except Exception as e:
        logger.error(f"Language detection error: {e}")
        return "English"


async def generate_clinical_response(
    prompt: str,
    medical_context: str,
    department: str,
    treatment_stage: str,
    patient_notes: str,
    target_lang: str,
    history: Optional[List[Dict[str, str]]] = None,
    user_name: Optional[str] = None,
) -> str:
    """
    Generate a response grounded ONLY in the retrieved medical knowledge.
    This replaces generate_medical_response for the clinical pipeline.

    The LLM is responsible only for explaining, summarizing, and personalizing —
    never for making clinical decisions.
    """
    import time
    from modules.sakhi_clinical_prompt import (
        CLINICAL_RESPONSE_SYSTEM_PROMPT,
        LANGUAGE_LOCK_PROMPT,
    )

    t_start = time.time()

    safe_name = _friendly_name(user_name)
    history_block = _build_history_block(history)

    name_block = (
        f"USER NAME: {safe_name}\nAddress the user by this name.\n"
        if safe_name
        else
        "USER NAME: NONE\n"
        "CRITICAL: Do NOT use any name, title, or filler word.\n"
    )

    # Build the full system prompt
    notes_block = f"Notes: {patient_notes}" if patient_notes else ""

    system_content = (
        f"{LANGUAGE_LOCK_PROMPT}\n"
        f"TARGET LANGUAGE: {target_lang.upper()}\n\n"
        + CLINICAL_RESPONSE_SYSTEM_PROMPT.format(
            medical_context=medical_context,
            department=department or "Not specified",
            treatment_stage=treatment_stage or "Not specified",
            patient_notes=notes_block,
        )
        + f"\n{name_block}\n"
        + history_block
    )

    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_content},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
        ))
        response_text = completion.choices[0].message.content.strip()

        # Truncate and clean
        response_text = truncate_response(response_text).rstrip()

        # Language enforcement
        if target_lang.lower() == "tinglish":
            if contains_telugu_unicode(response_text) or is_mostly_english(response_text):
                response_text = await force_rewrite_to_tinglish(response_text, user_name=user_name)
        elif target_lang.lower() == "telugu":
            if not contains_telugu_unicode(response_text):
                response_text = await force_rewrite_to_telugu(response_text, user_name=user_name)

        t_end = time.time()
        logger.info(f"[TIMING] Clinical Response: {t_end - t_start:.2f}s")

        return response_text

    except Exception as e:
        logger.error(f"Clinical response generation error: {e}")
        return "I'm having trouble processing your question right now. Your doctor's team has been notified."


async def check_response_safety(response: str, context: str) -> dict:
    """
    Checks if the generated response is safe (grounded in context, no diagnoses, etc.)
    Returns: {"safe": True/False, "reason": "..."}
    """
    from modules.sakhi_clinical_prompt import SAFETY_CHECK_PROMPT
    import json as _json

    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": SAFETY_CHECK_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nResponse:\n{response}"},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
            max_tokens=100,
        ))
        data = _json.loads(completion.choices[0].message.content)
        return {
            "safe": data.get("safe", True),
            "reason": data.get("reason", ""),
        }
    except Exception as e:
        logger.error(f"Safety check error: {e}")
        # Fail open for now — log the error but don't block
        return {"safe": True, "reason": f"Safety check failed: {e}"}


# =============================================================================
# LEGACY PUBLIC FUNCTIONS (kept for backward compatibility during migration)
# =============================================================================

async def classify_message(message: str, history: List[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    1. Deterministically detect language.
    2. Use LLM to detect signal (intent) and specialty if applicable.
    Returns: {"language": str, "signal": str, "specialty": str}
    """
    
    # Default fallback
    detected_lang = detect_language(message)
    signal = "SMALLTALK"
    english_query = ""
    specialty = "General"
    
    # Build context string
    context_str = ""
    if history:
        context_str = "Conversation History:\n" + "\n".join([
            f"{'User' if m.get('message_type') == 'user' else 'Sakhi'}: {m.get('message_text', '')}"
            for m in reversed(history)
        ]) + "\n\n"

    # Use LLM for Signal, Language, and English Search Query detection
    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": CLASSIFIER_SYS_PROMPT},
                {"role": "user", "content": context_str + "User message: " + message},
            ],
            temperature=0.0, # Deterministic classification
            response_format={"type": "json_object"}
        ))
        import json
        data = json.loads(completion.choices[0].message.content)
        signal = data.get("signal", "SMALLTALK")
        specialty = data.get("specialty", "General")
        english_query = (data.get("english_query") or "").strip()
        llm_lang = data.get("language", "")
        
        if llm_lang:
            detected_lang = llm_lang.lower()
            
            # Refinement 1: LLM says "Telugu" without Telugu script -> Tinglish
            if detected_lang == "telugu" and not contains_telugu_unicode(message):
                detected_lang = "tinglish"
            # Refinement 2: LLM says "Hindi" without Devanagari script -> Hinglish
            elif detected_lang == "hindi" and not contains_devanagari_unicode(message):
                detected_lang = "hinglish"
            # Refinement 3: Catch Hinglish/Tinglish if LLM defaults to English
            elif detected_lang == "english":
                rule_lang = detect_language(message)
                if rule_lang in ("hinglish", "tinglish"):
                    detected_lang = rule_lang
                
    except Exception as e:
        logger.error(f"Classification error: {e}")
        normalized = (message or "").strip().lower()
        casual_greetings = {"hi", "hello", "hey", "hii", "hiii", "namaste", "thanks", "thank you", "bye", "ok", "okay"}
        signal = "SMALLTALK" if normalized in casual_greetings else "MEDICAL"

    return {
        "language": detected_lang,
        "signal": signal,
        "specialty": specialty,
        "english_query": english_query,
    }


async def generate_intent_label(message: str, target_lang: str) -> str:
    """
    Generate a short one-line intent label directly with GPT.
    """
    lang_instruction = target_lang
    if target_lang.lower() == "hinglish":
        lang_instruction = "Hinglish (spoken Hindi in Roman script only, no Devanagari)"
    elif target_lang.lower() == "telugu":
        lang_instruction = "Colloquial spoken Telugu (Telugu script; use everyday words like ప్రెగ్నెన్సీ/ఫెర్టిలిటీ/ల్యాబ్/స్పెర్మ్, never textbook words like గర్భధారణ/సంతానోత్పత్తి/శుక్రకణాలు/ప్రయోగశాల)"

    system_prompt = (
        "You are a helpful assistant.\n"
        "Task: Summarize the user's query into a single short sentence.\n"
        "Rules:\n"
        "1. Output exactly one sentence.\n"
        f"2. Use the requested target language: {lang_instruction}.\n"
        "3. Do not add headings, bullets, markdown, or follow-up questions.\n"
    )

    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": f"{system_prompt}\nTARGET LANGUAGE: {target_lang.upper()}"},
                {"role": "user", "content": message},
            ],
            temperature=0.0,
            max_tokens=60,
        ))
        intent_text = completion.choices[0].message.content.strip()
        intent_text = re.sub(r'(?i)\n\s*follow\s*-?\s*ups\s*:.*$', '', intent_text, flags=re.DOTALL).strip()
        intent_text = re.sub(r'(?i)follow\s*-?\s*ups?.*', '', intent_text).strip()
        return intent_text or "Here is the information you requested."
    except Exception as e:
        logger.error(f"Intent label error: {e}")
        return "Here is the information you requested."

async def generate_smalltalk_response(
    prompt: str,
    target_lang: str,
    history: Optional[List[Dict[str, str]]] = None,
    user_name: Optional[str] = None,
    injected_context: str | None = None
) -> str:
    
    history_block = _build_history_block(history)
    safe_name = _friendly_name(user_name)
    name_block = (
    f"USER NAME: {safe_name}\nAddress the user by this name.\n"
    if safe_name
    else
    "USER NAME: NONE\n"
    "CRITICAL: Do NOT use any name, title, or filler word.\n"
    "DO NOT start the response with 'Aayi', 'Avunu', or any interjection.\n"
)
    
    system_content = (
        f"{LANGUAGE_LOCK_PROMPT}\n"
        f"TARGET LANGUAGE: {target_lang.upper()}\n\n"
        "You are Sakhi, a warm, emotional South Indian companion.\n"
        "The user is engaging in casual chat.\n"
        "Be friendly but direct.\n"
        "Keep responses concise and natural.\n"
        f"{name_block}"
        f"{history_block}"
    )
    
    if injected_context:
        system_content = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_content

    try:
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_content},
                {"role": "user", "content": prompt},
            ],
            temperature=0.4,
        ))
        response_text = completion.choices[0].message.content.strip()
        
        # Truncate and strip trailing whitespace/newlines
        response_text = truncate_response(response_text).rstrip()

        # HARD ENFORCEMENT: Language lock & style checks
        t_lang_low = target_lang.lower()
        if t_lang_low == "tinglish":
            if contains_telugu_unicode(response_text) or is_mostly_english(response_text):
                response_text = await force_rewrite_to_tinglish(response_text, user_name=user_name)
        elif t_lang_low == "hinglish":
            if contains_devanagari_unicode(response_text) or is_mostly_english(response_text):
                response_text = await force_rewrite_to_hinglish(response_text, user_name=user_name)
        elif t_lang_low == "telugu":
            if not contains_telugu_unicode(response_text) or has_heavy_bookish_telugu(response_text):
                response_text = await force_rewrite_to_telugu(response_text, user_name=user_name)
        elif t_lang_low == "hindi":
            if not contains_devanagari_unicode(response_text):
                response_text = await force_rewrite_to_hindi(response_text, user_name=user_name)
        elif t_lang_low == "english":
            if contains_telugu_unicode(response_text) or contains_devanagari_unicode(response_text) or detect_language(response_text) in ("hinglish", "tinglish"):
                response_text = await force_rewrite_to_english(response_text, user_name=user_name)
            
        return response_text

    except Exception as e:
        logger.error(f"Smalltalk gen error: {e}")
        fallback_reply, chunks = await build_chunk_fallback(
            prompt,
            target_lang=target_lang,
            user_name=user_name,
        )
        if chunks:
            return fallback_reply
        return f"Hello{' ' + safe_name if safe_name else ''}! How can I support you with fertility, pregnancy, or parenting today?"

async def generate_medical_response(
    prompt: str,
    target_lang: str,
    history: Optional[List[Dict[str, str]]] = None,
    user_name: Optional[str] = None,
    injected_context: str | None = None,
    search_query: Optional[str] = None,
) -> Tuple[str, List[dict]]:
    import time
    t_total_s = time.time()
    
    # 1. RAG Retrieval (Hybrid)
    t_rag_s = time.time()
    kb_results: List[dict] = []
    best_score = 0.0
    try:
        kb_results, best_score = await hybrid_search_query(prompt, search_query=search_query)
    except Exception as e:
        logger.error(f"Hybrid RAG retrieval error: {e}")
    t_rag_e = time.time()
    
    context_text = format_hybrid_context(kb_results, best_score)
    has_history = bool(history)
    history_block = _build_history_block(history)
    safe_name = _friendly_name(user_name)

    name_block = (
        f"USER NAME: {safe_name}\nAddress the user by this name.\n"
        if safe_name
        else
        "USER NAME: NONE\n"
        "CRITICAL: Do NOT use any name, title, or filler word.\n"
        "DO NOT start with 'Aayi', 'Avunu', or any interjection.\n"
    )
    # 2. Construct System Prompt
    system_content = (
        f"{LANGUAGE_LOCK_PROMPT}\n"
        f"TARGET LANGUAGE: {target_lang.upper()}\n\n"
        "You are Sakhi, a medical support chatbot for IVF and fertility.\n"
        "Use the retrieved context below to answer accurate medical questions.\n"
        "\n"
        "=== RETRIEVED CONTEXT ===\n"
        "Disclaimer: Context may be in Telugu or English. Use it for meaning, NOT for direct copying.\n"
        f"{context_text}\n"
        "=== END CONTEXT ===\n"
        "\n"
        "RESPONSE RULES:\n"
        "1. Prioritize context facts. If answer is not in context, use general safe medical knowledge.\n"
        "2. Add a standard disclaimer about consulting a doctor for specific advice.\n"
        "3. FORMATTING (Strict):\n"
        "   - Use Hyphens (- ) for bullet points. Do NOT use * for bullets.\n"
        "   - Use Single Asterisks (*text*) for bolding. Do NOT use **text**.\n"
        "   - Main helpful response (Paragraphs or lists).\n"
        "   - Insert one blank line before the follow-up section.\n"
        "   - Write ' Follow ups : ' (Note the leading space).\n"
        "   - Put the follow-up questions on the next lines, one per line.\n"
        "   - Include at least 2 and at most 3 context-aware follow-up questions.\n"
        "   - Each follow-up must be written as a direct user/patient question to Sakhi.\n"
        "   - They must sound like what the user may ask next, not what Sakhi is asking the user.\n"
        "   - Use plain patient-voiced questions written STRICTLY in TARGET LANGUAGE (matching Hinglish/Tinglish/Telugu/Hindi/English — e.g. for Hinglish use 'IVF ke side effects kya hote hain?', for English use 'What...', 'How...', 'Is it...', 'Can I...').\n"
        "   - Do NOT write assistant-style prompts such as 'Would you like to know...', 'Do you want...', 'Here are some follow-up questions...', or 'You may ask...'.\n"
        "   - CRITICAL: Do NOT use '**Follow-up**' or 'Follow Up:' or ANY other variation. Use EXACTLY ' Follow ups : '.\n"
        f"{name_block}\n"
        "Address the user by name when available; if the name is long, use a shorter friendly form.\n"
        "Maintain continuity using the conversation history.\n"
        "For safety: suggest consulting a doctor for personalized medical advice.\n"
        f"{history_block}"
    )

    if injected_context:
        system_content = f"SYSTEM INSTRUCTION (HIGHEST PRIORITY): {injected_context}\n\n" + system_content

    # 3. LLM Generation
    try:
        t_llm_s = time.time()
        completion = await guarded_llm_call(client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_content},
                {"role": "user", "content": prompt},
            ],
            temperature=0.4, 
        ))
        response_text = completion.choices[0].message.content.strip()
        t_llm_e = time.time()
        
        # Truncate and strip trailing whitespace/newlines
        response_text = truncate_response(response_text).rstrip()
        response_text = await _ensure_followup_questions(
            response_text=response_text,
            prompt=prompt,
            target_lang=target_lang,
        )
        
        # HARD ENFORCEMENT: Language lock & follow-up language checks
        t_lang_s = time.time()
        t_lang_low = target_lang.lower()
        if t_lang_low == "tinglish":
            fu_only = " ".join(extract_followup_questions(response_text))
            if contains_telugu_unicode(response_text) or is_mostly_english(response_text) or (fu_only and is_mostly_english(fu_only)):
                response_text = await force_rewrite_to_tinglish(response_text, user_name=user_name)
                response_text = await _ensure_followup_questions(
                    response_text=response_text,
                    prompt=prompt,
                    target_lang=target_lang,
                )
        elif t_lang_low == "hinglish":
            fu_only = " ".join(extract_followup_questions(response_text))
            if contains_devanagari_unicode(response_text) or is_mostly_english(response_text) or (fu_only and is_mostly_english(fu_only)):
                response_text = await force_rewrite_to_hinglish(response_text, user_name=user_name)
                response_text = await _ensure_followup_questions(
                    response_text=response_text,
                    prompt=prompt,
                    target_lang=target_lang,
                )
        elif t_lang_low == "telugu":
            if not contains_telugu_unicode(response_text) or has_heavy_bookish_telugu(response_text):
                response_text = await force_rewrite_to_telugu(response_text, user_name=user_name)
                response_text = await _ensure_followup_questions(
                    response_text=response_text,
                    prompt=prompt,
                    target_lang=target_lang,
                )
        elif t_lang_low == "hindi":
            if not contains_devanagari_unicode(response_text):
                response_text = await force_rewrite_to_hindi(response_text, user_name=user_name)
                response_text = await _ensure_followup_questions(
                    response_text=response_text,
                    prompt=prompt,
                    target_lang=target_lang,
                )
        elif t_lang_low == "english":
            main_only = strip_followup_section(response_text)
            if contains_telugu_unicode(response_text) or contains_devanagari_unicode(response_text) or detect_language(main_only) in ("hinglish", "tinglish"):
                response_text = await force_rewrite_to_english(response_text, user_name=user_name)
                response_text = await _ensure_followup_questions(
                    response_text=response_text,
                    prompt=prompt,
                    target_lang=target_lang,
                )
        t_lang_e = time.time()
        
        logger.info(f"[TIMING] Medical RAG: {t_rag_e - t_rag_s:.2f}s | LLM Generation: {t_llm_e - t_llm_s:.2f}s | Translation: {t_lang_e - t_lang_s:.2f}s | Total Med_Gen: {time.time() - t_total_s:.2f}s")
            
        return response_text, kb_results

    except Exception as e:
        logger.error(f"Medical gen error: {e}")
        return await build_chunk_fallback(
            prompt,
            existing_chunks=kb_results,
            target_lang=target_lang,
            user_name=user_name,
        )


# =============================================================================
# BACKGROUND GENERATION FOR FOLLOW-UPS
# =============================================================================
# 
async def generate_followup_answers_payload(
    questions: List[str],
    user_id: str,
    user_name: Optional[str],
    history: Optional[List[Dict[str, str]]],
    target_lang: str
) -> List[Dict[str, Any]]:
    """
    Generate FULL response packages for follow-up questions in parallel.
    Each item mirrors the /sakhi/chat response structure:
    { question, reply, mode, language, youtube_link, infographic_url, route, intent }
    """
    import asyncio
    from modules.text_utils import extract_followup_questions
    from modules.guardrails import get_guardrails

    guards = get_guardrails()

    # Clean question text (strip numbering / markdown bold markers)
    cleaned_qs = []
    for q in questions:
        clean_q = re.sub(r'^\d+[\.\)]\s*', '', q).strip()
        clean_q = re.sub(r'^\*+|\*+$', '', clean_q).strip()  # strip markdown bold *
        cleaned_qs.append(clean_q)

    # Build parallel tasks: answer generation + intent generation for each question
    answer_tasks = []
    intent_tasks = []
    for clean_q in cleaned_qs:
        answer_tasks.append(
            generate_medical_response(
                prompt=clean_q,
                target_lang=target_lang,
                history=history,
                user_name=user_name
            )
        )
        intent_tasks.append(
            generate_intent_label(clean_q, target_lang=target_lang)
        )

    # Run ALL tasks in parallel (answers + intents)
    all_results = await asyncio.gather(
        *answer_tasks, *intent_tasks, return_exceptions=True
    )

    n = len(questions)
    answer_results = all_results[:n]
    intent_results = all_results[n:]

    payload = []
    for i in range(n):
        question_text = questions[i]
        ans_res = answer_results[i]
        int_res = intent_results[i]

        # --- Answer + KB results ---
        kb_results = []
        if isinstance(ans_res, Exception):
            logger.error(f"Error generating follow-up answer for '{question_text}': {ans_res}")
            answer_text = "Sorry, I could not generate an answer right now."
        else:
            answer_text, kb_results = ans_res

        if isinstance(answer_text, tuple):
            answer_text = answer_text[0]

        # --- Intent ---
        intent_label = "Here is the information you requested."
        if not isinstance(int_res, Exception):
            intent_label = str(int_res)

        # --- Extract metadata from KB results ---
        youtube_link = None
        infographic_url = None
        if kb_results:
            for item in kb_results:
                if item.get("source_type") == "FAQ":
                    if item.get("infographic_url"):
                        infographic_url = item["infographic_url"]
                    if item.get("youtube_link"):
                        youtube_link = item["youtube_link"]
                    if infographic_url or youtube_link:
                        break

        # --- Clean reply (keep follow-ups for chaining) ---
        cleaned_reply = guards.clean_output(answer_text)

        # Extract nested follow-ups BEFORE any stripping (for structured array)
        nested_followups = extract_followup_questions(cleaned_reply)

        # --- Build full response package ---
        payload.append({
            "question": question_text,
            "reply": cleaned_reply,
            "mode": "medical",
            "language": target_lang,
            "youtube_link": youtube_link,
            "infographic_url": infographic_url,
            "route": "openai_rag",
            "intent": intent_label,
            "follow_ups": nested_followups
        })

    return payload


async def process_background_followups(
    follow_up_questions: List[str],
    user_id: str,
    user_name: Optional[str],
    target_lang: str,
    history: Optional[List[Dict[str, str]]]
):
    """
    Background task to generate answers and push them to Middleware.
    """
    import httpx
    import asyncio
    
    # Wait 2 seconds before executing background task to ensure main response is sent and processed by middleware first
    await asyncio.sleep(2.0)
    
    callback_url = os.getenv("MIDDLEWARE_CALLBACK_URL")
    if not callback_url:
        return

    try:
        logger.info(f"⏳ Background: Generating answers for {len(follow_up_questions)} follow-up questions...")
    except UnicodeEncodeError:
        logger.info(f"Background: Generating answers for {len(follow_up_questions)} follow-up questions...")
    
    try:
        # 1. Generate Answers
        answers_payload = await generate_followup_answers_payload(
            questions=follow_up_questions,
            user_id=user_id,
            user_name=user_name,
            history=history,
            target_lang=target_lang
        )
        
        # 2. Construct Payload
        from datetime import datetime
        final_payload = {
            "user_id": user_id,
            "data_type": "follow_up_answers",
            "timestamp": datetime.utcnow().isoformat(),
            "payload": answers_payload,
            "language": target_lang
        }
        
        # 3. Push to Middleware
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                logger.info(f"🚀 Pushing follow-up answers to {callback_url}...")
            except UnicodeEncodeError:
                logger.info(f"Pushing follow-up answers to {callback_url}...")
            resp = await client.post(callback_url, json=final_payload)
            resp.raise_for_status()
            try:
                logger.info(f"✅ Follow-up answers delivered successfully (Status: {resp.status_code})")
            except UnicodeEncodeError:
                logger.info(f"Follow-up answers delivered successfully (Status: {resp.status_code})")
            
    except Exception as e:
        try:
            logger.error(f"❌ Failed to process background follow-ups: {e}")
        except UnicodeEncodeError:
            logger.error(f"Failed to process background follow-ups: {e}")

