from pathlib import Path


def replace(path, old, new):
    file = Path(path)
    text = file.read_text(encoding="utf-8")
    if old not in text:
        raise SystemExit("missing text in %s" % path)
    file.write_text(text.replace(old, new, 1), encoding="utf-8")


replace(
    "scripts/check_checker_drift.py",
'    try:\n        with open(path, "rb") as handle:\n            mine = handle.read()\n    except OSError:\n        return []\n',
'    try:\n        with open(path, "rb") as handle:\n            mine = handle.read()\n    except OSError as error:\n        message = (\n            "P21 %s cannot be read (%s). Drift cannot be checked, so this copy may differ "\n            "from the canonical file." % (CHECKER, error.strerror or error)\n        )\n        return ["%s:1: %s" % (label, message)]\n',
)
