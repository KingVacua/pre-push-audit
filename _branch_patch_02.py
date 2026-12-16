
replace(
    "scripts/check_hook_drift.py",
'    path = os.path.join(root, HOOK)\n    if not os.path.isfile(path):\n        return []\n    try:\n        with open(path, "rb") as handle:\n            mine = handle.read()\n    except OSError:\n        return []\n    if mine == theirs:\n        return []\n    label = "%s/%s" % (repo_name, HOOK) if repo_name else HOOK\n',
'    path = os.path.join(root, HOOK)\n    label = "%s/%s" % (repo_name, HOOK) if repo_name else HOOK\n    if not os.path.isfile(path):\n        return []\n    try:\n        with open(path, "rb") as handle:\n            mine = handle.read()\n    except OSError as error:\n        message = (\n            "P10 %s cannot be read (%s). Drift cannot be checked, so this copy may differ "\n            "from the canonical file." % (HOOK, error.strerror or error)\n        )\n        return ["%s:1: %s" % (label, message)]\n    if mine == theirs:\n        return []\n',
)
