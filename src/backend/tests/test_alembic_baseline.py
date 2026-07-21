import importlib.util
from pathlib import Path

from app.models import Base


BACKEND_ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = BACKEND_ROOT / "alembic" / "versions" / "20260720_0001_existing_gateway_schema.py"


def test_alembic_baseline_is_metadata_only_and_models_are_registered():
    source = BASELINE_PATH.read_text(encoding="utf-8")

    assert "op.create_table" not in source
    assert "CREATE EXTENSION" not in source
    assert len(Base.metadata.tables) == 16


def test_alembic_baseline_imports_and_has_no_predecessor():
    spec = importlib.util.spec_from_file_location("gateway_baseline", BASELINE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.revision == "20260720_0001"
    assert module.down_revision is None
