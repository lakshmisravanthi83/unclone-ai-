import pytest


@pytest.fixture(autouse=True)
def _tests_never_load_the_real_model(monkeypatch):
    """Server startup loads the detector. In tests that must always be the mock, never the Hugging Face model."""
    monkeypatch.setenv("DETECTOR", "mock")
