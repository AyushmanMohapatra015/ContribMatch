"""Application settings; CLI commands retain their explicit environment behavior."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr, model_validator


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_path: Path = Path('data/contribmatch.db')
    agent_enabled: bool = False
    restricted_demo: bool = False
    demo_access_password: SecretStr | None = None

    @model_validator(mode='after')
    def validate_demo(self):
        if self.restricted_demo:
            if self.demo_access_password is None or len(self.demo_access_password.get_secret_value()) < 32:
                raise ValueError('Restricted demo requires DEMO_ACCESS_PASSWORD of at least 32 characters')
            if self.agent_enabled:
                raise ValueError('Paid agent must remain disabled in restricted demo mode')
        return self
