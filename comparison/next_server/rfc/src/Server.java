import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.StandardSocketOptions;
import java.nio.ByteBuffer;
import java.nio.channels.CancelledKeyException;
import java.nio.channels.SelectionKey;
import java.nio.channels.Selector;
import java.nio.channels.ServerSocketChannel;
import java.nio.channels.SocketChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;

import java.util.Iterator;
import java.util.TreeSet;

/**
 * An HTTP/1.1 server on one thread. The thread never blocks on a client: every socket is
 * non-blocking, each event does a bounded amount of work, and every wait has a time limit.
 */
public final class Server {
    static final int MAX_CONNECTIONS = 8192;
    static final int SPARE = 16; // descriptors kept free when the system has fewer than that
    static final int READ = 16 << 10;
    /**
     * Fixed, and small, so that a crowd of clients cannot fill the memory the kernel has for all of
     * TCP. Past that limit Linux resets sockets that close with a response still in flight.
     */
    static final int SOCKET_BUFFER = 64 << 10;
    static final int MAX_BUFFERS = 16; // segments in one write

    // Milliseconds
    static final long IDLE_TIME = 120_000;
    static final long HEADER_TIME = 20_000;
    static final long STALL_TIME = 20_000; // no progress at all in a body or a response
    static final long TRANSFER_TIME = 30_000; // plus the time that MIN_RATE allows
    static final long MIN_RATE = 8; // bytes per millisecond
    static final long LINGER_TIME = 5_000;
    static final long PAUSE_TIME = 30_000;
    static final long SWEEP = 250;

    // When memory is short, a connection that holds BIG memory must be faster than this.
    static final long WINDOW = 1_000;
    static final long WINDOW_BYTES = 32 << 10;
    static final long BUSY_AGE = 5_000;
    static final long BUSY_RATE = 128;

    private final Selector selector;
    private final ServerSocketChannel listener;
    private final SelectionKey acceptKey;
    private final Memory memory = new Memory();
    private final ArrayList<Conn> connections = new ArrayList<>();
    /** Uploads that wait for BIG memory, by age. They hold no BIG memory while they wait. */
    private final TreeSet<Conn> paused = new TreeSet<>((a, b) -> Long.compare(a.serial, b.serial));
    private boolean newestNext;
    private final byte[] readBytes = new byte[READ];
    private final ByteBuffer readBuffer = ByteBuffer.wrap(readBytes);
    private long serial;
    private long now;
    private int limit = MAX_CONNECTIONS;
    private long acceptAgain; // 0 unless accepting stopped because the system refused

    public static void main(String[] args) throws IOException {
        int port = -1;
        try {
            if (args.length == 1) port = Integer.parseInt(args[0]);
        } catch (NumberFormatException e) {
            // reported below
        }
        if (port < 0 || port > 65535) {
            System.err.println("usage: server PORT");
            System.exit(2);
        }
        warmUp();
        new Server(port).run();
    }

    /**
     * Parses a few requests before listening. This loads the classes that answer them, which could
     * fail later when clients have used up the file descriptors.
     */
    private static void warmUp() {
        String[] requests = {
            "GET / HTTP/1.1\r\nHost: [::1.2.3.4]:80\r\nConnection: close\r\n\r\n",
            "POST /echo HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\nTransfer-Encoding: chunked\r\n\r\n1;a=\"b\"\r\nx\r\n0\r\nX-Note: end\r\n\r\n",
            "HEAD http://a/ HTTP/1.0\r\nContent-Length: 1, 1\r\n\r\nx",
            "BAD\r\n",
        };
        for (int i = 0; i < 400; i++) {
            Conn c = new Conn(null, new Memory(), 0, 0);
            c.buf = requests[i % requests.length].getBytes(StandardCharsets.ISO_8859_1);
            c.end = c.buf.length;
            try {
                while (!c.closing && c.off < c.end && c.step()) { }
            } catch (HttpError e) {
                c.refuse(e.status);
            }
        }
    }

