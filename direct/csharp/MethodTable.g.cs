// Generated from lean/Methods.lean. GET, HEAD, POST, OPTIONS, unsupported.
static class MethodTable {
    private static readonly int[] Cells = {
        404, 404, 404, 404, 501,
        0, 0, 405, 204, 501,
        405, 405, 0, 204, 501,
        0, 405, 405, 204, 501,
    };
    private static readonly string[] Methods = { "", "GET, HEAD, OPTIONS", "POST, OPTIONS", "GET, OPTIONS" };
    public static int Step(int resource, int verb) => Cells[resource * 5 + verb];
    public static string Allow(int resource) => Methods[resource];
}
