import java.nio.channels.SelectionKey;
import java.nio.channels.SocketChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.List;

/**
 * One connection: the request parser, the application and the queue of response bytes. It does no
 * I/O. The server hands it bytes with {@link #step} and sends what is in {@link #out}.
 */
final class Conn {
    static final int MAX_BODY = 1 << 20;
    static final int MAX_REQUEST_LINE = 16 << 10;
    static final int MAX_HEADERS = 32 << 10;
    static final int MAX_TRAILERS = 16 << 10;
    /** Chunk extensions and needless chunk-size digits in one request. */
    static final int MAX_CHUNK_EXTRA = 64 << 10;
    static final int MAX_EMPTY_LINES = 16;
    static final int FIRST_SEGMENT = 16 << 10;
    static final int SEGMENT = 32 << 10;
    /** Stop parsing pipelined requests while this much waits to be sent. */
    static final int OUT_LIMIT = 16 << 10;

    enum State { REQUEST_LINE, HEADERS, FIXED, CHUNKED, TRAILERS }

    final SocketChannel channel;
    final Memory memory;
    SelectionKey key;
    int index; // position in the server's list
    final long[] held = new long[2];
    int reserved; // BIG memory set aside for the rest of this body

    // Bytes received and not yet parsed, between events. Null when there are none.
    byte[] in;
    int inOff;
    int inEnd;

    // The bytes being parsed now. The server sets these around step().
    byte[] buf;
    int off;
    int end;
    private int scanned; // of buf from off, already searched for a line end

    State state = State.REQUEST_LINE;
    boolean eof;
    /** The last response is queued. Nothing more is parsed. */
    boolean closing;
    boolean lingering;
    boolean closed;

    // Request
    private int emptyLines;
    private String method;
    private String path;
    private boolean http10;
    private int sectionBytes;
    private String host;
    private String contentLength;
    private String transferEncoding;
    private String expect;
    private boolean optionClose;
    private boolean optionKeepAlive;
    private boolean echo;
    private boolean noteIsEnd;
    long remaining; // of a fixed-length body, or of the current chunk
    int bodyLength; // decoded so far
    private int chunkState;
    private int sizeDigits;
    private int chunkExtra;
    ArrayDeque<Memory.Segment> body = new ArrayDeque<>(2);

    // Response
    final ArrayDeque<Memory.Segment> out = new ArrayDeque<>(2);
    long outBytes;

    // Times in milliseconds, kept by the server
    long started; // when the first byte of this request came; 0 between requests
    long bodyStarted;
    long lastProgress;
    long outStarted; // 0 when nothing waits to be sent
    long outSent;
    long lingerUntil;
    long pausedAt; // 0 unless reading waits for memory
    long bigSince; // when the upload was admitted to BIG memory
    long bigBytes;
    long windowStart;
    long windowBytes;
    boolean slow;
    final long serial;

    Conn(SocketChannel channel, Memory memory, long serial, long now) {
        this.channel = channel;
        this.memory = memory;
        this.serial = serial;
        this.lastProgress = now;
    }

    boolean inBody() {
        return state.compareTo(State.FIXED) >= 0;
    }

    boolean storesBody() {
        return echo;
    }

    /** Whether a later read can add content to the stored body. */
    boolean needsRoom() {
        return echo && bodyLength < MAX_BODY && (state == State.FIXED || state == State.CHUNKED);
    }

    /** Parses as much as it can of one element. False when it needs more bytes. */
    boolean step() throws HttpError {
        return switch (state) {
            case REQUEST_LINE -> requestLine();
            case HEADERS -> headerLine();
            case FIXED -> fixed();
            case CHUNKED -> chunked();
            case TRAILERS -> trailerLine();
        };
    }

    // ---- Lines

    /**
     * The length of the line at off without its CRLF, or -1 if it has not all arrived. Only CRLF
     * ends a line. A lone CR or LF and other controls are refused as soon as they are seen.
     */
    private int line(int limit, HttpError tooLong) throws HttpError {
        for (int i = off + scanned; i < end; i++) {
            int b = buf[i];
            if (b < ' ' && b >= 0 || b == 127) {
                if (b == '\r') {
                    if (i + 1 == end) {
                        scanned = i - off;
                        return -1;
                    }
                    if (buf[i + 1] == '\n') {
                        if (i - off > limit) throw tooLong;
                        scanned = 0;
                        return i - off;
                    }
                }
                if (b != '\t' || state == State.REQUEST_LINE) throw HttpError.BAD_REQUEST;
            }
        }
        scanned = end - off;
        if (scanned > limit) throw tooLong;
        return -1;
    }

