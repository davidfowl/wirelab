import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.Locale;

/** The current time as an IMF-fixdate, formatted once a second. For the server thread only. */
final class HttpDate {
    private HttpDate() {}

    private static final DateTimeFormatter FORMAT =
        DateTimeFormatter.ofPattern("EEE, dd MMM yyyy HH:mm:ss 'GMT'", Locale.US).withZone(ZoneOffset.UTC);
    private static long second = -1;
    private static String text;

    static String now() {
        long s = System.currentTimeMillis() / 1000;
        if (s != second) {
            text = FORMAT.format(Instant.ofEpochSecond(s));
            second = s;
        }
        return text;
    }
}
