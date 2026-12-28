/** Pure decisions about bytes. Nothing here keeps state. Every range is [from, to). */
final class Syntax {
    private Syntax() {}

    private static final int TOKEN = 1, PCHAR = 2, REGNAME = 4, UNRESERVED_SUB_COLON = 8;
    private static final byte[] CLASS = new byte[256];

    static {
        for (int c = 0; c < 128; c++) {
            boolean alnum = c >= '0' && c <= '9' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z';
            boolean unreserved = alnum || "-._~".indexOf(c) >= 0;
            boolean sub = "!$&'()*+,;=".indexOf(c) >= 0;
            int k = 0;
            if (alnum || "!#$%&'*+-.^_`|~".indexOf(c) >= 0) k |= TOKEN;
            if (unreserved || sub || c == ':' || c == '@') k |= PCHAR;
            if (unreserved || sub) k |= REGNAME;
            if (unreserved || sub || c == ':') k |= UNRESERVED_SUB_COLON;
            CLASS[c] = (byte) k;
        }
    }

    private static boolean is(byte c, int k) {
        return (CLASS[c & 0xff] & k) != 0;
    }

    static boolean digit(byte c) {
        return c >= '0' && c <= '9';
    }

    static int hex(byte c) {
        if (c >= '0' && c <= '9') return c - '0';
        int l = c | 0x20;
        return l >= 'a' && l <= 'f' ? l - 'a' + 10 : -1;
    }

    static boolean blank(byte c) {
        return c == ' ' || c == '\t';
    }

    static boolean token(byte[] b, int from, int to) {
        if (from >= to) return false;
        for (int i = from; i < to; i++) if (!is(b[i], TOKEN)) return false;
        return true;
    }

    static boolean same(byte[] b, int from, int to, String s) {
        if (to - from != s.length()) return false;
        for (int i = 0; i < s.length(); i++) if (b[from + i] != s.charAt(i)) return false;
        return true;
    }

    /** ASCII case-insensitive; s is lower case. */
    static boolean sameName(byte[] b, int from, int to, String s) {
        if (to - from != s.length()) return false;
        for (int i = 0; i < s.length(); i++) {
            int c = b[from + i];
            if (c >= 'A' && c <= 'Z') c += 32;
            if (c != s.charAt(i)) return false;
        }
        return true;
    }

    static int find(byte[] b, int from, int to, char c) {
        for (int i = from; i < to; i++) if (b[i] == c) return i;
        return -1;
    }

    /** Is a comma-separated list member equal to s, ignoring case? s is lower case. */
    static boolean listHas(byte[] b, int from, int to, String s) {
        while (from <= to) {
            int comma = find(b, from, to, ',');
            int end = comma < 0 ? to : comma;
            int x = from, y = end;
            while (x < y && blank(b[x])) x++;
            while (y > x && blank(b[y - 1])) y--;
            if (sameName(b, x, y, s)) return true;
            from = end + 1;
        }
        return false;
    }

    /** Characters of class k, or percent triples. */
    private static boolean encoded(byte[] b, int from, int to, int k, String also) {
        for (int i = from; i < to; i++) {
            byte c = b[i];
            if (is(c, k) || c > 0 && also.indexOf(c) >= 0) continue;
            if (c != '%' || i + 2 >= to || hex(b[i + 1]) < 0 || hex(b[i + 2]) < 0) return false;
            i += 2;
        }
        return true;
    }

    /** End of the path in an origin-form (or the rest of an absolute-form), or -1 when malformed. */
    static int path(byte[] b, int from, int to) {
        int q = find(b, from, to, '?');
        int end = q < 0 ? to : q;
        if (end > from && b[from] != '/') return -1;
        if (!encoded(b, from, end, PCHAR, "/")) return -1;
        if (q >= 0 && !encoded(b, q + 1, to, PCHAR, "/?")) return -1;
        return end;
    }

    /** uri-host [ ":" port ] with a nonempty host; needPort asks for port digits too (CONNECT). */
    static boolean authority(byte[] b, int from, int to, boolean needPort) {
        int colon;
        if (from < to && b[from] == '[') {
            int close = find(b, from, to, ']');
            if (close < 0 || !literal(b, from + 1, close)) return false;
            colon = close + 1;
            if (colon < to && b[colon] != ':') return false;
        } else {
            colon = find(b, from, to, ':');
            if (colon < 0) colon = to;
            if (colon == from || !encoded(b, from, colon, REGNAME, "")) return false;
        }
        int port = 0;
        for (int i = colon + 1; i < to; i++) {
            if (!digit(b[i])) return false;
            port = port * 10 + b[i] - '0';
            if (port > 65535) return false;
        }
        return !needPort || colon + 1 < to;
    }

