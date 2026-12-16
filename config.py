"""Settings loaded from the environment (.env) and the shared OpenAI client."""

import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI


load_dotenv()

client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("OPENAI_BASE_URL"),
)
MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

# Saving and searching memories must use the same embedding model; its output
# size has to match the VECTOR(1536) column created by init_db.py.
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_DIMENSIONS = 1536

TRANSCRIPT_PATH = Path(__file__).with_name("conversation.txt")

MAX_MEMORY_PROPOSALS = 2
MAX_RETRIEVED_MEMORIES = 3
