"""Loopback bridge smoke fixture with a readiness wait and response detail."""
import subprocess
import time

import httpx


def probe(url, key):
    return url, key


def main():
    process = subprocess.Popen(
        ["python", "-m", "uvicorn", "server:app", "--host", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = "http://127.0.0.1:8000"
    try:
        with httpx.Client(timeout=2, trust_env=False) as client:
            for _ in range(50):
                if process.poll() is not None:
                    raise RuntimeError("MCP process exited")
                try:
                    if client.get(base + "/healthz").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("MCP startup timeout")
        probe(base + "/mcp", "test-key")
        with httpx.Client(timeout=2, trust_env=False) as client:
            ready = client.get(base + "/readyz")
            if ready.status_code != 200 or ready.json()["status"] != "ready":
                raise RuntimeError(
                    "Readiness not reported ready: HTTP %s body %s"
                    % (ready.status_code, ready.text)
                )
    finally:
        process.terminate()


if __name__ == "__main__":
    main()
