"""Configuração central lida de variáveis de ambiente (ver .env.example)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "MIND2MATTER 3D PRINT FARM OS"
    environment: str = Field(default="development", description="development | production | test")
    public_url: str = "http://localhost:3000"  # URL pública da interface
    api_public_url: str = "http://localhost:8000"  # URL pública da API (usada pelo gateway para baixar arquivos)

    database_url: str = "postgresql+psycopg://m2m:m2m@localhost:5432/m2m"
    redis_url: str | None = "redis://localhost:6379/0"

    # Segurança
    secret_key: str = "dev-insecure-change-me"  # assina JWT
    encryption_key: str | None = None  # AES-256-GCM (32 bytes em base64) para credenciais de impressoras
    access_token_minutes: int = 30
    refresh_token_days: int = 14
    login_max_attempts: int = 5
    login_lockout_minutes: int = 15
    cors_origins: str = "http://localhost:3000"

    # Armazenamento de arquivos (local ou S3 compatível)
    storage_backend: str = "local"  # local | s3
    storage_dir: str = "./data/storage"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    s3_server_side_encryption: str = "AES256"  # vazio desativa (ex.: MinIO sem KMS)
    max_upload_mb: int = 300

    # IA (Anthropic Claude)
    anthropic_api_key: str | None = None
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "medium"
    ai_vision_min_confidence: float = 0.75

    # Operação
    timezone: str = "America/Sao_Paulo"
    currency: str = "BRL"
    gateway_offline_seconds: int = 90
    printer_offline_seconds: int = 120
    telemetry_store_interval_seconds: int = 30
    background_interval_seconds: int = 30

    # Notificações
    telegram_bot_token: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    whatsapp_token: str | None = None
    whatsapp_phone_number_id: str | None = None

    # Atualização do gateway: chave pública Ed25519 (base64) usada pelos gateways para verificar pacotes
    gateway_update_public_key: str | None = None

    # Admin inicial (opcional, cria na primeira execução)
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None
    bootstrap_org_name: str = "Mind2Matter"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_production(settings: Settings) -> list[str]:
    """Retorna problemas de configuração que impedem a execução em produção."""
    problems: list[str] = []
    if settings.is_production:
        if settings.secret_key.startswith("dev-") or len(settings.secret_key) < 32:
            problems.append("SECRET_KEY precisa ter ao menos 32 caracteres aleatórios em produção.")
        if not settings.encryption_key:
            problems.append("ENCRYPTION_KEY (32 bytes base64, AES-256-GCM) é obrigatória em produção.")
        if not settings.public_url.startswith("https://"):
            problems.append("PUBLIC_URL deve usar HTTPS em produção.")
    return problems
