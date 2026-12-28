import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.SelectionKey;
import java.nio.channels.SocketChannel;
import java.util.ArrayList;
import java.util.Arrays;

/**
 * One client. Only the thread of its loop touches it, and no call here ever waits.
 *
 * Input is read only while nothing is waiting to be written, so a client that does not read its
 * replies stops being read. A request is answered once its last byte, trailers included, is in.
 */
final class Connection {
    enum State { LINE, FIELDS, FIXED, SIZE, DATA, DATA_END, TRAILERS, LINGER, CLOSED }

    private enum Route { HELLO, ECHO, OTHER }

    final Loop loop;
    final SocketChannel channel;
    SelectionKey key;
    int index;                      // place in the loop's list

    State state = State.LINE;
    private boolean eof;            // the client has finished sending
    private boolean closing;        // no further request; close once the output is out
    boolean blocked;                // the socket would not take all of the output
    boolean waiting;                // the body needs big memory that is not free yet
    byte[] pending;                 // input that arrived while blocked or waiting

    // The clock of the present phase: when it began, bytes moved in it, last movement.
    long since, moved, lastMove;
    private long bodySince;         // since, kept while waiting

    long small, big;                // memory charged to this connection

    // An unfinished line.
    private byte[] line = Loop.NONE;
    private int lineLength;
    private boolean cr;

    // The request being read. begin() resets all of it.
    private boolean skipped;        // one empty line before the request
    private int sectionBytes, fields;
    private boolean http10, head, connect, https, host, close, expect, badExpect;
    private boolean chunked, unsupportedCoding, hasCoding, note;
    private long length;            // Content-Length, or -1
    private Route route;
    private long left;              // bytes to come in this body or chunk
    private int decoded, extensionBytes;

    // Content kept for the echo. Every slab before the last is full.
    private final ArrayList<byte[]> slabs = new ArrayList<>(1);
    private int stored;

    // Output that is not in the socket yet: outHead, then the stored content when sending.
    private byte[] outHead;
    private boolean sending;
    private int sent;

    Connection(Loop loop, SocketChannel channel) {
        this.loop = loop;
        this.channel = channel;
        since = lastMove = loop.now;
        begin();
    }

    private void begin() {
        state = State.LINE;
        skipped = false;
        sectionBytes = fields = 0;
        http10 = head = connect = https = host = close = expect = badExpect = false;
        chunked = unsupportedCoding = hasCoding = note = false;
        length = -1;
        route = Route.OTHER;
        left = 0;
        decoded = extensionBytes = 0;
        moved = 0;
        since = lastMove = loop.now;
    }

    // ── events ──

    void readable() throws IOException {
        if (blocked || waiting || state == State.CLOSED) return;
        ByteBuffer in = loop.in;
        in.clear();
        int n = channel.read(in);
        if (n > 0) {
            if (state != State.LINGER) input(in.array(), 0, n);
        } else if (n < 0) {
            eof = true;
            if (state == State.LINGER || idle()) {
                close();
            } else {
                refuse(400);                       // the request ends early
                settle();
            }
        }
    }

    void writable() throws IOException {
        if (!blocked) return;
        byte[] h = outHead;
        outHead = null;
        if (h != null) charge(-h.length);
        if (write(h == null ? Loop.NONE : h, 0, h == null ? 0 : h.length)) resume();
        else settle();
    }

    /** Go on with input that was put aside. */
    void resume() throws IOException {
        if (state == State.CLOSED || state == State.LINGER) return;
        byte[] p = pending;
        if (p != null && !closing) {
            pending = null;
            charge(-p.length);
            input(p, 0, p.length);
        } else {
            settle();
        }
    }

    private void input(byte[] b, int off, int end) throws IOException {
        off = parse(b, off, end);
        if (state == State.CLOSED) return;
        if (!blocked) flush();
        if (off < end && !closing && state != State.CLOSED && state != State.LINGER) {
            if (blocked || waiting) {
                pending = Arrays.copyOfRange(b, off, end);
                charge(pending.length);
            } else {
                throw new IllegalStateException("input left over");
            }
        }
        settle();
    }

