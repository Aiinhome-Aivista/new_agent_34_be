import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
from urllib.parse import quote_plus

# Load local environment from backend/.env or cwd
backend_env = Path(__file__).resolve().parent.parent / ".env"
if backend_env.exists():
    load_dotenv(backend_env)
else:
    load_dotenv()

class Config:
    """Base application configuration."""
    FLASK_ENV: str = os.getenv("FLASK_ENV", "development")
    DEBUG: bool = FLASK_ENV == "development"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")
    FLASK_PORT: int = int(os.getenv("PORT") or os.getenv("FLASK_PORT", "3052"))

    # Database
    MYSQL_USER: str = os.getenv("MYSQL_USER", "root")
    if MYSQL_USER.startswith("${") and MYSQL_USER.endswith("}"):
        MYSQL_USER = "root"

    MYSQL_PASSWORD: str = os.getenv("MYSQL_PASSWORD", "")
    if MYSQL_PASSWORD.startswith("${") and MYSQL_PASSWORD.endswith("}"):
        MYSQL_PASSWORD = ""

    MYSQL_HOST: str = os.getenv("MYSQL_HOST", "localhost")
    if MYSQL_HOST.startswith("${") and MYSQL_HOST.endswith("}"):
        MYSQL_HOST = "localhost"

    _raw_mysql_port = os.getenv("MYSQL_PORT", "3306")
    try:
        MYSQL_PORT: int = int(_raw_mysql_port)
    except (ValueError, TypeError):
        MYSQL_PORT: int = 3306

    MYSQL_DB: str = os.getenv("MYSQL_DB", "fraud_investigation_db")
    if MYSQL_DB.startswith("${") and MYSQL_DB.endswith("}"):
        MYSQL_DB = "fraud_investigation_db"
    
    # Default MySQL URL with automatic URL-encoding protection for passwords containing '@'
    _encoded_pwd = quote_plus(MYSQL_PASSWORD)
    _constructed_url = f"mysql+pymysql://{MYSQL_USER}:{_encoded_pwd}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}?charset=utf8mb4"
    _raw_db_url = os.getenv("DATABASE_URL", "").strip()

    # If DATABASE_URL is missing, empty, or contains unexpanded '${...}' template variables (e.g. from Docker --env-file)
    if not _raw_db_url or "${" in _raw_db_url:
        _raw_db_url = _constructed_url
    elif _raw_db_url.count("@") > 1 and "://" in _raw_db_url:
        _prefix, _remainder = _raw_db_url.split("://", 1)
        _creds, _host = _remainder.rsplit("@", 1)
        if ":" in _creds:
            _u, _p = _creds.split(":", 1)
            _raw_db_url = f"{_prefix}://{_u}:{quote_plus(_p)}@{_host}"
            
    SQLALCHEMY_DATABASE_URI: str = _raw_db_url
    SQLALCHEMY_TRACK_MODIFICATIONS: bool = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_size": int(os.getenv("DB_POOL_SIZE", "20")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "30")),
        "pool_pre_ping": True,
        "pool_recycle": 1800,
    }

    # Redis
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    if REDIS_HOST.startswith("${") and REDIS_HOST.endswith("}"):
        REDIS_HOST = "localhost"

    _raw_redis_port = os.getenv("REDIS_PORT", "6379")
    try:
        REDIS_PORT: int = int(_raw_redis_port)
    except (ValueError, TypeError):
        REDIS_PORT: int = 6379

    _raw_redis_db = os.getenv("REDIS_DB", "0")
    try:
        REDIS_DB: int = int(_raw_redis_db)
    except (ValueError, TypeError):
        REDIS_DB: int = 0

    _raw_redis_url = os.getenv("REDIS_URL", "").strip()
    if not _raw_redis_url or "${" in _raw_redis_url:
        _raw_redis_url = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
    REDIS_URL: str = _raw_redis_url
    IDEMPOTENCY_TTL_SECONDS: int = int(os.getenv("IDEMPOTENCY_TTL_SECONDS", "86400"))

    # ChromaDB
    CHROMA_PERSIST_DIRECTORY: str = os.getenv("CHROMA_PERSIST_DIRECTORY", "./chroma_data")
    CHROMA_COLLECTION_NAME: str = os.getenv("CHROMA_COLLECTION_NAME", "fraud_investigation_policies")

    # ArangoDB
    ARANGO_HOST: str = os.getenv("ARANGO_HOST", "http://localhost:8529")
    ARANGO_DB: str = os.getenv("ARANGO_DB", "fraud_graph_db")
    ARANGO_USER: str = os.getenv("ARANGO_USER", "root")
    ARANGO_PASSWORD: str = os.getenv("ARANGO_PASSWORD", "")

    # ── LLM Provider Configuration ───────────────────────────────────────────
    # Active Provider Options: "gemini" | "openai" | "claude" | "azure_openai" | "custom"
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "gemini")

    # ── 1. Google Gemini Settings ───────────────────────────────────────────
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    GEMINI_EMBEDDING_MODEL: str = os.getenv("GEMINI_EMBEDDING_MODEL", "text-embedding-004")

    # ── 2. OpenAI (ChatGPT / GPT-4o) ────────────────────────────────────────────
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "")

    # ── 3. Anthropic Claude ─────────────────────────────────────────────────────
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")

    # ── 4. Azure OpenAI / Copilot ───────────────────────────────────────────────
    AZURE_OPENAI_API_KEY: str = os.getenv("AZURE_OPENAI_API_KEY", "")
    AZURE_OPENAI_ENDPOINT: str = os.getenv("AZURE_OPENAI_ENDPOINT", "")
    AZURE_OPENAI_DEPLOYMENT: str = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")
    AZURE_OPENAI_API_VERSION: str = os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01")

    # ── 5. Local / Custom LLM (Ollama, vLLM, Mistral) ───────────────────────────
    LLM_API_URL: str = os.getenv("LLM_API_URL", "http://122.163.121.176:3041/api/generate")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "mistral-small:24b")
    LLM_TIMEOUT: int = int(os.getenv("LLM_TIMEOUT", "300"))

    # Legacy alias support
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
    OLLAMA_TIMEOUT_SECONDS: int = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60"))

    # Action Service
    ACTION_SERVICE_URL: str = os.getenv("ACTION_SERVICE_URL", "http://localhost:5001/api/v1/actions")
    ACTION_SERVICE_TOKEN: str = os.getenv("ACTION_SERVICE_TOKEN", "")

    # Logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")

    # ── Batch Ingestion & Auto-Trigger Settings ──────────────────────────────
    AUTO_TRIGGER_ENABLED: bool = os.getenv("AUTO_TRIGGER_ENABLED", "true").lower() == "true"
    TRIGGER_POLL_INTERVAL_SECONDS: int = int(os.getenv("TRIGGER_POLL_INTERVAL_SECONDS", "30"))
    EXCEL_INGEST_WATCH_DIR: str = os.getenv("EXCEL_INGEST_WATCH_DIR", "./data/incoming_excel")

    # ── SMTP Email Notifications ─────────────────────────────────────────────
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL: str = os.getenv("SMTP_FROM_EMAIL", os.getenv("SMTP_USER", ""))
    SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    # ── Frontend Base URL (For Customer Portal Links) ────────────────────────
    FRONTEND_BASE_URL: str = os.getenv("FRONTEND_BASE_URL", "http://localhost:5173")

    # ── Parallel Microservice Dispatch Settings ──────────────────────────────
    MICROSERVICE_MAX_WORKERS: int = int(os.getenv("MICROSERVICE_MAX_WORKERS", "8"))
    MICROSERVICE_BARRIER_TIMEOUT_SECONDS: float = float(os.getenv("MICROSERVICE_BARRIER_TIMEOUT_SECONDS", "15.0"))
    MICROSERVICE_FORCE_NETWORK_HTTP: bool = os.getenv("MICROSERVICE_FORCE_NETWORK_HTTP", "false").lower() == "true"

