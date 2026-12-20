"""ASGI-приложение только для пользовательских кривых.

Для основного приложения routers должны быть подключены в src.api.main.create_app.
"""

from src.api.custom_routes_v2 import custom_router
from src.api.custom_export_v2 import custom_export_router
from src.api.main import create_app

app = create_app()
app.include_router(custom_router)
app.include_router(custom_export_router)