    /** Send what this turn produced, finish the connection if it is over, and choose what to wait for. */
    private void settle() throws IOException {
        if (state == State.CLOSED) return;
        if (!blocked) flush();
        if (!blocked && closing && state != State.LINGER) shut();
        if (state == State.CLOSED) return;
        int ops = blocked ? SelectionKey.OP_WRITE : waiting ? 0 : SelectionKey.OP_READ;
        if (key.interestOps() != ops) key.interestOps(ops);
    }

    boolean idle() {
        return state == State.LINE && lineLength == 0 && !cr;
    }

    // ── time ──

    boolean expired(long now) {
        long limit;
        if (state == State.LINGER) limit = Limits.LINGER;
        else if (blocked) limit = Limits.TRANSFER + moved / Limits.RATE;
        else if (waiting) limit = Limits.MEMORY_WAIT;
        else if (idle()) limit = Limits.IDLE;
        else if (state == State.LINE || state == State.FIELDS) limit = Limits.HEAD;
        else limit = Limits.TRANSFER + moved / Limits.RATE;
        return now - since >= limit;
    }

    void expire() throws IOException {
        if (state == State.LINGER || blocked || idle()) close();
        else end(waiting ? 503 : 408);
    }

    /** End this connection to free what it holds. */
    void shed() throws IOException {
        if (state == State.LINGER || blocked || idle()) close();
        else end(503);
    }

    /**
     * A refusal from outside the connection's own turn. Nothing is unsent here, so the socket has
     * room for a small reply; if it has not, the client goes without.
     */
    private void end(int status) throws IOException {
        channel.write(ByteBuffer.wrap(loop.bareRefusal(status)));
        shut();
        if (state != State.CLOSED) key.interestOps(SelectionKey.OP_READ);
    }

    /** Close in two steps, so that a reset cannot destroy a reply the client has not read yet. */
    private void shut() throws IOException {
        release();
        if (eof) {
            close();
            return;
        }
        state = State.LINGER;
        blocked = waiting = false;
        since = loop.now;
        channel.shutdownOutput();
    }

    void close() {
        if (state == State.CLOSED) return;
        state = State.CLOSED;
        release();
        loop.forget(this);
        if (key != null) key.cancel();
        try {
            channel.close();
        } catch (IOException e) {
            // Nothing is left to do for it.
        }
    }

    // ── memory ──

    private void charge(long n) throws IOException {
        small += n;
        loop.small += n;
        if (n > 0 && loop.small > loop.smallLimit) loop.relieveSmall(this);
    }

    private void release() {
        dropContent();
        line = Loop.NONE;
        lineLength = 0;
        cr = false;
        pending = null;
        outHead = null;
        waiting = false;
        loop.small -= small;
        small = 0;
    }

    private void dropContent() {
        for (int i = 0; i < slabs.size(); i++) dropSlab(i);
        slabs.clear();
        stored = sent = 0;
        sending = false;
        loop.big -= big;
        big = 0;
        loop.holders.remove(this);
    }

    private void dropSlab(int i) {
        byte[] s = slabs.set(i, null);
        if (s == null) return;
        if (i == 0) {
            small -= s.length;
            loop.small -= s.length;
        } else {
            loop.free.push(s);
        }
    }

    /** Big memory this body may still need, all of it reserved at once. */
    long need() {
        long total = chunked ? Limits.BODY : length;
        return (total + Limits.SLAB - 1) / Limits.SLAB * Limits.SLAB - Limits.SLAB;
    }

    void granted() {
        big = need();
        if (waiting) {
            waiting = false;
            since = bodySince + (loop.now - since);     // the wait was not the client's doing
            lastMove = loop.now;
        }
    }

