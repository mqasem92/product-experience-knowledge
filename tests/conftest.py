import pytest

from knowledge_engine import settings
from knowledge_engine.lifecycle import knowledge_base


@pytest.fixture
def home(tmp_path):
    return tmp_path / "knowledge bases"  # with a space, as real folders have


def pytest_runtest_setup(item):
    if item.get_closest_marker("acceptance"):
        if not knowledge_base.ids() or not (settings.model_dir() / "model_quantized.onnx").is_file():
            pytest.skip("needs the local knowledge bases and embedding model")
