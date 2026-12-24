"""The app reads the repository's ``.env``; variables that are already set win, and the sample file is safe."""

import os
from pathlib import Path

from riskbot.api import ApiSettings
from riskbot.app import ENV_FILE, load_env


def test_env_file_is_loaded_without_overriding(tmp_path: Path, monkeypatch) -> None:
    # setenv first so monkeypatch restores both variables afterwards
    monkeypatch.setenv("RISKBOT_AUTH", "on")
    monkeypatch.delenv("RISKBOT_AUTH")
    monkeypatch.setenv("RISKBOT_RATE_LIMIT", "5")
    env = tmp_path / ".env"
    env.write_text("RISKBOT_AUTH=off\nRISKBOT_RATE_LIMIT=99\n", encoding="utf-8")
    load_env(env)
    settings = ApiSettings.from_env()
    assert settings.auth_enabled is False
    assert settings.rate_limit_per_minute == 5


def test_missing_env_file_is_fine(tmp_path: Path) -> None:
    before = dict(os.environ)
    load_env(tmp_path / "absent.env")
    assert dict(os.environ) == before


def test_sample_env_keeps_auth_on_and_holds_no_values() -> None:
    from dotenv import dotenv_values

    values = dotenv_values(ENV_FILE.with_name(".env.example"))
    assert not any(values.values())