    private Server(int port) throws IOException {
        selector = Selector.open();
        listener = ServerSocketChannel.open();
        listener.setOption(StandardSocketOptions.SO_REUSEADDR, true);
        listener.setOption(StandardSocketOptions.SO_RCVBUF, SOCKET_BUFFER);
        listener.bind(new InetSocketAddress(InetAddress.getByAddress(new byte[] {127, 0, 0, 1}), port), 4096);
        listener.configureBlocking(false);
        acceptKey = listener.register(selector, SelectionKey.OP_ACCEPT);
    }

    private static long clock() {
        return System.nanoTime() / 1_000_000 + (1L << 40); // positive, so that 0 can mean "not set"
    }

    private void run() {
        now = clock();
        long nextSweep = now + SWEEP;
        while (true) {
            try {
                selector.select(Math.max(1, nextSweep - now));
                now = clock();
                Iterator<SelectionKey> keys = selector.selectedKeys().iterator();
                while (keys.hasNext()) {
                    SelectionKey key = keys.next();
                    keys.remove();
                    if (key == acceptKey) accept();
                    else event((Conn) key.attachment());
                    while (memory.used[Memory.SMALL] > Memory.SMALL_LIMIT && evictSmall()) { }
                }
                now = clock();
                if (now >= nextSweep) {
                    sweep();
                    nextSweep = now + SWEEP;
                }
                resumePaused(false);
            } catch (Throwable t) {
                // A fault that belongs to no connection. Keep serving the others.
                report(t);
            }
        }
    }

    private static void report(Throwable t) {
        try {
            System.err.println("server: " + t);
            if (!(t instanceof OutOfMemoryError) && t.getStackTrace().length > 0) System.err.println("  at " + t.getStackTrace()[0]);
        } catch (Throwable ignored) {
            // Reporting must not stop the server.
        }
    }

    // ---- Accepting

    private void accept() {
        int evicted = 0;
        for (int i = 0; i < 64 && evicted < SPARE / 2; i++) {
            SocketChannel channel;
            try {
                channel = listener.accept();
            } catch (IOException e) {
                // Most likely no file descriptors. Stay below that number from now on, and try again
                // soon, without spinning. A closed descriptor is free only after the next select.
                report(e);
                limit = Math.max(SPARE, connections.size() - SPARE);
                for (int k = 0; k < SPARE; k++) evictForSlot();
                acceptKey.interestOps(0);
                acceptAgain = now + 100;
                return;
            }
            if (channel == null) return;
            if (connections.size() >= limit) {
                evictForSlot();
                evicted++;
            }
            try {
                channel.configureBlocking(false);
                channel.setOption(StandardSocketOptions.TCP_NODELAY, true);
                channel.setOption(StandardSocketOptions.SO_SNDBUF, SOCKET_BUFFER);
                Conn c = new Conn(channel, memory, ++serial, now);
                c.key = channel.register(selector, SelectionKey.OP_READ, c);
                c.index = connections.size();
                connections.add(c);
            } catch (IOException | RuntimeException | OutOfMemoryError e) {
                try {
                    channel.close();
                } catch (IOException ignored) {
                    // Nothing more to release.
                }
            }
        }
    }

    /** Closes the connection that loses least: closing ones, then the longest idle, then the oldest request. */
    private void evictForSlot() {
        Conn victim = null;
        long best = Long.MAX_VALUE;
        for (Conn c : connections) {
            long since = c.lingering ? c.lingerUntil - LINGER_TIME - (1L << 39)
                : c.started != 0 ? c.started
                : c.outStarted != 0 ? c.outStarted
                // Not at once: a client that has just connected needs time to send its request.
                : now - c.lastProgress > 1000 ? c.lastProgress - (1L << 38) : c.lastProgress;
            if (since < best) {
                best = since;
                victim = c;
            }
        }
        if (victim != null) close(victim);
    }

    // ---- Events of one connection

    private void event(Conn c) {
        if (c.closed) return;
        try {
            if (c.lingering) {
                discard(c);
            } else if (c.outBytes > 0) {
                advance(c); // only writing was asked for
            } else if (read(c)) {
                advance(c);
            }
            interest(c);
        } catch (IOException | CancelledKeyException e) {
            close(c); // the client is gone
        } catch (Throwable t) {
            report(t);
            close(c);
        }
    }

