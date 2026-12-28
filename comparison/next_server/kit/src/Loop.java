import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.SelectionKey;
import java.nio.channels.Selector;
import java.nio.channels.SocketChannel;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Queue;
import java.util.concurrent.ConcurrentLinkedQueue;

/** One thread, its selector and its share of the connections and of the memory. */
final class Loop implements Runnable {
    static final byte[] NONE = {};
    static final byte[] CONTINUE = ascii("HTTP/1.1 100 Continue\r\n\r\n");
    static final Reply HELLO = new Reply("200 OK", "text/plain", "Hello World!");
    static final Reply NOT_FOUND = new Reply("404 Not Found", "text/plain", "Not found");
    private static final byte[] CLOSE = ascii("Connection: close\r\n");
    private static final byte[] NOTE = ascii("X-Observed-Note: yes\r\n");
    private static final byte[] CRLF = ascii("\r\n");
    private static final byte[] ECHO = ascii(
            "HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: ");
    private static final DateTimeFormatter DATE =
            DateTimeFormatter.ofPattern("EEE, dd MMM yyyy HH:mm:ss 'GMT'", Locale.US).withZone(ZoneOffset.UTC);

    /** A reply whose content never changes, split where the date goes. */
    static final class Reply {
        final byte[] start, content;

        Reply(String status, String type, String text) {
            start = ascii("HTTP/1.1 " + status + "\r\nContent-Type: " + type
                    + "\r\nContent-Length: " + text.length() + "\r\n");
            content = ascii(text);
        }
    }

    private final Selector selector = Selector.open();
    private final Queue<SocketChannel> arrivals = new ConcurrentLinkedQueue<>();
    private volatile boolean crowded;               // the process ran out of descriptors

    private final ArrayList<Connection> all = new ArrayList<>();
    private final int capacity;
    private final ArrayDeque<Connection> waiters = new ArrayDeque<>();
    final LinkedHashSet<Connection> holders = new LinkedHashSet<>();   // connections with big memory
    final ArrayDeque<byte[]> free = new ArrayDeque<>();                // slabs to use again
    final long smallLimit;
    private final long bigLimit;
    long small, big;

    long now = clock();                             // milliseconds, read once per turn
    private long swept = now;
    private long second = -1;
    private byte[] date = NONE;

    // Used within one connection's turn only.
    final ByteBuffer in = ByteBuffer.allocate(Limits.READ);
    final byte[] out = new byte[Limits.OUT_BATCH + 4096];
    int outLength;
    final ByteBuffer[] vector = new ByteBuffer[16];

    Loop(int capacity, int loops) throws IOException {
        this.capacity = capacity;
        smallLimit = Limits.SMALL_MEMORY / loops;
        bigLimit = Limits.BIG_MEMORY / loops;
    }

    private static byte[] ascii(String s) {
        return s.getBytes(StandardCharsets.US_ASCII);
    }

    private static long clock() {
        return System.nanoTime() / 1_000_000;
    }

    // ── called by the accepting thread ──

    void add(SocketChannel channel) {
        arrivals.add(channel);
        selector.wakeup();
    }

    void makeRoom() {
        crowded = true;
        selector.wakeup();
    }

    // ── the loop ──

    @Override
    public void run() {
        while (true) {
            try {
                turn();
            } catch (Throwable e) {
                complain(e);
            }
        }
    }

    private void turn() throws IOException {
        selector.select(Limits.TICK);
        now = clock();
        for (SocketChannel c; (c = arrivals.poll()) != null; ) register(c);
        if (crowded) {
            crowded = false;
            retireOne();
        }
        var ready = selector.selectedKeys();
        for (SelectionKey key : ready) {
            Connection c = (Connection) key.attachment();
            guard(c, () -> {
                if (!key.isValid()) return;
                int ops = key.readyOps();
                if ((ops & SelectionKey.OP_WRITE) != 0) c.writable();
                else if ((ops & SelectionKey.OP_READ) != 0) c.readable();
            });
        }
        ready.clear();
        if (now - swept >= Limits.TICK) {
            swept = now;
            // Downwards, because closing one moves the last into its place.
            for (int i = all.size() - 1; i >= 0; i--) {
                if (i >= all.size()) continue;
                Connection c = all.get(i);
                if (c.expired(now)) guard(c, c::expire);
            }
        }
        if (!waiters.isEmpty()) grant();
    }

    private interface Step {
        void run() throws IOException;
    }

    /** A fault in one connection ends that connection and nothing else. */
    private void guard(Connection c, Step step) {
        try {
            step.run();
        } catch (IOException e) {
            c.close();
        } catch (Throwable e) {
            c.close();
            complain(e);
        }
        outLength = 0;
    }

    private static void complain(Throwable e) {
        try {
            System.err.println("internal error: " + e);
            StackTraceElement[] at = e.getStackTrace();
            for (int i = 0; i < Math.min(5, at.length); i++) System.err.println("  at " + at[i]);
        } catch (Throwable ignored) {
            // Out of memory while saying so. The loop goes on.
        }
    }

