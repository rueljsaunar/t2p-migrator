"""Shared pytest fixtures for the migrated Tosca suite."""
import pytest

from config.settings import settings


@pytest.fixture
def buffers() -> dict:
    """Replacement for Tosca buffers ({B[name]}). Scoped per test, like a Tosca run.

    If your Tosca suite relied on buffers surviving across test cases, that is a
    hidden dependency: make it explicit with a session fixture or setup data instead.
    """
    return dict(settings.initial_buffers)


@pytest.fixture
def params() -> dict:
    """Business-parameter dict for the rare case a {PL[...]} leaks outside a block."""
    return {}


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    args = {**browser_context_args, "viewport": settings.viewport}
    if settings.base_url:
        args["base_url"] = settings.base_url
    return args


@pytest.fixture(autouse=True)
def _default_timeouts(page):
    page.set_default_timeout(settings.default_timeout_ms)
    yield
