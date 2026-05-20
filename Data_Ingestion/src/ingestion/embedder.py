import os
from typing import List
from openai import OpenAI
from src.models.schema import KnowledgeNode

class Embedder:
    """
    Module B: Embedding Worker.
    Vectorizes 'content' nodes only.
    String: "{Breadcrumbs} | {Title} | {Content}"
    """
    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=self.api_key) if self.api_key else None
        self.MODEL = "text-embedding-3-small"

    def embed_nodes(self, nodes: List[KnowledgeNode]):
        """
        Batches and vectorizes Primary Questions for Section nodes.
        """
        if not self.client:
            print("[Embedder] Warning: No OpenAI API key found. Skipping vectorization.")
            return nodes

        # Target Level 4 (Section) nodes as the new RESS base
        target_nodes = [n for n in nodes if n.node_level == 'section']
        if not target_nodes:
            return nodes

        print(f"[Embedder] Starting vectorization for {len(target_nodes)} Primary Questions...")
        
        # Batching for efficiency
        BATCH_SIZE = 20
        for i in range(0, len(target_nodes), BATCH_SIZE):
            batch = target_nodes[i:i+BATCH_SIZE]
            self._process_batch(batch)
            print(f"   [Embedder] Processed batch {i//BATCH_SIZE + 1}/{(len(target_nodes)-1)//BATCH_SIZE + 1}")
            
        return nodes

    def _process_batch(self, batch: List[KnowledgeNode]):
        """
        Constructs the search_text and calls OpenAI Embedding API.
        """
        input_texts = []
        for node in batch:
            breadcrumbs = node.metadata.get("breadcrumbs", "General")
            
            # Use the Primary Question (node.question) for search intent
            primary_question = node.question or node.title
            
            # Standardize search_text for the DB
            node.search_text = f"{breadcrumbs} | {primary_question}"
            input_texts.append(node.search_text)

        try:
            response = self.client.embeddings.create(
                model=self.MODEL,
                input=input_texts
            )
            for idx, item in enumerate(response.data):
                batch[idx].embedding = item.embedding
        except Exception as e:
            print(f"[Embedder] Batch processing error: {e}")
