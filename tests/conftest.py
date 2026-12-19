"""Shared test setup: Mira speaks a set language in every test, never the machine's Windows language."""

import pytest

from mira import i18n


@pytest.fixture(autouse=True)
def english():
    """Every test reads Mira in English unless it asks for Spanish (the spanish fixture)."""
    i18n.use("en")
    yield
    i18n.use("en")


@pytest.fixture
def spanish():
    """Mira in Spanish for this test."""
    i18n.use("es")
