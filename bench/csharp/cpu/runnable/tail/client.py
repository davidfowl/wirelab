"""Run the timestamped FIFO client across the runnable workload's windows."""
from bench.csharp.idle_buffers.input.adaptive.latency.client import build_client, client_source
from ..build import WINDOWS


def source(go=None):
    go = client_source() if go is None else go
    for old, new in (
        ("// load PORT OUTPUT.", "// load PORT OUTPUT SENDERS."),
        ("const peers, senders, warm, measured = 1000, 4, 12000, 20000",
         f"const peers, windows, warm, measured = 1000, {WINDOWS}, 12000, 20000"),
        ('''if len(os.Args) != 3 {
\t\tpanic("usage: load PORT OUTPUT")
\t}''', '''if len(os.Args) != 4 || (os.Args[3] != "1" && os.Args[3] != "4") {
\t\tpanic("usage: load PORT OUTPUT SENDERS (1 or 4)")
\t}
\tsenders, err := strconv.Atoi(os.Args[3])
\tmust(err)'''),
        ("warm+measured+peers", "warm+windows*measured+peers"),
        ("var buffers [senders][64 << 10]byte", "buffers := make([][64 << 10]byte, senders)"),
        ('wait("go")\n\trun(1, rows[warm:warm+measured])\n\tfmt.Println(measured)',
         '''for phase := 1; phase <= windows; phase++ {
\t\twait("go")
\t\tstart := warm + (phase-1)*measured
\t\trun(phase, rows[start:start+measured])
\t\tfmt.Println(measured)
\t}'''),
        ("run(2, rows[warm+measured:])", "run(windows+1, rows[warm+windows*measured:])"),
    ):
        if go.count(old) != 1:
            raise ValueError("review timestamped client before repeating measured windows")
        go = go.replace(old, new)
    return go


def build(work):
    build_client(work, source())
