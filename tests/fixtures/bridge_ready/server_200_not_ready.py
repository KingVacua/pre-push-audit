"""Broken readiness endpoint that returns HTTP 200 for not_ready."""
from starlette.responses import JSONResponse


async def ready(request):
    ok = True
    return JSONResponse(
        {"status": "ready" if ok else "not_ready"},
        status_code=200,
    )


routes = ["/healthz", "/readyz"]
