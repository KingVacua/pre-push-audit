import time

from customer_rehearsal import rehearse


def test_one_step_timeout_applies_to_all_steps_while_step_sleeps():
    def slow(*_args, **_kwargs):
        time.sleep(1)
        return 0

    rehearse(step_timeout=5, run=slow)