    private void register(SocketChannel channel) {
        if (all.size() >= capacity) retireOne();
        Connection c = null;
        try {
            channel.configureBlocking(false);
            c = new Connection(this, channel);
            c.key = channel.register(selector, SelectionKey.OP_READ, c);
            c.index = all.size();
            all.add(c);
        } catch (Throwable e) {
            try {
                channel.close();
            } catch (IOException ignored) {
                // It is gone either way.
            }
        }
    }

    void forget(Connection c) {
        int i = c.index;
        if (i >= all.size() || all.get(i) != c) return;
        Connection last = all.remove(all.size() - 1);
        if (last != c) {
            all.set(i, last);
            last.index = i;
        }
    }

    // ── giving things up ──

    /** Close one connection for a newcomer: a finished one, else the longest idle, else the oldest. */
    private void retireOne() {
        Connection victim = null;
        int best = 0;
        for (Connection c : all) {
            int rank = c.state == Connection.State.LINGER ? 0 : c.idle() && !c.blocked ? 1 : 2;
            if (victim == null || rank < best || rank == best && c.since < victim.since) {
                victim = c;
                best = rank;
            }
        }
        if (victim != null) victim.close();
    }

    /** End the longest running holders of small memory until an eighth is free. */
    void relieveSmall(Connection asking) {
        List<Connection> held = new ArrayList<>();
        for (Connection c : all) if (c.small > 0 && c != asking) held.add(c);
        held.sort(Comparator.comparingLong(c -> c.since));
        for (Connection c : held) {
            if (small <= smallLimit - smallLimit / 8) break;
            shed(c);
        }
    }

    private void shed(Connection c) {
        try {
            c.shed();
        } catch (IOException e) {
            c.close();
        }
    }

    /** True when c has its memory now. Otherwise it is in the queue and grant() will resume it. */
    boolean reserve(Connection c) {
        if (waiters.isEmpty() && big + c.need() <= bigLimit) {
            give(c);
            return true;
        }
        waiters.add(c);
        return false;
    }

    private void give(Connection c) {
        c.granted();
        big += c.big;
        holders.add(c);
    }

    byte[] slab() {
        byte[] s = free.poll();
        return s != null ? s : new byte[Limits.SLAB];
    }

    /** Serve uploads that wait for memory, in order, ending slow holders to make room. */
    private void grant() {
        while (!waiters.isEmpty()) {
            Connection c = waiters.peek();
            if (!c.waiting) {                       // it ended while it waited
                waiters.poll();
            } else if (big + c.need() <= bigLimit) {
                waiters.poll();
                give(c);
                guard(c, c::resume);
            } else if (!endSlowest()) {
                return;
            }
        }
    }

    private boolean endSlowest() {
        Connection victim = null;
        double least = 0;
        int hurry = waiters.size() > Limits.PRESSURE_QUEUE ? 4 : 1;
        for (Connection c : holders) {
            long age = now - c.since;
            if (age < Limits.PRESSURE_GRACE / hurry) continue;
            double rate = (double) c.moved / age;
            if (rate >= Limits.PRESSURE_RATE && now - c.lastMove < Limits.PRESSURE_STALL / hurry) continue;
            if (victim == null || rate < least) {
                victim = c;
                least = rate;
            }
        }
        if (victim == null) return false;
        shed(victim);
        return true;
    }

    // ── writing replies ──

    void put(byte[] b) {
        System.arraycopy(b, 0, out, outLength, b.length);
        outLength += b.length;
    }

    private void putDate() {
        long s = System.currentTimeMillis() / 1000;
        if (s != second) {
            second = s;
            date = ascii("Date: " + DATE.format(Instant.ofEpochSecond(s)) + "\r\n");
        }
        put(date);
    }

    private void endHead(boolean close) {
        putDate();
        if (close) put(CLOSE);
        put(CRLF);
    }

    void reply(Reply r, boolean close, boolean head) {
        put(r.start);
        endHead(close);
        if (!head) put(r.content);
    }

    void echoHead(int length, boolean note, boolean close) {
        put(ECHO);
        put(ascii(length + "\r\n"));
        if (note) put(NOTE);
        endHead(close);
    }

    void refusal(int status) {
        put(refusalStart(status));
        endHead(true);
    }

    /** The same refusal as one array, for a connection whose turn it is not. */
    byte[] bareRefusal(int status) {
        return ascii(new String(refusalStart(status), StandardCharsets.US_ASCII) + "Connection: close\r\n\r\n");
    }

    private static byte[] refusalStart(int status) {
        String reason = switch (status) {
            case 400 -> "Bad Request";
            case 408 -> "Request Timeout";
            case 413 -> "Content Too Large";
            case 414 -> "URI Too Long";
            case 417 -> "Expectation Failed";
            case 421 -> "Misdirected Request";
            case 431 -> "Request Header Fields Too Large";
            case 501 -> "Not Implemented";
            case 503 -> "Service Unavailable";
            case 505 -> "HTTP Version Not Supported";
            default -> throw new IllegalArgumentException("status " + status);
        };
        return ascii("HTTP/1.1 " + status + " " + reason + "\r\nContent-Length: 0\r\n");
    }
}
