// Generated from lean/Conditions.lean. Bits: failed If-Match, excluded, write.
static class ConditionTable {
    private static readonly int[] Cells = { 0, 0, 304, 412, 412, 412, 412, 412 };
    public static int Step(int predicates,int write) => Cells[predicates * 2 + write];
}
