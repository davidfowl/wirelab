"""Open the batch only when the owning watch can actually take the seat."""
from ..switch_build import change


def fix(source):
    source = change(source, "        turn.budget = retirement_budget(pick.eligible)\n", "")
    return change(source, "    turn.slot = NEVER\n    turn.budget -= 1", """    // A different watch can confirm first, but it cannot begin a batch.
    if turn.budget == 0 { turn.budget = retirement_budget(pick.eligible) }
    turn.slot = NEVER
    turn.budget -= 1""")
