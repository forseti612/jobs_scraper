from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# this file is <root>/src/jobtracker/config.py, so the root is 3 levels up
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env")

    anthropic_api_key: str
    claude_model: str = "claude-haiku-5-5"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    smtp_user: str
    smtp_password: str
    email_to: str