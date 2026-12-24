// Zero-based request identity, exclusive upper bounds. Preserve the largest
// abandoned window even if the replacement connection closes after one reply.
public static class RetryWindow {
    public static bool IsReplay(uint index, uint previousEnd) => index < previousEnd;
    public static uint Preserve(uint previousEnd, uint issued) => issued > previousEnd ? issued : previousEnd;
}
