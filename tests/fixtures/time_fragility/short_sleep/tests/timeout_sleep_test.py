import time

from customer_rehearsal import rehearse


def test_child_timeout_sleeps_under_short_step_timeout():
    def slow(*_args, **_kwargs):
        time.sleep(2)
        return 0, "", ""

    rehearse(step_timeout=0.05, run=slow)
