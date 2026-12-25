"""Broken readiness endpoint that returns 503 when ready."""
from starlette.responses import JSONResponse


async def ready(request):
    ok = True
    return JSONResponse(
        {"status": "ready" if ok else "not_ready"},
        status_code=503 if ok else 200,
    )


routes = ["/healthz", "/readyz"]
