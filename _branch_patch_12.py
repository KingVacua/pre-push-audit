replace('.github/self-check/self_check.py', '    used = 0\n', '    # Enables done before this call count toward the same per-run budget.\n    used = len(report["healed"])\n    performed = 0\n')
