"""
One-time backfill script to compute OpenAI text-embedding-3-small (1536d)
embeddings for every row in public.opdesk_sakhi_faq where embedding IS NULL.

Prerequisite:
    Run sql/enable_semantic_search_opdesk.sql once in the Supabase SQL Editor.

Usage (from Whatsapp_backend):
    .\\.venv\\Scripts\\python.exe scripts\\backfill_faq_embeddings.py
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from rag import async_generate_embeddings_batch
from supabase_client import supabase_select, supabase_update

BATCH_SIZE = 32


async def main():
    rows = supabase_select(
        "opdesk_sakhi_faq",
        select="id,question,answer,topic,category,embedding",
        limit=1000,
    ) or []

    pending = [r for r in rows if not r.get("embedding") and (r.get("question") or "").strip()]
    print(f"Total FAQs: {len(rows)} | Pending embeddings: {len(pending)}")
    if not pending:
        print("Nothing to backfill — all rows already have embeddings!")
        return

    updated = 0
    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start : start + BATCH_SIZE]
        texts = [
            " | ".join(
                part
                for part in [
                    (r.get("question") or "").strip(),
                    f"Topic: {r['topic']}" if r.get("topic") else "",
                    f"Category: {r['category']}" if r.get("category") else "",
                ]
                if part
            )
            for r in batch
        ]
        embeddings = await async_generate_embeddings_batch(texts)
        for row, emb in zip(batch, embeddings):
            if not emb:
                continue
            supabase_update(
                "opdesk_sakhi_faq",
                f"id=eq.{row['id']}",
                {"embedding": emb},
            )
            updated += 1
        print(f"Backfilled {updated}/{len(pending)} FAQ rows...")

    print(f"Done! Backfilled {updated} rows in public.opdesk_sakhi_faq.")


if __name__ == "__main__":
    asyncio.run(main())
