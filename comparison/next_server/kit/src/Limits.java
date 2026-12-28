/** Every number the server chooses for itself. Sizes in bytes, times in milliseconds. */
final class Limits {
    static final int BODY = 1 << 20;            // decoded content of one request
    static final int LINE = 8192;               // one line without its CRLF
    static final int SECTION = 65536;           // a whole head, or a whole trailer section
    static final int FIELDS = 100;              // field lines in one section
    static final int CHUNK_DIGITS = 16;         // hex digits in a chunk size before they count as padding
    static final int CHUNK_EXTENSIONS = 16384;  // extension and padding bytes in one request

    static final int CONNECTIONS = 8192;        // held at once, all loops together
    static final int READ = 16384;              // read from one connection in one turn
    static final int RECEIVE_BUFFER = 131072;   // asked of the kernel for each connection
    static final int SLAB = 16384;              // unit of body storage
    static final int OUT_BATCH = 16384;         // pipelined replies gathered before a write

    // Memory for all loops together. "Small" is unfinished lines, unprocessed input, unsent
    // heads and the first slab of a body. "Big" is every further slab, reserved in advance.
    static final long SMALL_MEMORY = 48L << 20;
    static final long BIG_MEMORY = 112L << 20;

    static final long IDLE = 75_000;            // between requests, and before the first
    static final long HEAD = 15_000;            // first byte to last byte of a head
    static final long TRANSFER = 20_000;        // a body or a blocked reply ...
    static final long RATE = 16;                // ... plus 1 ms for each 16 bytes that moved
    static final long LINGER = 5_000;           // discarding input after the last reply
    static final long MEMORY_WAIT = 15_000;     // an upload waiting for big memory

    // While an upload waits for memory, a holder this slow or this stalled is ended.
    static final long PRESSURE_GRACE = 1_000;
    static final long PRESSURE_RATE = 128;      // bytes per millisecond, from the start
    static final long PRESSURE_STALL = 1_500;   // no byte moved for this long

    static final int PRESSURE_QUEUE = 16;       // with more waiting in a loop, a quarter of both times

    static final long TICK = 250;               // how often deadlines are looked at

    private Limits() {}
}
