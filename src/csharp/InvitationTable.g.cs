// Generated from lean/Invitation.lean via generate.py. Columns are other, bare 100-continue.
static class InvitationTable {
    private static readonly int[] Cells = { 2, 1, 2, 1, 2, 2 };
    public static int Step(int state, int column) => Cells[state * 2 + column];
}
