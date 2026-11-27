"""Application settings; CLI commands retain their explicit environment behavior."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_path: Path = Path('data/contribmatch.db')
    agent_enabled: bool = False
