import asyncio
from supabase_client import async_supabase_insert
import logging

logging.basicConfig(level=logging.INFO)

async def fix_users():
    user_ids = [
        "eb626805-322e-474e-869c-236bd0428894",
        "b7f181c1-6565-46a3-8ab3-952cad262d3d",
        "41c432ef-d3c7-491c-9a9f-927f964d7b87"
    ]
    for uid in user_ids:
        try:
            await async_supabase_insert("sakhi_users", {"user_id": uid})
            print(f"Fixed user: {uid}")
        except Exception as e:
            print(f"Failed or already exists for user {uid}: {e}")

if __name__ == "__main__":
    asyncio.run(fix_users())
