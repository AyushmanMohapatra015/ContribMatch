"""Application settings; CLI commands retain their explicit environment behavior."""
from pathlib import Path
from decimal import Decimal

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, SecretStr, model_validator


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_path: Path = Path('data/contribmatch.db')
    embedding_prepare_on_startup: bool = False
    agent_enabled: bool = False
    llm_provider: str = 'gemini'
    llm_model: str | None = None
    restricted_demo: bool = False
    demo_access_password: SecretStr | None = None
    hosted_mode: bool = False
    session_secret: SecretStr | None = None
    cookie_secure: bool = False
    rate_limit_search_rpm: int = Field(default=120,gt=0,le=10000)
    rate_limit_profile_rpm: int = Field(default=60,gt=0,le=10000)
    rate_limit_agent_rpm: int = Field(default=10,gt=0,le=10000)
    agent_input_usd_per_million: Decimal = Field(default=Decimal(0),ge=0)
    agent_output_usd_per_million: Decimal = Field(default=Decimal(0),ge=0)
    agent_daily_usd_limit: Decimal = Field(default=Decimal(0),ge=0)
    agent_total_usd_limit: Decimal = Field(default=Decimal(0),ge=0)
    agent_daily_request_limit: int = Field(default=0,ge=0)
    agent_total_request_limit: int = Field(default=0,ge=0)

    @model_validator(mode='after')
    def validate_demo(self):
        if self.session_secret is not None and len(self.session_secret.get_secret_value())<32:
            raise ValueError('SESSION_SECRET requires at least 32 characters')
        if self.hosted_mode and (self.session_secret is None or not self.cookie_secure):
            raise ValueError('Hosted mode requires persistent SESSION_SECRET and COOKIE_SECURE=true')
        if self.restricted_demo:
            if self.demo_access_password is None or len(self.demo_access_password.get_secret_value()) < 32:
                raise ValueError('Restricted demo requires DEMO_ACCESS_PASSWORD of at least 32 characters')
            if self.agent_enabled:
                raise ValueError('Paid agent must remain disabled in restricted demo mode')
        return self