    private String text(int from, int to) {
        return new String(buf, from, to - from, StandardCharsets.ISO_8859_1);
    }

    private boolean requestLine() throws HttpError {
        int length;
        try {
            length = line(MAX_REQUEST_LINE, HttpError.URI_TOO_LONG);
        } catch (HttpError e) {
            if (e != HttpError.URI_TOO_LONG) throw e;
            int i = off;
            while (i < end && Syntax.isTchar(buf[i] & 255)) i++;
            if (i - off > MAX_REQUEST_LINE) throw HttpError.NOT_IMPLEMENTED; // a very long method
            if (i == off || buf[i] != ' ') throw HttpError.BAD_REQUEST;
            throw e;
        }
        if (length < 0) return false;
        if (length == 0) {
            if (++emptyLines > MAX_EMPTY_LINES) throw HttpError.BAD_REQUEST;
            off += 2;
            return true;
        }
        String line = text(off, off + length);
        off += length + 2;
        int first = line.indexOf(' ');
        int second = line.indexOf(' ', first + 1);
        if (first < 1 || second <= first + 1 || line.indexOf(' ', second + 1) >= 0) throw HttpError.BAD_REQUEST;
        method = line.substring(0, first);
        String target = line.substring(first + 1, second);
        String version = line.substring(second + 1);
        if (!Syntax.isToken(method)) throw HttpError.BAD_REQUEST;
        if (version.length() != 8 || !version.startsWith("HTTP/") || version.charAt(6) != '.'
            || !digit(version.charAt(5)) || !digit(version.charAt(7))) throw HttpError.BAD_REQUEST;
        if (version.charAt(5) != '1') throw HttpError.VERSION;
        http10 = version.charAt(7) == '0';
        path = Syntax.targetPath(method, target);
        if (path == null) throw HttpError.BAD_REQUEST;
        sectionBytes = 0;
        state = State.HEADERS;
        return true;
    }

    private static boolean digit(char c) {
        return c >= '0' && c <= '9';
    }

    // ---- Header section

    private boolean headerLine() throws HttpError {
        int length = line(Math.max(0, MAX_HEADERS - sectionBytes), HttpError.FIELDS_TOO_LARGE);
        if (length < 0) return false;
        if (length == 0) {
            off += 2;
            headersDone();
            return true;
        }
        int colon = fieldName(length);
        if (isOneOf(colon - off)) {
            String name = text(off, colon);
            String value = Syntax.trimOws(text(colon + 1, off + length));
            field(name, value);
        }
        off += length + 2;
        sectionBytes += length + 2;
        return true;
    }

    /** Checks that the line at off is token ":" and returns the index of the colon. */
    private int fieldName(int length) throws HttpError {
        int i = off;
        int stop = off + length;
        while (i < stop && Syntax.isTchar(buf[i] & 255)) i++;
        if (i == off || i == stop || buf[i] != ':') throw HttpError.BAD_REQUEST; // includes obs-fold and "Name :"
        return i;
    }

    /** Whether a name of this length can be one the server acts on. Saves copying the others. */
    private static boolean isOneOf(int length) {
        return length == 4 || length == 6 || length == 10 || length == 14 || length == 17;
    }

    private void field(String name, String value) throws HttpError {
        if (name.equalsIgnoreCase("Host")) {
            if (host != null) throw HttpError.BAD_REQUEST;
            if (!value.isEmpty() && !Syntax.isAuthority(value, false)) throw HttpError.BAD_REQUEST;
            host = value;
        } else if (name.equalsIgnoreCase("Content-Length")) {
            contentLength = contentLength == null ? value : contentLength + "," + value;
        } else if (name.equalsIgnoreCase("Transfer-Encoding")) {
            transferEncoding = transferEncoding == null ? value : transferEncoding + "," + value;
        } else if (name.equalsIgnoreCase("Expect")) {
            expect = expect == null ? value : expect + "," + value;
        } else if (name.equalsIgnoreCase("Connection")) {
            for (String option : Syntax.list(value)) {
                if (option.equalsIgnoreCase("close")) optionClose = true;
                else if (option.equalsIgnoreCase("keep-alive")) optionKeepAlive = true;
            }
        }
    }

