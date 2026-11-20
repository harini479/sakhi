import asyncio
import os

# Max simultaneous LLM inference requests
MAX_LLM_CONCURRENCY = int(os.getenv("MAX_LLM_CONCURRENCY", "50"))

_llm_semaphore = asyncio.Semaphore(MAX_LLM_CONCURRENCY)

async def guarded_llm_call(coro):
    """Wrap any LLM coroutine with a concurrency limiter."""
    async with _llm_semaphore:
        return await coro
