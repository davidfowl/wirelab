/**
 * Counts the bytes that connections hold between events. One thread uses it, so there is no locking.
 *
 * <p>SMALL holds partial headers, the first segment of each body and short responses. Its limit is
 * soft: the server evicts the oldest requests after an event that went over it. BIG holds the rest
 * of the bodies. An upload reserves all it can still need before it reads into BIG memory.
 */
final class Memory {
    static final int SMALL = 0;
    static final int BIG = 1;
    static final long SMALL_LIMIT = 40L << 20;
    static final long BIG_LIMIT = 104L << 20;

    final long[] used = new long[2];

    /** A buffer in a list: bytes from off to end are filled and not yet consumed. */
    static final class Segment {
        final byte[] bytes;
        final int pool;
        int off;
        int end;

        private Segment(int size, int pool) {
            this.bytes = new byte[size];
            this.pool = pool;
        }

        int room() {
            return bytes.length - end;
        }
    }

    void reserve(Conn c, int bytes) {
        used[BIG] += bytes;
        c.reserved += bytes;
    }

    void unreserve(Conn c) {
        used[BIG] -= c.reserved;
        c.reserved = 0;
    }

    Segment allocate(Conn c, int size, int pool) {
        Segment s = new Segment(size, pool);
        if (pool == BIG) {
            int taken = Math.min(size, c.reserved);
            c.reserved -= taken;
            used[BIG] -= taken; // charged again below, now as held
        }
        charge(c, pool, size);
        return s;
    }

    void release(Conn c, Segment s) {
        charge(c, s.pool, -s.bytes.length);
    }

    void charge(Conn c, int pool, int bytes) {
        used[pool] += bytes;
        c.held[pool] += bytes;
    }
}