    private void headersDone() throws HttpError {
        if (host == null && !http10) throw HttpError.BAD_REQUEST;
        echo = method.equals("POST") && path.equals("/echo");
        boolean hasBody = false;
        State next = null;
        if (transferEncoding != null) {
            // Both fields, or chunked from HTTP/1.0, are signs of smuggling.
            if (contentLength != null || http10) throw HttpError.BAD_REQUEST;
            checkTransferEncoding(transferEncoding);
            next = State.CHUNKED;
            chunkState = SIZE_START;
            hasBody = true;
        } else if (contentLength != null) {
            remaining = parseContentLength(contentLength);
            if (remaining > MAX_BODY) throw HttpError.TOO_LARGE;
            next = State.FIXED;
            hasBody = remaining > 0;
        }
        if (method.equals("CONNECT")) optionClose = true; // what follows may be meant for a tunnel
        if (expect != null && !http10) {
            for (String e : Syntax.list(expect)) {
                if (!e.equalsIgnoreCase("100-continue")) throw HttpError.EXPECTATION;
            }
            if (hasBody && off == end && !Syntax.list(expect).isEmpty()) {
                if (echo) {
                    append("HTTP/1.1 100 Continue\r\n\r\n");
                } else {
                    // The answer does not depend on the content. The client may send it or not, so close.
                    optionClose = true;
                    hasBody = false;
                }
            }
        }
        if (hasBody) state = next;
        else respond();
    }

    private static void checkTransferEncoding(String value) throws HttpError {
        List<String> codings = Syntax.list(value);
        int chunked = 0;
        for (String coding : codings) {
            int semicolon = coding.indexOf(';');
            String name = Syntax.trimOws(semicolon < 0 ? coding : coding.substring(0, semicolon));
            if (!Syntax.isToken(name)) throw HttpError.BAD_REQUEST;
            if (name.equalsIgnoreCase("chunked")) {
                chunked++;
                if (semicolon >= 0) throw HttpError.BAD_REQUEST; // chunked has no parameters
            }
        }
        if (chunked != 1 || !codings.get(codings.size() - 1).equalsIgnoreCase("chunked")) throw HttpError.BAD_REQUEST;
        if (codings.size() > 1) throw HttpError.NOT_IMPLEMENTED;
    }

    /** One decimal number, or the same number repeated in a list. */
    private static long parseContentLength(String value) throws HttpError {
        long result = -1;
        for (String part : value.split(",", -1)) {
            String p = Syntax.trimOws(part);
            if (p.isEmpty()) throw HttpError.BAD_REQUEST;
            long n = 0;
            for (int i = 0; i < p.length(); i++) {
                if (!digit(p.charAt(i))) throw HttpError.BAD_REQUEST;
                n = Math.min(n * 10 + (p.charAt(i) - '0'), Long.MAX_VALUE / 20); // saturates, far over the limit
            }
            if (result >= 0 && n != result) throw HttpError.BAD_REQUEST;
            result = n;
        }
        return result;
    }

    // ---- Content

    private boolean fixed() {
        int n = (int) Math.min(remaining, end - off);
        store(n);
        remaining -= n;
        if (remaining > 0) return false;
        respond();
        return true;
    }

    /** Takes n decoded bytes at off. */
    private void store(int n) {
        if (echo) {
            int left = n;
            int from = off;
            while (left > 0) {
                Memory.Segment s = body.peekLast();
                if (s == null || s.room() == 0) s = addSegment();
                int k = Math.min(left, s.room());
                System.arraycopy(buf, from, s.bytes, s.end, k);
                s.end += k;
                from += k;
                left -= k;
            }
        }
        off += n;
        bodyLength += n;
    }

    /** The size of the segment that the stored body needs next. */
    int nextSegmentSize() {
        return Math.min(bodyStillToCome(), body.isEmpty() ? FIRST_SEGMENT : SEGMENT);
    }

    int bodyStillToCome() {
        return state == State.FIXED ? (int) remaining : MAX_BODY - bodyLength;
    }

    long bigHeld() {
        return held[Memory.BIG] + reserved;
    }

    int nextSegmentPool() {
        return body.isEmpty() ? Memory.SMALL : Memory.BIG;
    }

    Memory.Segment addSegment() {
        Memory.Segment s = memory.allocate(this, nextSegmentSize(), nextSegmentPool());
        body.add(s);
        return s;
    }

