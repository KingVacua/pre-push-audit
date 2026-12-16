replace('.github/self-check/self_check.py', '                if response.headers.get("X-RateLimit-Remaining") == "0":\n                    raise LimitReached(path)\n', '')
