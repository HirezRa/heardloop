"""nginx AI location must outlive AI_TIMEOUT / AI_CHECK_TIMEOUT maxima (Prompt 52)."""

from __future__ import annotations

import re
from pathlib import Path

from heardloop.config import Settings

ROOT = Path(__file__).resolve().parents[3]
NGINX = ROOT / "src" / "frontend" / "nginx.conf"
AI_TIMEOUT_MAX = 170.0


def _settings(**kw: object) -> Settings:
    values = {
        "DATABASE_URL": "postgresql+asyncpg://u@h/db",
        "HEARDLOOP_TOKEN_KEY": "A" * 43 + "=",
        **kw,
    }
    return Settings(**values)  # type: ignore[arg-type]


def _ai_location_timeout(conf: str) -> float:
    block = re.search(
        r"location\s+\^~\s+/api/v1/ai/\s*\{(.*?)\n\s*\}",
        conf,
        re.DOTALL,
    )
    assert block is not None, "missing location ^~ /api/v1/ai/"
    match = re.search(r"proxy_read_timeout\s+(\d+)s\s*;", block.group(1))
    assert match is not None, "AI location missing proxy_read_timeout"
    return float(match.group(1))


def test_nginx_ai_timeout_above_settings_maxima() -> None:
    conf = NGINX.read_text(encoding="utf-8")
    ai_proxy = _ai_location_timeout(conf)
    assert ai_proxy > AI_TIMEOUT_MAX
    s = _settings()
    assert s.ai_timeout_seconds <= AI_TIMEOUT_MAX
    assert s.ai_check_timeout_seconds <= AI_TIMEOUT_MAX
    assert s.ai_check_timeout_seconds == 120.0
    assert ai_proxy > s.ai_timeout_seconds
    assert ai_proxy > s.ai_check_timeout_seconds


def test_ai_timeout_rejects_above_nginx_budget() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _settings(AI_TIMEOUT_SECONDS="180")
    with pytest.raises(ValidationError):
        _settings(AI_CHECK_TIMEOUT_SECONDS="180")