    /** The server read n bytes straight into the last body segment. */
    void storedDirectly(int n) {
        body.peekLast().end += n;
        bodyLength += n;
        remaining -= n;
    }

    // chunk = 1*HEXDIG *( BWS ";" BWS name [ BWS "=" BWS value ] ) CRLF data CRLF
    private static final int SIZE_START = 0;
    private static final int SIZE = 1;
    private static final int BEFORE_SEMICOLON = 2; // whitespace seen, only ";" may follow
    private static final int NAME_START = 3;
    private static final int NAME = 4;
    private static final int AFTER_NAME = 5; // whitespace seen, ";" or "=" may follow
    private static final int VALUE_START = 6;
    private static final int VALUE = 7;
    private static final int QUOTED = 8;
    private static final int ESCAPED = 9;
    private static final int AFTER_QUOTED = 10;
    private static final int SIZE_LF = 11;
    private static final int DATA = 12;
    private static final int DATA_CR = 13;
    private static final int DATA_LF = 14;

    private boolean chunked() throws HttpError {
        while (off < end) {
            if (chunkState == DATA) {
                int n = (int) Math.min(remaining, end - off);
                store(n);
                remaining -= n;
                if (remaining == 0) chunkState = DATA_CR;
                continue;
            }
            int c = buf[off++] & 255;
            if (chunkState >= BEFORE_SEMICOLON && chunkState <= AFTER_QUOTED && ++chunkExtra > MAX_CHUNK_EXTRA) {
                throw HttpError.BAD_REQUEST;
            }
            switch (chunkState) {
                case SIZE_START, SIZE -> {
                    int digit = Syntax.hex(c);
                    if (digit >= 0) {
                        if (chunkState == SIZE_START) {
                            remaining = 0;
                            sizeDigits = 0;
                            chunkState = SIZE;
                        }
                        if (++sizeDigits > 16 && ++chunkExtra > MAX_CHUNK_EXTRA) throw HttpError.BAD_REQUEST;
                        remaining = remaining * 16 + digit;
                        // Checked at each digit, so it cannot overflow.
                        if (bodyLength + remaining > MAX_BODY) throw HttpError.TOO_LARGE;
                    } else if (chunkState == SIZE_START) {
                        throw HttpError.BAD_REQUEST;
                    } else {
                        afterElement(c, BEFORE_SEMICOLON);
                    }
                }
                case BEFORE_SEMICOLON -> {
                    if (c == ';') chunkState = NAME_START;
                    else if (!blank(c)) throw HttpError.BAD_REQUEST;
                }
                case NAME_START -> {
                    if (Syntax.isTchar(c)) chunkState = NAME;
                    else if (!blank(c)) throw HttpError.BAD_REQUEST;
                }
                case NAME -> {
                    if (c == '=') chunkState = VALUE_START;
                    else if (!Syntax.isTchar(c)) afterElement(c, AFTER_NAME);
                }
                case AFTER_NAME -> {
                    if (c == '=') chunkState = VALUE_START;
                    else if (c == ';') chunkState = NAME_START;
                    else if (!blank(c)) throw HttpError.BAD_REQUEST;
                }
                case VALUE_START -> {
                    if (c == '"') chunkState = QUOTED;
                    else if (Syntax.isTchar(c)) chunkState = VALUE;
                    else if (!blank(c)) throw HttpError.BAD_REQUEST;
                }
                case VALUE -> {
                    if (!Syntax.isTchar(c)) afterElement(c, BEFORE_SEMICOLON);
                }
                case QUOTED -> {
                    if (c == '"') chunkState = AFTER_QUOTED;
                    else if (c == '\\') chunkState = ESCAPED;
                    else if (control(c)) throw HttpError.BAD_REQUEST;
                }
                case ESCAPED -> {
                    if (control(c)) throw HttpError.BAD_REQUEST;
                    chunkState = QUOTED;
                }
                case AFTER_QUOTED -> afterElement(c, BEFORE_SEMICOLON);
                case SIZE_LF -> {
                    if (c != '\n') throw HttpError.BAD_REQUEST;
                    if (remaining == 0) {
                        sectionBytes = 0;
                        state = State.TRAILERS;
                        return true;
                    }
                    chunkState = DATA;
                }
                case DATA_CR -> {
                    if (c != '\r') throw HttpError.BAD_REQUEST;
                    chunkState = DATA_LF;
                }
                case DATA_LF -> {
                    if (c != '\n') throw HttpError.BAD_REQUEST;
                    chunkState = SIZE_START;
                }
                default -> throw new IllegalStateException();
            }
        }
        return false;
    }

