"""Run with: python -m target"""
import os

import uvicorn

from .app import create_app

host = os.environ.get("TARGET_HOST", "127.0.0.1")
port = int(os.environ.get("TARGET_PORT", "8000"))
uvicorn.run(create_app(), host=host, port=port)
