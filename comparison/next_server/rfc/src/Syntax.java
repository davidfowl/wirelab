import java.util.ArrayList;
import java.util.List;

/** Grammar checks from RFC 9110, RFC 9112 and the parts of RFC 3986 they use. No state. */
final class Syntax {
    private Syntax() {}

    private static final boolean[] TCHAR = set("!#$%&'*+-.^_`|~", true);
    /** unreserved / sub-delims: what a reg-name holds besides percent-encoding. */
    private static final boolean[] REG_NAME = set("-._~!$&'()*+,;=", true);
    private static final boolean[] PATH = set("-._~!$&'()*+,;=:@/", true);
    private static final boolean[] QUERY = set("-._~!$&'()*+,;=:@/?", true);

    private static boolean[] set(String extra, boolean alnum) {
        boolean[] t = new boolean[256];
        for (int c = 0; c < 128; c++) {
            t[c] = extra.indexOf(c) >= 0
                || alnum && (c >= '0' && c <= '9' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z');
        }
        return t;
    }

    static boolean isTchar(int c) {
        return c < 256 && TCHAR[c];
    }

    static boolean isToken(String s) {
        if (s.isEmpty()) return false;
        for (int i = 0; i < s.length(); i++) if (!isTchar(s.charAt(i))) return false;
        return true;
    }

    static int hex(int c) {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    }

    /** Every character is in the set or part of a percent-encoded octet. */
    private static boolean all(String s, int from, int to, boolean[] allowed) {
        for (int i = from; i < to; i++) {
            char c = s.charAt(i);
            if (c == '%') {
                if (i + 2 >= to || hex(s.charAt(i + 1)) < 0 || hex(s.charAt(i + 2)) < 0) return false;
                i += 2;
            } else if (c > 255 || !allowed[c]) {
                return false;
            }
        }
        return true;
    }

    /** Checks path and optional query from the given index. Returns the end of the path, or -1. */
    private static int pathEnd(String s, int from) {
        int q = s.indexOf('?', from);
        int end = q < 0 ? s.length() : q;
        if (!all(s, from, end, PATH)) return -1;
        return q >= 0 && !all(s, q + 1, s.length(), QUERY) ? -1 : end;
    }

    static final String ANY = "*";          // OPTIONS *
    static final String TUNNEL = "";        // CONNECT host:port
    static final String FOREIGN = "other:"; // absolute-form with a scheme that is not http or https
    static final String SECURE = "https:";  // an https URI on a connection that is not secured

    /** The path of the target resource, one of the constants above, or null when invalid. */
    static String targetPath(String method, String target) {
        if (method.equals("CONNECT")) return isAuthority(target, true) ? TUNNEL : null;
        if (target.startsWith("/")) {
            int end = pathEnd(target, 0);
            return end < 0 ? null : target.substring(0, end);
        }
        if (target.equals("*")) return method.equals("OPTIONS") ? ANY : null;

        int colon = target.indexOf("://");
        if (colon < 1) return null;
        for (int i = 0; i < colon; i++) {
            char c = target.charAt(i);
            boolean alpha = c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z';
            if (!alpha && (i == 0 || !(c >= '0' && c <= '9' || c == '+' || c == '-' || c == '.'))) return null;
        }
        int start = colon + 3;
        int end = start;
        while (end < target.length() && target.charAt(end) != '/' && target.charAt(end) != '?') end++;
        int pathEnd = pathEnd(target, end);
        if (pathEnd < 0) return null;
        boolean http = target.regionMatches(true, 0, "http", 0, colon) && colon == 4;
        boolean https = target.regionMatches(true, 0, "https", 0, colon) && colon == 5;
        String authority = target.substring(start, end);
        if (!http && !https) return all(authority, 0, authority.length(), PATH) || isAuthority(authority, false) ? FOREIGN : null;
        if (!isAuthority(authority, false)) return null; // also refuses userinfo and an empty host
        if (https) return SECURE;
        return pathEnd == end ? "/" : target.substring(end, pathEnd);
    }

    /** uri-host [ ":" port ] with a host that is not empty. */
    static boolean isAuthority(String s, boolean portRequired) {
        int hostEnd;
        if (s.startsWith("[")) {
            int close = s.indexOf(']');
            if (close < 0 || !isIpLiteral(s.substring(1, close))) return false;
            hostEnd = close + 1;
        } else {
            int colon = s.indexOf(':');
            hostEnd = colon < 0 ? s.length() : colon;
            if (hostEnd == 0 || !all(s, 0, hostEnd, REG_NAME)) return false;
        }
        if (hostEnd == s.length()) return !portRequired;
        if (s.charAt(hostEnd) != ':') return false;
        int port = 0;
        for (int i = hostEnd + 1; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c < '0' || c > '9') return false;
            port = port * 10 + (c - '0');
            if (port > 65535) return false;
        }
        return !portRequired || port > 0;
    }