    /** Keep content for the echo. Returns how much was taken; less than n means waiting for memory. */
    private int store(byte[] b, int off, int n) throws IOException {
        int taken = 0;
        while (taken < n) {
            int at = stored % Limits.SLAB, room;
            if (stored < Limits.SLAB) {
                byte[] first = slabs.isEmpty() ? Loop.NONE : slabs.get(0);
                int want = Math.min(Limits.SLAB, stored + n - taken);
                if (first.length < want) {
                    byte[] more = Arrays.copyOf(first, Math.min(Limits.SLAB, Math.max(want, 2 * first.length)));
                    if (slabs.isEmpty()) slabs.add(more);
                    else slabs.set(0, more);
                    charge(more.length - first.length);
                }
                room = slabs.get(0).length - at;
            } else {
                if (at == 0) {
                    if (big == 0 && !loop.reserve(this)) {
                        waiting = true;
                        bodySince = since;
                        since = loop.now;
                        return taken;
                    }
                    slabs.add(loop.slab());
                }
                room = Limits.SLAB - at;
            }
            int k = Math.min(room, n - taken);
            System.arraycopy(b, off + taken, slabs.get(stored / Limits.SLAB), at, k);
            stored += k;
            taken += k;
        }
        return taken;
    }

    // ── input ──

    /** Consumes input until it runs out, the output blocks, memory runs out or the connection ends. */
    private int parse(byte[] b, int off, int end) throws IOException {
        while (off < end && !closing && !blocked && !waiting) {
            switch (state) {
                case LINE, FIELDS, SIZE, TRAILERS -> off = line(b, off, end);
                case FIXED, DATA -> {
                    int n = (int) Math.min(left, end - off);
                    int k = route == Route.ECHO ? store(b, off, n) : n;
                    off += k;
                    left -= k;
                    decoded += k;
                    if (k > 0) {
                        moved = decoded;
                        lastMove = loop.now;
                    }
                    if (left == 0) {
                        if (state == State.FIXED) finish();
                        else state = State.DATA_END;
                    }
                }
                case DATA_END -> {
                    byte c = b[off++];
                    if (c != (cr ? '\n' : '\r')) {
                        refuse(400);
                    } else if (cr) {
                        cr = false;
                        state = State.SIZE;
                    } else {
                        cr = true;
                    }
                }
                default -> {
                    return end;
                }
            }
        }
        return off;
    }

    /** Takes bytes up to the end of one line and acts on it if it is complete. */
    private int line(byte[] b, int off, int end) throws IOException {
        if (state == State.LINE && idle()) since = loop.now;       // the head begins
        int start = off;
        boolean done = false;
        int size = lineLength;
        while (off < end) {
            byte c = b[off++];
            if (cr) {
                if (c != '\n') {
                    refuse(400);
                    return end;
                }
                done = true;
                break;
            }
            if (c == '\r') {
                cr = true;
            } else if (c >= 0 && c < ' ' && c != '\t' || c == 0x7f) {
                refuse(400);
                return end;
            } else if (++size > Limits.LINE) {
                refuse(state == State.LINE ? 414 : state == State.SIZE ? 400 : 431);
                return end;
            }
        }
        int fresh = size - lineLength;
        if (!done || lineLength > 0) {
            if (size > line.length) {
                byte[] more = Arrays.copyOf(line, Math.min(Limits.LINE, Math.max(size, Math.max(128, 2 * line.length))));
                charge(more.length - line.length);
                line = more;
            }
            System.arraycopy(b, start, line, lineLength, fresh);
            lineLength = size;
        }
        if (state != State.SIZE && sectionBytes + size + 2 > Limits.SECTION) {
            refuse(431);
            return end;
        }
        if (!done) return off;
        cr = false;
        if (lineLength > 0) {
            byte[] whole = line;
            line = Loop.NONE;
            lineLength = 0;
            charge(-whole.length);
            act(whole, 0, size);
        } else {
            act(b, start, start + size);
        }
        return off;
    }

    private void act(byte[] b, int from, int to) throws IOException {
        if (state != State.SIZE) sectionBytes += to - from + 2;
        switch (state) {
            case LINE -> {
                if (from < to) {
                    requestLine(b, from, to);
                } else if (skipped) {
                    refuse(400);
                } else {
                    skipped = true;
                    sectionBytes = 0;
                    since = loop.now;
                }
            }
            case FIELDS -> {
                if (from == to) headDone();
                else field(b, from, to);
            }
            case SIZE -> chunkSize(b, from, to);
            case TRAILERS -> {
                if (from == to) finish();
                else field(b, from, to);
            }
            default -> throw new IllegalStateException();
        }
    }

