import os
from typing import Optional
from dotenv import load_dotenv
from supabase import Client, create_client


def load_project_env() -> None:
    """Load Whatsapp_backend/.env cleanly if present."""
    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../"))
    env_path = os.path.join(backend_root, ".env")
    if os.path.exists(env_path):
        load_dotenv(env_path, override=False)


def get_supabase_client(url: Optional[str] = None, key: Optional[str] = None) -> Optional[Client]:
    """Return a configured Supabase Client or None when credentials are absent."""
    load_project_env()
    resolved_url = url or os.getenv("SUPABASE_URL")
    resolved_key = (
        key
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_SERVICE_ROLE")
        or os.getenv("SUPABASE_KEY")
    )
    if not resolved_url or not resolved_key:
        return None
    return create_client(resolved_url, resolved_key)
