"""Require each changed caller to fail on the same closing Upgrade response."""
from conformance import close_policy, handoff, tunnel


def scope_control(command):
    print("Changed caller passed", handoff.check([*command, "--handoff"]), "handoff and",
          tunnel.check(command), "destination schedules.")
    try:
        close_policy.check([*command, "--handoff"])
    except ValueError as error:
        if str(error) != "close.compat-upgrade.101 width=1: expected failed, got 101":
            raise
        print("Observer caught", error)
    else:
        raise ValueError("missed compatibility on Upgrade")
