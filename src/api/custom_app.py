"""Standalone ASGI app for custom curve endpoints.

This app is also useful to expose custom routes next to the existing API without
changing the existing router registration in src.api.main.
"""

from src.api.custom_routes_v2 import custom_router
from src.api.custom_export import export_router
from src.api.main import create_app

app = create_app()
app.include_router(custom_router)
app.include_router(export_router)
