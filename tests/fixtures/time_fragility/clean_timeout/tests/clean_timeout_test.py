import os
import signal
import subprocess

from customer_rehearsal import rehearse


def test_signal_replaces_sleep_and_wide_timeout():
    def fast(*_args, **_kwargs):
        os.kill(os.getpid(), signal.SIGALRM)
        return 0

    rehearse(step_timeout=10, run=fast)


def test_bounded_subprocess_below_step_timeout_passes():
    result = subprocess.run(["true"], timeout=0.1)
    rehearse(step_timeout=0.5)
    return result
