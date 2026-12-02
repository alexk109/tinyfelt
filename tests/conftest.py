import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch):
    """Never touch the real ~/.tinyfelt from tests."""
    monkeypatch.setenv("TINYFELT_HOME", str(tmp_path_factory.mktemp("ptrain_home")))


@pytest.fixture(autouse=True)
def _no_bg_review(monkeypatch):
    monkeypatch.setenv("TINYFELT_NO_BG_REVIEW", "1")