    private void requestLine(byte[] b, int from, int to) throws IOException {
        int one = Syntax.find(b, from, to, ' ');
        int two = one < 0 ? -1 : Syntax.find(b, one + 1, to, ' ');
        if (two < 0 || two == one + 1 || !Syntax.token(b, from, one)) {
            refuse(400);
            return;
        }
        int v = two + 1;
        if (to - v != 8 || !Syntax.same(b, v, v + 5, "HTTP/") || !Syntax.digit(b[v + 5])
                || b[v + 6] != '.' || !Syntax.digit(b[v + 7])) {
            refuse(400);
            return;
        }
        if (b[v + 5] != '1') {
            refuse(505);
            return;
        }
        http10 = b[v + 7] == '0';
        close = http10;
        head = Syntax.same(b, from, one, "HEAD");
        connect = Syntax.same(b, from, one, "CONNECT");
        int t = one + 1;
        if (connect) {
            if (!Syntax.authority(b, t, two, true)) {
                refuse(400);
                return;
            }
            close = true;                   // the client may go on as if it had a tunnel
        } else if (b[t] == '*') {
            if (two != t + 1 || !Syntax.same(b, from, one, "OPTIONS")) {
                refuse(400);
                return;
            }
        } else {
            int path = t;
            if (b[t] != '/') {
                int slashes = Math.min(two, t + 8);
                if (Syntax.sameName(b, t, Math.min(two, t + 7), "http://")) path = t + 7;
                else if (Syntax.sameName(b, t, slashes, "https://")) path = t + 8;
                else {
                    refuse(400);
                    return;
                }
                https = path == t + 8;
                int a = path;
                while (path < two && b[path] != '/' && b[path] != '?') path++;
                if (!Syntax.authority(b, a, path, false)) {
                    refuse(400);
                    return;
                }
            }
            int end = Syntax.path(b, path, two);
            if (end < 0) {
                refuse(400);
                return;
            }
            boolean root = end == path || end == path + 1;
            if (root && (head || Syntax.same(b, from, one, "GET"))) route = Route.HELLO;
            else if (Syntax.same(b, path, end, "/echo") && Syntax.same(b, from, one, "POST")) route = Route.ECHO;
        }
        state = State.FIELDS;
    }

    /** One field line of the head or of the trailer section. */
    private void field(byte[] b, int from, int to) throws IOException {
        if (++fields > Limits.FIELDS) {
            refuse(431);
            return;
        }
        int colon = Syntax.find(b, from, to, ':');
        if (colon < 0 || !Syntax.token(b, from, colon)) {      // a folded line fails here as well
            refuse(400);
            return;
        }
        int x = colon + 1, y = to;
        while (x < y && Syntax.blank(b[x])) x++;
        while (y > x && Syntax.blank(b[y - 1])) y--;

        if (state == State.TRAILERS) {
            // Every other trailer field is ignored. None may change the framing or the routing.
            if (Syntax.sameName(b, from, colon, "x-note") && Syntax.same(b, x, y, "end")) note = true;
            return;
        }
        boolean ok = true;
        if (Syntax.sameName(b, from, colon, "host")) {
            ok = !host && Syntax.authority(b, x, y, false);
            host = true;
        } else if (Syntax.sameName(b, from, colon, "content-length")) {
            ok = length < 0 && (length = Syntax.length(b, x, y)) >= 0;
        } else if (Syntax.sameName(b, from, colon, "transfer-encoding")) {
            int c = Syntax.codings(b, x, y);
            ok = !hasCoding && c != Syntax.BAD;
            hasCoding = true;
            chunked = c == 0;
            unsupportedCoding = c == Syntax.UNSUPPORTED;
        } else if (Syntax.sameName(b, from, colon, "connection")) {
            if (Syntax.listHas(b, x, y, "close")) close = true;
        } else if (Syntax.sameName(b, from, colon, "expect")) {
            if (Syntax.sameName(b, x, y, "100-continue")) expect = true;
            else if (x < y) badExpect = true;
        }
        if (!ok) refuse(400);
    }

