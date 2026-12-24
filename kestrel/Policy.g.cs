// Generated from lean/Policy.lean via generate.py.
enum Role { Request, Response, NoBody, Handoff }
enum Transfer { Absent, Chunked, Other, Invalid }
enum Length { Absent, Valid, Invalid }
enum Mode { Empty, Fixed, Chunks, Eof, Switch, Reject }
static class Policy {
    private static readonly Mode[] Table = {
    Mode.Empty, Mode.Fixed, Mode.Reject,
    Mode.Chunks, Mode.Reject, Mode.Reject,
    Mode.Reject, Mode.Reject, Mode.Reject,
    Mode.Reject, Mode.Reject, Mode.Reject,
    Mode.Eof, Mode.Fixed, Mode.Reject,
    Mode.Chunks, Mode.Reject, Mode.Reject,
    Mode.Eof, Mode.Reject, Mode.Reject,
    Mode.Reject, Mode.Reject, Mode.Reject,
    Mode.Empty, Mode.Empty, Mode.Empty,
    Mode.Empty, Mode.Empty, Mode.Empty,
    Mode.Empty, Mode.Empty, Mode.Empty,
    Mode.Empty, Mode.Empty, Mode.Empty,
    Mode.Switch, Mode.Switch, Mode.Switch,
    Mode.Switch, Mode.Switch, Mode.Switch,
    Mode.Switch, Mode.Switch, Mode.Switch,
    Mode.Switch, Mode.Switch, Mode.Switch,
    };
    public static Mode Select(Role role, Transfer te, Length cl) =>
        Table[(int)role * 12 + (int)te * 3 + (int)cl];
}
