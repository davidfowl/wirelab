"""Rehearse RC11 → RC12 → fresh RC11 on the existing 720-second schedule."""
from evidence.server_build import edge
from evidence.server_build.b9923a21.rollout import run
from evidence.server_build.d994cb7c.rollout.run import RC11

RC12 = "d51511ae8699eb29d245fb567d4023be4c765568"


def targets():
    return tuple(edge.select(run.driver.BASE / v[:8], "dotnet", v) for v in (RC11, RC12))


class Monitor(run.Monitor):
    targets = staticmethod(targets)


if __name__ == "__main__":
    run.main(Monitor)
