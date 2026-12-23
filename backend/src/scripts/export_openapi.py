"""
Writes the API schema the frontend's types are generated from to web/openapi.json.

Listings and alerts are switched on so that their routes are in the schema. The database URL
is a dummy: importing the app connects to nothing.

    python backend/src/scripts/export_openapi.py          #rewrite the file
    python backend/src/scripts/export_openapi.py --print  #write it to stdout
"""

import json
import os
import sys
from pathlib import Path

#set before the app is imported, and over anything in the shell or .env
os.environ["LISTINGS_ENABLED"] = "1"
os.environ["ALERTS_ENABLED"] = "1"
os.environ["PUBLIC_API_URL"] = os.environ["PUBLIC_SITE_URL"] = "http://localhost"
os.environ["DATABASE_URL"] = "postgresql://openapi:openapi@localhost/openapi"
os.environ["JWT_SECRET_KEY"] = "schema-export-only-not-a-secret"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main  # noqa: E402

OUTPUT = Path(__file__).resolve().parents[3] / "web" / "openapi.json"

if __name__ == "__main__":
    schema = json.dumps(main.app.openapi(), indent=2, sort_keys=True) + "\n"
    if "--print" in sys.argv:
        print(schema, end="")
    else:
        OUTPUT.parent.mkdir(exist_ok=True)
        OUTPUT.write_text(schema)
