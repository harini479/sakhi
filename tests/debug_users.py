# tests/debug_users.py
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from supabase_client import async_supabase_select

async def main():
    try:
        users = await async_supabase_select("opdesk_sakhi_users", select="*")
        print(f"Total users in DB: {len(users)}")
        print("\nLast 15 users in DB:")
        for idx, u in enumerate(users[-15:]):
            print(f"[{idx+1}] ID: {u.get('user_id')}, Phone: {u.get('phone_number')}, Name: {u.get('name')}, Gender: {u.get('gender')}, Location: {u.get('location') or u.get('Location')}")
    except Exception as e:
        print(f"Error querying users: {e}")

if __name__ == "__main__":
    asyncio.run(main())