    private void interest(Conn c) {
        if (c.closed) return;
        int ops;
        if (c.lingering) ops = SelectionKey.OP_READ;
        else if (c.outBytes > 0) ops = SelectionKey.OP_WRITE;
        else if (c.pausedAt != 0 || c.eof) ops = 0;
        else ops = SelectionKey.OP_READ;
        if (c.key.interestOps() != ops) c.key.interestOps(ops);
    }

    /** Reads once. False when there is nothing new to parse. */
    private boolean read(Conn c) throws IOException {
        int n;
        if (c.in != null) {
            int length = c.inEnd - c.inOff;
            int size = c.in.length;
            if (size - length < 1024) size *= 2;
            if (size != c.in.length || c.inOff > 0) {
                byte[] to = size == c.in.length ? c.in : new byte[size];
                System.arraycopy(c.in, c.inOff, to, 0, length);
                memory.charge(c, Memory.SMALL, size - c.in.length);
                c.in = to;
                c.inOff = 0;
                c.inEnd = length;
            }
            n = c.channel.read(ByteBuffer.wrap(c.in, length, Math.min(READ, size - length)));
            if (n > 0) c.inEnd += n;
            c.buf = c.in;
            c.off = 0;
            c.end = c.inEnd;
        } else {
            int most = READ;
            if (c.needsRoom()) {
                Memory.Segment last = c.body.peekLast();
                if (last == null || last.room() == 0) {
                    if (c.nextSegmentPool() == Memory.BIG && c.reserved == 0 && !admit(c, true)) {
                        c.pausedAt = now;
                        paused.add(c);
                        return false;
                    }
                    last = c.addSegment();
                }
                if (c.state == Conn.State.FIXED) {
                    // Straight into the body. The segment is never larger than what remains.
                    n = c.channel.read(ByteBuffer.wrap(last.bytes, last.end, last.room()));
                    if (n > 0) c.storedDirectly(n);
                    c.buf = readBytes;
                    c.off = c.end = 0;
                    return received(c, n);
                }
                most = Math.min(READ, last.room()); // decoding does not make it longer
            }
            readBuffer.clear().limit(most);
            n = c.channel.read(readBuffer);
            c.buf = readBytes;
            c.off = 0;
            c.end = Math.max(0, n);
        }
        return received(c, n);
    }

    private boolean received(Conn c, int n) {
        if (n == 0) {
            c.buf = null;
            return false;
        }
        if (n < 0) c.eof = true;
        else progress(c, n);
        return true;
    }

    private void progress(Conn c, int n) {
        c.lastProgress = now;
        c.windowBytes += n;
        c.bigBytes += n;
    }

    /** Parses, answers and writes until the connection has to wait for the client. */
    private void advance(Conn c) throws IOException {
        if (c.buf == null) { // came here to write, with input perhaps left over
            c.buf = c.in != null ? c.in : readBytes;
            c.off = c.in != null ? c.inOff : 0;
            c.end = c.in != null ? c.inEnd : 0;
        }
        while (true) {
            boolean needsInput = false;
            while (!c.closing && !needsInput && c.outBytes < Conn.OUT_LIMIT) {
                try {
                    if (c.started == 0 && c.off < c.end) c.started = now;
                    needsInput = !c.step();
                    if (c.inBody() && c.bodyStarted == 0) c.bodyStarted = now;
                } catch (HttpError e) {
                    c.refuse(e.status);
                }
                if (needsInput && c.eof && c.outBytes == 0) {
                    if (!c.inBody() && c.state == Conn.State.REQUEST_LINE && c.off == c.end) {
                        close(c); // a clean end between requests
                        return;
                    }
                    c.refuse(400);
                }
            }
            if (c.outBytes > 0) {
                write(c);
                if (c.outBytes > 0) break;
                if (!c.closing) continue;
            }
            if (c.closing) {
                if (c.eof) close(c);
                else linger(c);
                return;
            }
            break;
        }
        keepInput(c);
    }

