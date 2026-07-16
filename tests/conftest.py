from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mini_spec_path() -> Path:
    return FIXTURES / "mini_synctera.json"
