replace('scripts/self_check.py', '    healed = []\n    for workflow in workflows:\n', '    healed = []\n    for workflow in workflows:\n        if len(healed) >= limit:\n            break\n')
