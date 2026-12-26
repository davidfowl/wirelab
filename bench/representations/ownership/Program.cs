if (!System.Runtime.GCSettings.IsServerGC) throw new InvalidOperationException("Expected server GC");
if (args is ["pool"])
{
    Meter.TrackPool = true;
    UploadProbe.Run();
}
else if (args is ["upload"]) UploadProbe.Run();
else if (args is ["client"]) ClientProbe.Run();
else if (args is ["server"]) ServerProbe.Run();
else throw new ArgumentException("Expected client, upload, pool or server");

static class Meter
{
    public static bool TrackPool;
    static PoolMeter pool;

    // Let the driver read this process's CPU clock around each batch.
    public static void Wait(string phase)
    {
        if (TrackPool)
        {
            if (phase == "ready") pool = new PoolMeter();
            else pool.Finish();
            return;
        }
        Console.WriteLine(phase);
        if (Console.ReadLine() == null) throw new EndOfStreamException();
    }
}
