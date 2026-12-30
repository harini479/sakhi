from typing import Dict, Any
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import os
import logging

from routers import user, chat, webhook, hospital, knowledge_hub

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

app = FastAPI()

_GENERATED_INFOGRAPHICS_DIR = Path(__file__).resolve().parent / "generated_infographics"
_GENERATED_INFOGRAPHICS_DIR.mkdir(parents=True, exist_ok=True)
app.mount(
    "/generated-infographics",
    StaticFiles(directory=str(_GENERATED_INFOGRAPHICS_DIR)),
    name="generated-infographics",
)

@app.on_event("shutdown")
async def _shutdown_http_pool():
    try:
        from supabase_client import _get_async_client
        client = _get_async_client()
        if client and not client.is_closed:
            await client.aclose()
            logger.info("Closed Supabase httpx pool on shutdown")
    except Exception as e:
        logger.error(f"Error closing Supabase httpx pool: {e}")

# CORS Configuration - Allow Replit frontend to call this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins for development
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(user.router)
app.include_router(chat.router)
app.include_router(webhook.router)
app.include_router(hospital.router)
app.include_router(knowledge_hub.router)

@app.get("/")
def home():
    return {"message": "Sakhi API working!"}

@app.post("/expert/redirect")
async def expert_redirect(req: Dict[str, Any]):
    """
    Placeholder endpoint for Expert Redirection.
    Will be connected to the external Expert Dashboard codebase later.
    """
    logger.info(f"Expert Redirection Triggered: {req}")
    return {"status": "pushed_to_dashboard", "message": "Your question has been sent to our medical experts."}