    private static boolean literal(byte[] b, int from, int to) {
        if (from < to && (b[from] | 0x20) == 'v') {
            int dot = find(b, from, to, '.');
            if (dot < from + 2 || dot + 1 >= to) return false;
            for (int i = from + 1; i < dot; i++) if (hex(b[i]) < 0) return false;
            for (int i = dot + 1; i < to; i++) if (!is(b[i], UNRESERVED_SUB_COLON)) return false;
            return true;
        }
        return ipv6(b, from, to);
    }

    private static boolean ipv6(byte[] b, int from, int to) {
        int groups = 0, i = from;
        boolean gap = false;
        if (to - from >= 2 && b[from] == ':' && b[from + 1] == ':') {
            gap = true;
            i += 2;
            if (i == to) return true;
        }
        while (true) {
            int start = i;
            while (i < to && hex(b[i]) >= 0) i++;
            if (i < to && b[i] == '.') {
                if (!ipv4(b, start, to)) return false;
                groups += 2;
                break;
            }
            if (i == start || i - start > 4) return false;
            groups++;
            if (i == to) break;
            if (b[i++] != ':' || i == to) return false;
            if (b[i] == ':') {
                if (gap) return false;
                gap = true;
                if (++i == to) break;
            }
        }
        return gap ? groups <= 7 : groups == 8;
    }

    private static boolean ipv4(byte[] b, int from, int to) {
        int i = from;
        for (int part = 0; part < 4; part++) {
            if (part > 0 && (i >= to || b[i++] != '.')) return false;
            int start = i, v = 0;
            while (i < to && digit(b[i]) && i - start < 3) v = v * 10 + b[i++] - '0';
            if (i == start || v > 255 || i - start > 1 && b[start] == '0') return false;
        }
        return i == to;
    }

    static final int BAD = -1, UNSUPPORTED = -2;

    /**
     * One Transfer-Encoding value: 0 for exactly "chunked", UNSUPPORTED for a well-formed list
     * whose last member is its only "chunked", BAD for everything else.
     */
    static int codings(byte[] b, int from, int to) {
        if (sameName(b, from, to, "chunked")) return 0;
        int i = from;
        boolean chunked = false;
        while (true) {
            if (chunked) return BAD;                       // something follows chunked
            while (i < to && blank(b[i])) i++;
            int start = i;
            while (i < to && is(b[i], TOKEN)) i++;
            if (i == start) return BAD;                    // an empty member included
            chunked = sameName(b, start, i, "chunked");
            int name = i;
            i = parameters(b, i, to, true);
            if (i < 0) return BAD;
            if (chunked && find(b, name, i, ';') >= 0) return BAD;   // chunked takes no parameter
            if (i == to) return chunked ? UNSUPPORTED : BAD;
            if (b[i++] != ',') return BAD;
        }
    }

    /** *( BWS ";" BWS token [ BWS "=" BWS ( token / quoted-string ) ] ), then OWS. Returns the end or -1. */
    private static int parameters(byte[] b, int i, int to, boolean needValue) {
        while (true) {
            while (i < to && blank(b[i])) i++;
            if (i == to || b[i] != ';') return i;
            i++;
            while (i < to && blank(b[i])) i++;
            int start = i;
            while (i < to && is(b[i], TOKEN)) i++;
            if (i == start) return -1;
            int name = i;
            while (i < to && blank(b[i])) i++;
            if (i == to || b[i] != '=') {
                if (needValue) return -1;
                i = name;
                continue;
            }
            i++;
            while (i < to && blank(b[i])) i++;
            if (i < to && b[i] == '"') {
                i++;
                while (true) {
                    if (i >= to) return -1;
                    byte c = b[i++];
                    if (c == '"') break;
                    if (c == '\\' && i++ >= to) return -1;
                }                                          // control bytes were refused with the line
            } else {
                start = i;
                while (i < to && is(b[i], TOKEN)) i++;
                if (i == start) return -1;
            }
        }
    }

    /** A chunk-ext that starts at from. White space is allowed only where a ";" or "=" follows it. */
    static boolean extensions(byte[] b, int from, int to) {
        if (from == to) return true;
        if (blank(b[to - 1])) return false;
        return parameters(b, from, to, false) == to;
    }

    /** 1*DIGIT as a number, Long.MAX_VALUE when it does not fit, BAD when malformed. */
    static long length(byte[] b, int from, int to) {
        if (from >= to) return BAD;
        long n = 0;
        for (int i = from; i < to; i++) {
            if (!digit(b[i])) return BAD;
            if (n > (Long.MAX_VALUE - 9) / 10) n = Long.MAX_VALUE;
            else n = n * 10 + b[i] - '0';
        }
        return n;
    }
}
