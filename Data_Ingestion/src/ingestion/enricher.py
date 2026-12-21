import json
import os
import re
from typing import Dict, List
from openai import OpenAI
from src.models.schema import KnowledgeNode


def _fallback_enrichment(node: KnowledgeNode) -> Dict:
    """Deterministic metadata fallback if OpenAI API key is absent or unavailable."""
    topic = node.topic or node.metadata.get("breadcrumbs", "medical care")
    question = f"What should I know about {topic}?"
    tokens = [t.strip(".,;:!?()[]").lower() for t in (node.title + " " + (node.content or "")[:200]).split()]
    keywords = []
    for tok in tokens:
        if len(tok) > 4 and tok.isalpha() and tok not in keywords:
            keywords.append(tok)
        if len(keywords) >= 5:
            break
    return {
        "primary_question": question,
        "follow_ups": [
            f"What are the common signs or steps related to {topic}?",
            f"When should someone consult a doctor regarding {topic}?",
            f"How can {topic} affect fertility or pregnancy care?",
        ],
        "keywords": keywords,
        "medical_entities": [topic] if topic else [],
    }


class Enricher:
    """
    Component 7 Stage B Module A: Contextual Metadata Enricher.
    Generates primary question, 3 follow-up questions with breadcrumbs,
    keywords, and medical entities for 'section' nodes.
    """

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=self.api_key) if self.api_key else None

    def enrich_nodes(self, nodes: List[KnowledgeNode]) -> List[KnowledgeNode]:
        """Enrich all 'section' nodes with RESS questions, keywords, and medical entities."""
        section_count = len([n for n in nodes if n.node_level == "section"])
        print(f"[Enricher] Starting metadata enrichment for {section_count} sections...")

        for node in nodes:
            if node.node_level == "section" and node.content:
                enrichment = None
                if self.client:
                    enrichment = self._generate_enrichment_data(node.content)
                if not enrichment:
                    enrichment = _fallback_enrichment(node)

                node.question = enrichment.get("primary_question") or _fallback_enrichment(node)["primary_question"]

                dna_prefix = node.metadata.get("breadcrumbs", "General")
                raw_follow_ups = enrichment.get("follow_ups", [])
                node.questions = [f"[{dna_prefix}] {q}" for q in raw_follow_ups[:3]]

                node.keywords = [str(k).strip() for k in enrichment.get("keywords", []) if str(k).strip()][:8]
                node.medical_entities = [
                    str(e).strip() for e in enrichment.get("medical_entities", []) if str(e).strip()
                ][:10]

                node.metadata["keywords"] = node.keywords
                node.metadata["medical_entities"] = node.medical_entities

                print(f"   [Enricher] Completed Enrichment for: '{node.title[:30]}...'")
        return nodes

    def _generate_enrichment_data(self, text: str) -> dict:
        """Call OpenAI to generate primary question, follow-ups, keywords, and medical entities."""
        try:
            response = self.client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a medical documentation expert. Based ONLY on the provided text, "
                            "generate valid JSON with exactly these keys:\n"
                            '1. "primary_question": Single clear question this section answers.\n'
                            '2. "follow_ups": List of exactly 3 short follow-up questions grounded in the text.\n'
                            '3. "keywords": List of 3 to 6 concise clinical search keywords.\n'
                            '4. "medical_entities": List of conditions, procedures, tests, or symptoms mentioned.'
                        ),
                    },
                    {"role": "user", "content": f"Text: {text[:4000]}\n\nEnrichment (JSON):"},
                ],
                response_format={"type": "json_object"},
            )
            return json.loads(response.choices[0].message.content)
        except Exception as e:
            print(f"[Enricher] Warning: OpenAI enrichment unavailable ({e}); using deterministic fallback.")
            return None
