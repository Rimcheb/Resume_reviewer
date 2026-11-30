"""Expose the Flask instance for Vercel and the factory for local server commands."""

from backend.app import create_app

app = create_app()
