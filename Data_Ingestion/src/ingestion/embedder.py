import os
from typing import List
from openai import OpenAI
from src.models.schema import KnowledgeNode


class Embedder:
    """
    Component 7 Stage B Module B: Embedding Worker.
    Retains text-embedding-3-small (1536d) compatibility for opdesk_sakhi_knowledge_nodes.
    """

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=self.api_key) if self.api_key else None
        self.MODEL = "text-embedding-3-small"

    def embed_nodes(self, nodes: List[KnowledgeNode]) -> List[KnowledgeNode]:
        """Batch and vectorize Primary Questions + Breadcrumbs + Title for Section nodes."""
        target_nodes = [n for n in nodes if n.node_level == "section"]
        if not target_nodes:
            return nodes

        for node in target_nodes:
            breadcrumbs = node.metadata.get("breadcrumbs", "General")
            primary_question = node.question or node.title
            node.search_text = f"{breadcrumbs} | {node.topic or node.title} | {primary_question}"

        if not self.client:
            print("[Embedder] Warning: No OpenAI API key found. Skipping vectorization.")
            return nodes

        print(f"[Embedder] Starting vectorization for {len(target_nodes)} section nodes...")
        BATCH_SIZE = 20
        for i in range(0, len(target_nodes), BATCH_SIZE):
            batch = target_nodes[i : i + BATCH_SIZE]
            self._process_batch(batch)
            print(f"   [Embedder] Processed batch {i // BATCH_SIZE + 1}/{(len(target_nodes) - 1) // BATCH_SIZE + 1}")

        return nodes

    def _process_batch(self, batch: List[KnowledgeNode]) -> None:
        input_texts = [node.search_text or node.title for node in batch]
        try:
            response = self.client.embeddings.create(model=self.MODEL, input=input_texts)
            for idx, item in enumerate(response.data):
                batch[idx].embedding = item.embedding
        except Exception as e:
            print(f"[Embedder] Batch processing error: {e}")
