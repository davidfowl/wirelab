/** A request that is refused: one empty response with this status, then the connection closes. */
final class HttpError extends Exception {
    private static final long serialVersionUID = 1L;
    final int status;

    private HttpError(int status) {
        super(null, null, false, false); // no stack trace: these are cheap and shared
        this.status = status;
    }

    static final HttpError BAD_REQUEST = new HttpError(400);
    static final HttpError TOO_LARGE = new HttpError(413);
    static final HttpError URI_TOO_LONG = new HttpError(414);
    static final HttpError EXPECTATION = new HttpError(417);
    static final HttpError FIELDS_TOO_LARGE = new HttpError(431);
    static final HttpError NOT_IMPLEMENTED = new HttpError(501);
    static final HttpError VERSION = new HttpError(505);
}
