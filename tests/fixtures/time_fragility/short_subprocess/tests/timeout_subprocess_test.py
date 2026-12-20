import subprocess

from customer_rehearsal import rehearse


def test_long_subprocess_under_short_step_timeout():
    result = subprocess.run(["python3", "-c", "print(1)"], timeout=30)
    rehearse(step_timeout=0.2)
    return result
