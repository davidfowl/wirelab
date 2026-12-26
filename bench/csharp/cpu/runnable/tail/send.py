"""Append the client's observed Write duration to each checked socket turn."""
from . import client


def source(control=False):
    go = client.source()
    edits = [
        ("(bool, time.Time) {", "(bool, time.Time, int64) {"),
        ("_, err := c.peer.Write(request)\n\tmust(err)", """n, err := c.peer.Write(request)
\twritten := time.Since(sent).Nanoseconds()
\tmust(err)
\tif n != len(request) {
\t\tpanic("short request write")
\t}"""),
        ("return keep, sent\n", "return keep, sent, written\n"),
        ("keep, sent := exchange(", "keep, sent, written := exchange("),
        ("setup, exchange, sent int64", "setup, exchange, sent, write int64"),
        ("sent.Sub(epoch).Nanoseconds()}", "sent.Sub(epoch).Nanoseconds(), written}"),
        ("r.exchange, r.sent)", "r.exchange, r.sent, r.write)"),
    ]
    if control:
        # Distinct peers, visited exactly once each in the final FIFO sweep.
        edits.extend([
            ("idle := make(chan *socket, peers)", "low, high := 65536, 0\n\tidle := make(chan *socket, peers)"),
            ("idle <- &socket{c: c, port: c.peer.LocalAddr().(*net.TCPAddr).Port}",
             """p := c.peer.LocalAddr().(*net.TCPAddr).Port
\t\tlow, high = min(low, p), max(high, p)
\t\tidle <- &socket{c: c, port: p}"""),
            ("want, buffer []byte)", "want, buffer []byte, before, after bool)"),
            ("want, buffers[i][:])", "want, buffers[i][:], phase == windows+1 && s.port == low, "
                                    "phase == windows+1 && s.port == high)"),
            ("n, err := c.peer.Write(request)", """if before {
\t\ttime.Sleep(25 * time.Millisecond)
\t}
\tn, err := c.peer.Write(request)
\tif after {
\t\ttime.Sleep(25 * time.Millisecond)
\t}"""),
        ])
    for old, new in edits:
        if go.count(old) != 1:
            raise ValueError("review client write timestamps")
        go = go.replace(old, new)
    return go


def build(work, control=False):
    client.build_client(work, source(control))
