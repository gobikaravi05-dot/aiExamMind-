"""FastAPI server that mounts the Flask ExamMind app.
Uvicorn requires an ASGI app but the platform supervisor is read-only, so we wrap
the WSGI Flask app using Starlette's WSGIMiddleware."""
import sys
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")
sys.path.insert(0, str(ROOT_DIR))

from starlette.middleware.wsgi import WSGIMiddleware  # type: ignore
from flask_app import flask_app

# Uvicorn expects `app` (ASGI). We wrap the Flask WSGI app.
app = WSGIMiddleware(flask_app)