    private void headDone() throws IOException {
        int status = 0;
        if (!host && !http10) status = 400;
        else if (hasCoding && (length >= 0 || http10)) status = 400;
        else if (unsupportedCoding) status = 501;
        else if (badExpect && !http10) status = 417;
        else if (length > Limits.BODY) status = 413;
        else if (https) status = 421;
        if (status != 0) {
            refuse(status);
            return;
        }
        if (!chunked && length <= 0) {
            finish();
            return;
        }
        since = lastMove = loop.now;
        moved = 0;
        left = length;
        state = chunked ? State.SIZE : State.FIXED;
        if (expect && !http10) loop.put(Loop.CONTINUE);
    }

    private void chunkSize(byte[] b, int from, int to) throws IOException {
        long n = 0;
        int i = from, h;
        while (i < to && (h = Syntax.hex(b[i])) >= 0) {
            i++;
            n = Math.min(n * 16 + h, Limits.BODY + 1L);
        }
        // Digits beyond any real size are padding and share the budget of the extensions.
        extensionBytes += to - i + Math.max(0, i - from - Limits.CHUNK_DIGITS);
        if (i == from || extensionBytes > Limits.CHUNK_EXTENSIONS || !Syntax.extensions(b, i, to)) {
            refuse(400);
        } else if (n > Limits.BODY - decoded) {
            refuse(413);
        } else if (n == 0) {
            state = State.TRAILERS;
            sectionBytes = fields = 0;
        } else {
            left = n;
            state = State.DATA;
        }
    }

    // ── output ──

    /** The request is complete. Answer it. */
    private void finish() throws IOException {
        switch (route) {
            case HELLO -> loop.reply(Loop.HELLO, close, head);
            case OTHER -> loop.reply(Loop.NOT_FOUND, close, head);
            case ECHO -> {
                loop.echoHead(stored, note, close);
                if (stored > 0) {
                    sending = true;
                    long kept = Math.max(0, (slabs.size() - 1L) * Limits.SLAB);
                    loop.big -= big - kept;                    // a chunked body reserved the most it could need
                    big = kept;
                }
            }
        }
        if (close) closing = true;
        else begin();
        if (sending || loop.outLength >= Limits.OUT_BATCH) flush();
    }

    private void refuse(int status) {
        dropContent();
        loop.refusal(status);
        closing = true;
    }

    private void flush() throws IOException {
        int n = loop.outLength;
        loop.outLength = 0;
        if (n > 0 || sending) write(loop.out, 0, n);
    }

    /** Writes h[pos, end) and then the stored content. False when the socket is full. */
    private boolean write(byte[] h, int pos, int end) throws IOException {
        ByteBuffer[] v = loop.vector;
        while (pos < end || sending) {
            int count = 0;
            if (pos < end) v[count++] = ByteBuffer.wrap(h, pos, end - pos);
            if (sending) {
                for (int at = sent; at < stored && count < v.length; ) {
                    int off = at % Limits.SLAB, n = Math.min(Limits.SLAB - off, stored - at);
                    v[count++] = ByteBuffer.wrap(slabs.get(at / Limits.SLAB), off, n);
                    at += n;
                }
            }
            long n = channel.write(v, 0, count);
            Arrays.fill(v, 0, count, null);
            if (n == 0) {
                if (!blocked) {
                    blocked = true;
                    since = lastMove = loop.now;
                    moved = 0;
                }
                if (pos < end) {
                    outHead = Arrays.copyOfRange(h, pos, end);
                    charge(outHead.length);
                }
                return false;
            }
            moved += n;
            lastMove = loop.now;
            int k = (int) Math.min(n, end - pos);
            pos += k;
            if (sending) advance((int) n - k);
        }
        if (blocked) {
            blocked = false;
            since = lastMove = loop.now;                       // the next phase starts only now
        }
        moved = decoded;
        return true;
    }

    private void advance(int n) {
        int before = sent / Limits.SLAB;
        sent += n;
        if (sent == stored) {
            dropContent();
            return;
        }
        for (int i = before; i < sent / Limits.SLAB; i++) {
            dropSlab(i);
            if (i > 0) {
                big -= Limits.SLAB;
                loop.big -= Limits.SLAB;
            }
        }
    }
}