    /** Copies unparsed bytes out of the shared buffer, or lets go of a buffer that is empty. */
    private void keepInput(Conn c) {
        int length = c.closing ? 0 : c.end - c.off;
        if (length == 0) {
            dropInput(c);
        } else if (c.buf == c.in) {
            c.inOff = c.off;
            c.inEnd = c.end;
        } else {
            c.in = new byte[Math.max(512, length)];
            memory.charge(c, Memory.SMALL, c.in.length);
            System.arraycopy(c.buf, c.off, c.in, 0, length);
            c.inOff = 0;
            c.inEnd = length;
        }
        c.buf = null;
    }

    private void dropInput(Conn c) {
        if (c.in != null) memory.charge(c, Memory.SMALL, -c.in.length);
        c.in = null;
        c.inOff = c.inEnd = 0;
        c.buf = null;
    }

    private void write(Conn c) throws IOException {
        if (c.outStarted == 0) {
            c.outStarted = now;
            c.outSent = 0;
            c.lastProgress = now;
        }
        // Enough for a whole 1 MiB echo when the client keeps up. After that others get a turn.
        for (int turn = 0; turn < 3 && c.outBytes > 0; turn++) {
            ByteBuffer[] buffers = new ByteBuffer[Math.min(MAX_BUFFERS, c.out.size())];
            int i = 0;
            for (Memory.Segment s : c.out) {
                if (i == buffers.length) break;
                buffers[i++] = ByteBuffer.wrap(s.bytes, s.off, s.end - s.off);
            }
            long n = c.channel.write(buffers);
            if (n <= 0) return;
            c.outBytes -= n;
            c.outSent += n;
            progress(c, (int) n);
            while (!c.out.isEmpty()) {
                Memory.Segment s = c.out.peekFirst();
                int k = (int) Math.min(n, s.end - s.off);
                s.off += k;
                n -= k;
                if (s.off < s.end) break;
                c.out.removeFirst();
                memory.release(c, s);
            }
        }
        if (c.outBytes == 0) {
            if (c.started != 0) c.started += now - c.outStarted; // that wait was not for this request
            c.outStarted = 0;
        }
    }

    // ---- Closing

    /** Sends FIN and reads on for a while, so that a reset does not destroy the last response. */
    private void linger(Conn c) throws IOException {
        dropInput(c);
        c.lingering = true;
        c.lingerUntil = now + LINGER_TIME;
        c.channel.shutdownOutput();
    }

    private void discard(Conn c) throws IOException {
        for (int i = 0; i < 4; i++) {
            readBuffer.clear();
            int n = c.channel.read(readBuffer);
            if (n < 0) close(c);
            if (n < READ) return;
        }
    }

    private void close(Conn c) {
        if (c.closed) return;
        c.closed = true;
        stopWaiting(c);
        dropInput(c);
        c.dropBody();
        memory.unreserve(c);
        for (Memory.Segment s : c.out) memory.release(c, s);
        c.out.clear();
        Conn last = connections.remove(connections.size() - 1);
        if (last != c) {
            connections.set(c.index, last);
            last.index = c.index;
        }
        try {
            c.channel.close();
        } catch (IOException e) {
            // The descriptor is released either way.
        }
    }

    /** Ends a request the server gives up on. Says so if no response is under way. */
    private void abandon(Conn c, int status) {
        try {
            if (c.outBytes > 0 || c.closing) {
                close(c);
                return;
            }
            stopWaiting(c);
            dropInput(c);
            c.refuse(status);
            advance(c);
            interest(c);
        } catch (IOException | RuntimeException e) {
            close(c);
        }
    }

    // ---- Memory

    /**
     * Sets aside all the BIG memory that the upload can still need, so that an admitted upload never
     * waits again. Otherwise uploads that each hold a part could all wait for one another.
     */
    private boolean admit(Conn c, boolean mayEvict) {
        int need = c.bodyStillToCome();
        while (memory.used[Memory.BIG] + need > Memory.BIG_LIMIT) {
            if (!mayEvict || !evictSlow(c)) return false;
        }
        memory.reserve(c, need);
        c.bigSince = now;
        c.bigBytes = 0;
        c.windowStart = now;
        c.windowBytes = 0;
        c.slow = false;
        return true;
    }

