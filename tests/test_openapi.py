import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_committed_schema_matches_the_app():
    #a separate process, because the export turns listings on before importing
    current = subprocess.run(
        [sys.executable, ROOT / "backend/src/scripts/export_openapi.py", "--print"],
        capture_output=True, text=True, check=True).stdout
    committed = (ROOT / "web" / "openapi.json").read_text()
    assert json.loads(current) == json.loads(committed), \
        "run: python backend/src/scripts/export_openapi.py, then npm run types in web/"
