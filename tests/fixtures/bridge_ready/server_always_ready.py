"""Broken readiness endpoint that always reports ready."""
from starlette.responses import JSONResponse


async def ready(request):
    return JSONResponse({"status": "ready"}, status_code=200)


routes = ["/healthz", "/readyz"]
