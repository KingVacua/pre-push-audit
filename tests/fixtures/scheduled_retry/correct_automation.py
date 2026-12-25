import json
import os
import urllib.request


def api(path):
    req = urllib.request.Request(
        "https://api.github.com/repos/KingVacua/VacuaInterval" + path,
        headers={
            "Authorization": "Bearer " + os.environ["GH_READ_TOKEN"],
            "Accept": "application/vnd.github+json",
            "User-Agent": "BOOK-VACUA-adaptive/1",
        },
    )
    with urllib.request.build_opener().open(req, timeout=20) as response:
        raw = response.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("API response too large")
    return json.loads(raw)
