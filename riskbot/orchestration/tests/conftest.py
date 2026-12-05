"""Fixtures for the orchestration tests."""

from __future__ import annotations

from concurrent.futures import wait as wait_futures

import pytest

from riskbot.orchestration.tests.helpers import CREATED, make_service


@pytest.fixture(autouse=True)
def _close_services():
    """Close every service's checkpoint connection after each test (after background runs settle)."""
    yield
    while CREATED:
        svc = CREATED.pop()
        wait_futures(list(svc._threads.values()), 10)
        svc.close()


@pytest.fixture
def svc():
    return make_service()
