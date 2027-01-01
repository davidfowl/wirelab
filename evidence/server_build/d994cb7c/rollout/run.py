"""Rehearse RC10 → RC11 → RC10 for 12 minutes with the schedule and checks used for RC10."""
from evidence.server_build import edge
from evidence.server_build.b9923a21.rollout import run

RC10 = run.RC10
RC11 = "d994cb7ca370ceeabe4c288828105b030e11af51"


def targets(_=None):
    # Both are the load archives that the release workflow built. Both count outcomes.
    return tuple(edge.select(run.driver.BASE / v[:8], "dotnet", v) for v in (RC10, RC11))


class Monitor(run.Monitor):
    targets = staticmethod(targets)


if __name__ == "__main__":
    run.main(Monitor)
