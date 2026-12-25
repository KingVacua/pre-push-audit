"""Bridge readiness endpoint fixture."""
from starlette.responses import JSONResponse


async def ready(request):
    ok, checks = True, {}
    return JSONResponse(
        {"status": "ready" if ok else "not_ready", "checks": checks},
        status_code=200 if ok else 503,
    )


routes = ["/healthz", "/readyz"]
