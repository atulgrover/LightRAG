"""Configuration settings for YouTube transcript pipeline."""

import os
from pathlib import Path
from dotenv import load_dotenv

# Search and load .env from LightRAG root or haya_vaults_ide
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
HAYA_VAULTS_ROOT = Path("/Users/atulgrover/Desktop/haya_vaults_ide")

load_dotenv(ROOT_DIR / ".env")
if (HAYA_VAULTS_ROOT / ".env").exists():
    load_dotenv(HAYA_VAULTS_ROOT / ".env")

# Database Configuration
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "ibclaw_db")
DB_USER = os.getenv("DB_USER", "db")
DB_PASSWORD = os.getenv("DB_PASSWORD", "resolutionbazaar2026")

# LLM Configuration (fallback from LLM_BINDING_API_KEY if OPENAI_API_KEY is not explicitly set)
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY") or os.getenv("LLM_BINDING_API_KEY", "")
OPENAI_MODEL = os.getenv("YOUTUBE_LLM_MODEL", "gpt-4o-mini")

# LightRAG Configuration
LIGHTRAG_API_URL = os.getenv("LIGHTRAG_API_URL", "http://localhost:9621").rstrip("/")

# Staging output directory for transcripts
OUTPUT_TRANSCRIPTS_DIR = Path(
    os.getenv(
        "OUTPUT_TRANSCRIPTS_DIR",
        str(HAYA_VAULTS_ROOT / "output" / "lightrag_ingest" / "transcripts"),
    )
)
OUTPUT_TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
