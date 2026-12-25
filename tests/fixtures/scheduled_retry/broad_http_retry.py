import json
import time
import urllib.error
import urllib.request


def api(path):
    req = urllib.request.Request(
        "https://api.github.com/repos/KingVacua/VacuaInterval" + path
    )
    for attempt in range(3):
        try:
            with urllib.request.build_opener().open(req, timeout=20) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError:
            time.sleep(1)
    raise RuntimeError("request failed")
