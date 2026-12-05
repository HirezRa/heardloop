"""Unit tests for /ai/models token bucket (Prompt 53 follow-up / v0.17.4)."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from heardloop.api import routes_ai


@pytest.fixture(autouse=True)
def _clear_buckets() -> None:
    routes_ai._models_bucket.clear()
    routes_ai._last_check.clear()


def test_models_bucket_allows_burst_then_429_with_retry_after() -> None:
    uid = uuid.uuid4()
    for _ in range(int(routes_ai.MODELS_BUCKET_CAPACITY)):
        routes_ai._models_rate_limit(uid)
    with pytest.raises(HTTPException) as exc:
        routes_ai._models_rate_limit(uid)
    assert exc.value.status_code == 429
    assert exc.value.detail == "too_many_requests"
    assert "Retry-After" in exc.value.headers
    assert int(exc.value.headers["Retry-After"]) >= 1


def test_models_bucket_independent_of_check_cooldown() -> None:
    uid = uuid.uuid4()
    routes_ai._rate_limit(routes_ai._last_check, uid)
    # Models still has a full bucket after a check cooldown stamp.
    routes_ai._models_rate_limit(uid)
    with pytest.raises(HTTPException):
        routes_ai._rate_limit(routes_ai._last_check, uid)
