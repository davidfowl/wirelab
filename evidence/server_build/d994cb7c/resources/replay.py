"""Recompute the RC11 resource results from the saved samples, without running the servers."""
from pathlib import Path

from evidence.server_build.b9923a21.resources import replay as rc10

if __name__ == "__main__":
    # The same checks and thresholds as for RC10, on this candidate's files.
    rc10.HERE = Path(__file__).parent
    rc10.RC = rc10.HERE.parent
    rc10.replay(rc10.HERE)