    /** After a size, name or value: CR ends the line, ";" starts an extension, blanks may come first. */
    private void afterElement(int c, int afterBlank) throws HttpError {
        if (c == '\r') chunkState = SIZE_LF;
        else if (c == ';') chunkState = NAME_START;
        else if (blank(c)) chunkState = afterBlank;
        else throw HttpError.BAD_REQUEST;
    }

    private static boolean blank(int c) {
        return c == ' ' || c == '\t';
    }

    private static boolean control(int c) {
        return c < ' ' && c != '\t' || c == 127;
    }

    private boolean trailerLine() throws HttpError {
        int length = line(Math.max(0, MAX_TRAILERS - sectionBytes), HttpError.FIELDS_TOO_LARGE);
        if (length < 0) return false;
        if (length == 0) {
            off += 2;
            respond();
            return true;
        }
        int colon = fieldName(length);
        if (colon - off == 6 && text(off, colon).equalsIgnoreCase("X-Note")
            && Syntax.trimOws(text(colon + 1, off + length)).equals("end")) noteIsEnd = true;
        off += length + 2;
        sectionBytes += length + 2;
        return true;
    }

    // ---- The application and its responses

    private void respond() {
        boolean close = optionClose || http10 && !optionKeepAlive;
        boolean head = method.equals("HEAD");
        if (path.equals("/") && (head || method.equals("GET"))) {
            head(200, "text/plain", 12, close, "");
            if (!head) append("Hello World!");
        } else if (echo) {
            head(200, "application/octet-stream", bodyLength, close, noteIsEnd ? "X-Observed-Note: yes\r\n" : "");
            for (Memory.Segment s : body) {
                outBytes += s.end - s.off;
                out.add(s);
            }
            body.clear();
        } else if (path.equals(Syntax.SECURE)) {
            head(421, null, 0, close, "");
        } else {
            head(404, "text/plain", 9, close, "");
            if (!head) append("Not found");
        }
        if (close) closing = true;
        nextRequest();
    }

    private void nextRequest() {
        memory.unreserve(this);
        state = State.REQUEST_LINE;
        emptyLines = 0;
        method = path = host = contentLength = transferEncoding = expect = null;
        optionClose = optionKeepAlive = echo = noteIsEnd = false;
        remaining = 0;
        bodyLength = 0;
        chunkExtra = 0;
        scanned = 0;
        started = 0;
        bodyStarted = 0;
    }

    /** Refuses the request: an empty response, after those already queued, and then a close. */
    void refuse(int status) {
        dropBody();
        nextRequest();
        head(status, null, 0, true, "");
        closing = true;
    }

    void dropBody() {
        for (Memory.Segment s : body) memory.release(this, s);
        body.clear();
    }

    private void head(int status, String type, int length, boolean close, String extra) {
        append("HTTP/1.1 " + status + " " + reason(status)
            + "\r\nDate: " + HttpDate.now()
            + (type == null ? "" : "\r\nContent-Type: " + type)
            + "\r\nContent-Length: " + length
            + (close ? "\r\nConnection: close" : http10 ? "\r\nConnection: keep-alive" : "")
            + "\r\n" + extra + "\r\n");
    }

    private static String reason(int status) {
        return switch (status) {
            case 200 -> "OK";
            case 400 -> "Bad Request";
            case 404 -> "Not Found";
            case 408 -> "Request Timeout";
            case 413 -> "Content Too Large";
            case 414 -> "URI Too Long";
            case 417 -> "Expectation Failed";
            case 421 -> "Misdirected Request";
            case 431 -> "Request Header Fields Too Large";
            case 501 -> "Not Implemented";
            case 503 -> "Service Unavailable";
            case 505 -> "HTTP Version Not Supported";
            default -> "";
        };
    }

    private void append(String ascii) {
        byte[] b = ascii.getBytes(StandardCharsets.ISO_8859_1);
        Memory.Segment s = out.peekLast();
        if (s == null || s.pool != Memory.SMALL || s.room() < b.length) {
            s = memory.allocate(this, s == null ? 512 : 4096, Memory.SMALL);
            out.add(s);
        }
        System.arraycopy(b, 0, s.bytes, s.end, b.length);
        s.end += b.length;
        outBytes += b.length;
    }
}
