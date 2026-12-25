#nullable enable
namespace Simulation;

// Work the server posts to "another thread" lands here instead. The test
// picks which ready piece runs next, so one seed fixes the whole schedule.
sealed class ScheduleContext : SynchronizationContext
{
    readonly List<(SendOrPostCallback Work, object? State)> ready = [];

    public override void Post(SendOrPostCallback work, object? state) { lock (ready) ready.Add((work, state)); }
    public override void Send(SendOrPostCallback work, object? state) => work(state);
    public override SynchronizationContext CreateCopy() => this;

    public int Drain(Random random)
    {
        int ran = 0;
        while (true)
        {
            (SendOrPostCallback Work, object? State) next;
            lock (ready)
            {
                if (ready.Count == 0) return ran;
                int pick = random.Next(ready.Count);
                next = ready[pick];
                ready.RemoveAt(pick);
            }
            next.Work(next.State);
            ran++;
        }
    }
}