    /**
     * Admits waiting uploads while there is room, the oldest and the newest in turn. The newest get
     * a share so that a crowd of stalled uploads does not make everyone after it wait for its end.
     */
    private void resumePaused(boolean mayEvict) {
        while (!paused.isEmpty()) {
            Conn c = newestNext ? paused.last() : paused.first();
            if (!admit(c, mayEvict)) return;
            newestNext = !newestNext;
            paused.remove(c);
            c.bodyStarted += now - c.pausedAt; // waiting for the server does not count against the client
            c.lastProgress = now;
            c.pausedAt = 0;
            interest(c);
        }
    }

    private void stopWaiting(Conn c) {
        if (c.pausedAt != 0) {
            c.pausedAt = 0;
            paused.remove(c);
        }
    }

    /** Frees BIG memory held by a client that does not keep up. False when there is none. */
    private boolean evictSlow(Conn asking) {
        Conn victim = null;
        for (Conn c : connections) {
            if (c.slow && c != asking && c.bigHeld() > (victim == null ? 0 : victim.bigHeld())) victim = c;
        }
        if (victim == null) return false;
        abandon(victim, 503);
        if (!victim.closed && victim.bigHeld() > 0) close(victim);
        return true;
    }

    /** Ends the oldest of the requests that hold SMALL memory. */
    private boolean evictSmall() {
        Conn victim = null;
        long oldest = Long.MAX_VALUE;
        for (Conn c : connections) {
            if (c.held[Memory.SMALL] == 0) continue;
            long since = c.outStarted != 0 ? c.outStarted : c.started;
            if (since < oldest) {
                oldest = since;
                victim = c;
            }
        }
        if (victim == null) return false;
        abandon(victim, 503);
        if (!victim.closed && victim.held[Memory.SMALL] > 0) close(victim);
        return true;
    }

    // ---- Time

    private void sweep() {
        if (limit < MAX_CONNECTIONS) limit++; // the shortage may be over
        if (acceptAgain != 0 && now >= acceptAgain) {
            acceptAgain = 0;
            acceptKey.interestOps(SelectionKey.OP_ACCEPT);
        }
        for (int i = connections.size() - 1; i >= 0; i--) {
            // Closing moves the last connection into this place, and that one was already checked.
            Conn c = connections.get(i);
            try {
                check(c);
            } catch (Throwable t) {
                report(t);
                close(c);
            }
        }
        resumePaused(true);
    }

    private void check(Conn c) {
        if (c.lingering) {
            if (now >= c.lingerUntil) close(c);
            return;
        }
        if (c.pausedAt != 0) {
            if (now - c.pausedAt > PAUSE_TIME) abandon(c, 503);
            return;
        }
        if (c.bigHeld() > 0 && now - c.lastProgress >= WINDOW) c.slow = true;
        if (c.bigHeld() > 0 && now - c.windowStart >= WINDOW) {
            long age = now - c.bigSince;
            c.slow = c.windowBytes < WINDOW_BYTES || age > BUSY_AGE && c.bigBytes / age < BUSY_RATE;
            c.windowStart = now;
            c.windowBytes = 0;
        }
        long quiet = now - c.lastProgress;
        if (c.outBytes > 0) {
            if (quiet > STALL_TIME || now - c.outStarted > TRANSFER_TIME + c.outSent / MIN_RATE) close(c);
        } else if (c.started == 0) {
            if (quiet > IDLE_TIME) close(c);
        } else if (c.inBody() && c.bodyStarted != 0) {
            if (quiet > STALL_TIME || now - c.bodyStarted > TRANSFER_TIME + c.bodyLength / MIN_RATE) abandon(c, 408);
        } else if (now - c.started > HEADER_TIME) {
            abandon(c, 408);
        }
    }
}
