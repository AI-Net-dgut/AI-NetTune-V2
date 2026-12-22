"""联调入口。在现有 FastAPI 应用上追加 V2 的 POST 路由。"""
from main import app
from agent_v2.api import router

app.include_router(router)

from agent_v2.forecast_api import router as forecast_router
app.include_router(forecast_router)
