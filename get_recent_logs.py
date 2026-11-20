import os
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

from supabase_client import supabase_select
from modules.security import decrypt_message
from modules.conversation import ENCRYPTED_TABLE

def fetch_recent_logs():
    print("Fetching the 10 most recent logs from the database...")
    
    try:
        rows = supabase_select(
            "ChatMessage",
            select="*",
            limit=50
        )
        print(f"Found {len(rows)} messages in ChatMessage table.")
        sorted_rows = sorted(rows, key=lambda r: r.get("created_at", ""), reverse=True)
        for row in sorted_rows[:10]:
            print(f"[{row.get('created_at')}]: {row}")
    except Exception as e:
        print(f"Error fetching from ChatMessage: {e}")

if __name__ == "__main__":
    fetch_recent_logs()
