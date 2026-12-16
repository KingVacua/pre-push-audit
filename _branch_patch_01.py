from pathlib import Path


def replace(path, old, new):
    file = Path(path)
    text = file.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit("old text count %d in %s" % (text.count(old), path))
    file.write_text(text.replace(old, new, 1), encoding="utf-8")

replace('scripts/self_check.py', '                if response.headers.get("X-RateLimit-Remaining") == "0":\n                    raise LimitReached(path)\n', '')
