import json
from pathlib import Path
from app.main import app

Path("docs/openapi.json").write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2))
