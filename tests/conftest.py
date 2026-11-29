import pytest

from groktalk.logs import reset_logging


@pytest.fixture(autouse=True)
def log_dir(tmp_path, monkeypatch):
    directory = tmp_path / "logs"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GROKTALK_LOG_DIR", str(directory))
    yield directory
    reset_logging()
