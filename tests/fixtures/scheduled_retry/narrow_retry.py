import json
import time
import urllib.error
import urllib.request

TRANSIENT = (429, 500, 502, 503, 504)


def api(path):
    req = urllib.request.Request(
        "https://api.github.com/repos/KingVacua/VacuaInterval" + path
    )
    for attempt in range(3):
        try:
            with urllib.request.build_opener().open(req, timeout=20) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code not in TRANSIENT or attempt == 2:
                raise
            time.sleep(2 ** attempt)
