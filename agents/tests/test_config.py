import re
from pathlib import Path

import pytest

from gaia_agents.config import Settings

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / ".env.example"


def _example_vars() -> set[str]:
    out = set()
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*#?\s*([A-Z][A-Z0-9_]+)=", line)
        if m:
            out.add(m.group(1))
    return out


def _settings_env_names() -> set[str]:
    names = set()
    for f in Settings.model_fields.values():
        alias = f.validation_alias
        if alias is not None and hasattr(alias, "choices"):
            names.add(alias.choices[0])
    return names


def test_env_example_matches_settings_exactly():
    declared, known = _example_vars(), _settings_env_names()
    assert declared - known == set(), f"unknown vars in .env.example: {declared - known}"
    assert known - declared == set(), f"settings missing from .env.example: {known - declared}"


def test_env_example_loads_cleanly_with_safe_defaults():
    s = Settings(_env_file=EXAMPLE)
    assert s.farm_database_url is None and s.gemini_api_key is None and s.gemini_model is None
    assert s.llm_router_mode == "primary_with_fallback" and s.gemini_allow_farm_context is False
    assert s.translate_providers == ["azure", "google", "gemini", "qwen"]
    assert s.llm_primary_base_url.endswith(":11435/v1") and s.llm_health_ttl_s == 15
    assert s.sqlalchemy_db_url is None and s.vlm_effective_base_url == s.llm_primary_base_url


def test_no_secrets_or_hardcoded_gemini_model_in_source_tree():
    for path in (ROOT / "gaia_agents").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"gemini-\d", text), f"hard-coded Gemini model id in {path.name}"
        assert not re.search(r"AIza[0-9A-Za-z_-]{20,}", text)
    assert ".env" in (ROOT / ".gitignore").read_text()


def test_db_url_scheme_normalised_to_psycopg():
    s = Settings(_env_file=None, farm_database_url="postgresql://u:p@h:5432/d")
    assert s.sqlalchemy_db_url == "postgresql+psycopg://u:p@h:5432/d"
    assert Settings(_env_file=None, farm_database_url="postgres://u@h/d").sqlalchemy_db_url == "postgresql+psycopg://u@h/d"


def test_env_variables_are_read(monkeypatch):
    monkeypatch.setenv("GAIA_SERVICE_KEY", "abc")
    monkeypatch.setenv("GAIA_TRANSLATE_PROVIDERS", "gemini, azure")
    monkeypatch.setenv("GAIA_LLM_ROUTER_MODE", "primary_only")
    s = Settings(_env_file=None)
    assert s.service_key == "abc" and s.translate_providers == ["gemini", "azure"] and s.llm_router_mode == "primary_only"


def test_invalid_router_mode_rejected():
    with pytest.raises(Exception):
        Settings(_env_file=None, llm_router_mode="sometimes")
