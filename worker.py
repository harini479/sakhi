import os
import json
import asyncio
import logging
from arq import create_pool
from arq.connections import RedisSettings
from dotenv import load_dotenv

# Load env variables (ensure .env is loaded)
load_dotenv()

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

# Set up logging for the worker
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Worker")

async def process_chat_task(ctx, task_id: str, user_id: str, message: str, phone_number: str, language: str):
    """Heavy AI pipeline — runs off the main web process."""
    redis = ctx["redis"]
    
    try:
        # Set status to "processing"
        await redis.set(f"chat_result:{task_id}", json.dumps({
            "status": "processing"
        }), ex=300)
        
        logger.info(f"Processing task {task_id} for user {user_id}")
        
        # Import process_chat_pipeline dynamically to avoid circular imports
        from services.chat_flow_service import process_normal_chat_flow
        from modules.user_profile import get_user_profile, get_user_by_phone
        from fastapi import BackgroundTasks
        
        # We need user and background_tasks for process_normal_chat_flow
        user = await get_user_profile(user_id) if user_id else await get_user_by_phone(phone_number)
        background_tasks = BackgroundTasks()

        # Run the heavy flow
        result = await process_normal_chat_flow(user.get("user_id"), message, language, user, background_tasks)
        
        # We need to execute the background tasks that process_normal_chat_flow queued up
        # since we are not in the context of a FastAPI request lifecycle.
        for bg_task in background_tasks.tasks:
            # bg_task is a BackgroundTask object
            await bg_task()

        # Store completed result in Redis (TTL: 5 minutes)
        await redis.set(f"chat_result:{task_id}", json.dumps({
            "status": "completed",
            "data": result
        }), ex=300)
        
        logger.info(f"Task {task_id} completed successfully.")

    except Exception as e:
        logger.error(f"Task {task_id} failed: {e}")
        await redis.set(f"chat_result:{task_id}", json.dumps({
            "status": "error",
            "error": str(e)
        }), ex=300)

class WorkerSettings:
    functions = [process_chat_task]
    redis_settings = RedisSettings.from_dsn(REDIS_URL)
    max_jobs = 100  # max concurrent tasks per worker
