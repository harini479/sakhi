import os
import json
from typing import List
from openai import OpenAI
from src.models.schema import KnowledgeNode

class Enricher:
    """
    Module A: Contextual Metadata Enricher.
    Generates exactly 3 follow-up questions for 'section' nodes.
    """
    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=self.api_key) if self.api_key else None

    def enrich_nodes(self, nodes: List[KnowledgeNode]):
        """
        Loops through nodes and enriches 'section' nodes with:
        1. A Primary Question (the search key).
        2. Exactly 3 follow-up questions with DNA breadcrumbs.
        """
        if not self.client:
            print("[Enricher] Warning: No OpenAI API key found. Skipping enrichment.")
            return nodes

        print(f"[Enricher] Starting metadata enrichment for {len([n for n in nodes if n.node_level == 'section'])} sections...")
        
        for node in nodes:
            if node.node_level == 'section' and node.content:
                # 1. Generate Metadata via AI
                enrichment = self._generate_enrichment_data(node.content)
                
                # 2. Map Primary Search Question
                node.question = enrichment.get("primary_question", "No question generated.")
                
                # 3. Map Follow-ups with DNA Prefix
                dna_prefix = node.metadata.get("breadcrumbs", "General")
                raw_follow_ups = enrichment.get("follow_ups", [])
                node.questions = [f"[{dna_prefix}] {q}" for q in raw_follow_ups[:3]]
                
                print(f"   [Enricher] Completed Enrichment for: '{node.title[:30]}...'")
                print(f"      ↳ Primary: {node.question[:50]}...")
                print(f"      ↳ Follow-ups: {len(node.questions)} created with DNA prefix")
        
        return nodes

    def _generate_enrichment_data(self, text: str) -> dict:
        """
        Calls OpenAI to generate both the primary question and follow-ups.
        """
        try:
            response = self.client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": """You are a medical documentation expert. 
Based ONLY on the provided text, generate exactly two components in JSON format:
1. "primary_question": A single, high-level question that this section perfectly answers.
2. "follow_ups": A list of exactly 3 short, specific follow-up questions for a deeper dive.
"""},
                    {"role": "user", "content": f"Text: {text}\n\nEnrichment (JSON):"}
                ],
                response_format={"type": "json_object"}
            )
            data = json.loads(response.choices[0].message.content)
            return data
        except Exception as e:
            print(f"[Enricher] Error generating enrichment data: {e}")
            return {"primary_question": "Unknown Question?", "follow_ups": []}