    private static boolean isIpLiteral(String s) {
        if (s.startsWith("v") || s.startsWith("V")) {
            int dot = s.indexOf('.');
            if (dot < 2 || dot == s.length() - 1) return false;
            for (int i = 1; i < dot; i++) if (hex(s.charAt(i)) < 0) return false;
            for (int i = dot + 1; i < s.length(); i++) {
                char c = s.charAt(i);
                if (c != ':' && (c > 255 || !REG_NAME[c])) return false;
            }
            return true;
        }
        int gap = s.indexOf("::");
        if (gap < 0) return groups(s, true) == 8;
        if (s.indexOf("::", gap + 1) >= 0) return false;
        int left = groups(s.substring(0, gap), false);
        int right = groups(s.substring(gap + 2), true);
        return left >= 0 && right >= 0 && left + right <= 7;
    }

    /** The number of 16-bit groups in a colon-separated part of an IPv6 address, or -1. */
    private static int groups(String s, boolean ipv4Allowed) {
        if (s.isEmpty()) return 0;
        String[] parts = s.split(":", -1);
        int n = 0;
        for (int i = 0; i < parts.length; i++) {
            String p = parts[i];
            if (ipv4Allowed && i == parts.length - 1 && p.indexOf('.') >= 0) {
                if (!isIpv4(p)) return -1;
                n += 2;
                continue;
            }
            if (p.isEmpty() || p.length() > 4) return -1;
            for (int j = 0; j < p.length(); j++) if (hex(p.charAt(j)) < 0) return -1;
            n++;
        }
        return n;
    }

    private static boolean isIpv4(String s) {
        String[] parts = s.split("\\.", -1);
        if (parts.length != 4) return false;
        for (String p : parts) {
            if (p.isEmpty() || p.length() > 3 || p.length() > 1 && p.charAt(0) == '0') return false;
            int v = 0;
            for (int i = 0; i < p.length(); i++) {
                char c = p.charAt(i);
                if (c < '0' || c > '9') return false;
                v = v * 10 + c - '0';
            }
            if (v > 255) return false;
        }
        return true;
    }

    /** Removes SP and HTAB only. String.trim would also remove other controls. */
    static String trimOws(String s) {
        int a = 0;
        int b = s.length();
        while (a < b && (s.charAt(a) == ' ' || s.charAt(a) == '\t')) a++;
        while (b > a && (s.charAt(b - 1) == ' ' || s.charAt(b - 1) == '\t')) b--;
        return s.substring(a, b);
    }

    /** The members of a comma-separated list, without empty ones. Commas in quoted strings do not split. */
    static List<String> list(String value) {
        List<String> out = new ArrayList<>();
        boolean quoted = false;
        int start = 0;
        for (int i = 0; i <= value.length(); i++) {
            char c = i == value.length() ? ',' : value.charAt(i);
            if (quoted && i < value.length()) {
                if (c == '\\') i++;
                else if (c == '"') quoted = false;
            } else if (c == '"') {
                quoted = true;
            } else if (c == ',') {
                String m = trimOws(value.substring(start, Math.min(i, value.length())));
                if (!m.isEmpty()) out.add(m);
                start = i + 1;
            }
        }
        // A backslash at the very end can step over the final delimiter.
        if (start < value.length() && quoted) out.add(value.substring(start));
        return out;
    }
}
