using System.Reflection;
using Http11;

// The stock of upload blocks is internal, so reach it by name.
static class BodyBlocksChecks
{
    const BindingFlags Hidden = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
    static readonly Type Blocks = typeof(HttpServer).Assembly.GetType("BodyBlocks", true)!;

    sealed class Stock(int cpus, int most, TimeSpan rest)
    {
        readonly object stock = Activator.CreateInstance(Blocks, Hidden, null, [cpus, most, rest], null)!;
        readonly MethodInfo rent = Blocks.GetMethod("Rent", Hidden)!, giveBack = Blocks.GetMethod("Return", Hidden)!,
            visit = Blocks.GetMethod("Visit", Hidden)!;
        public byte[] Rent(int size) => (byte[])rent.Invoke(stock, [size])!;
        public void Return(byte[] block) => giveBack.Invoke(stock, [block]);
        public void Visit() => visit.Invoke(stock, null);
        public int Kept => ((object[])Blocks.GetField("shelves", Hidden)!.GetValue(stock)!)
            .Sum(shelf => ((Stack<byte[]>[])shelf.GetType().GetField("Stocks")!.GetValue(shelf)!).Sum(s => s.Count));
        // The lock of the only shelf.
        public Lock Gate
        {
            get
            {
                object shelf = ((object[])Blocks.GetField("shelves", Hidden)!.GetValue(stock)!)[0];
                return (Lock)shelf.GetType().GetField("Gate")!.GetValue(shelf)!;
            }
        }
        public bool Visiting => (bool)Blocks.GetField("visiting", Hidden)!.GetValue(stock)!;
    }

    static void Require(bool holds, string broken)
    {
        if (!holds) throw new InvalidDataException(broken);
    }

    // Take this many blocks at once, write on them and give them back.
    static void Burst(Stock stock, int count, int size = 128 * 1024)
    {
        var held = new List<byte[]>();
        for (int i = 0; i < count; i++) held.Add(stock.Rent(size));
        Require(held.Distinct().Count() == count, "Two uploads hold one block");
        foreach (var block in held)
        {
            block.AsSpan().Fill(1);
            stock.Return(block);
        }
    }

    public static async Task Check()
    {
        var never = TimeSpan.FromHours(1);
        var stock = new Stock(1, 4, never);
        foreach (var (asked, given) in new[] { (1, 8192), (8192, 8192), (8193, 16384), (32768, 32768), (65537, 131072), (131072, 131072) })
        {
            var block = stock.Rent(asked);
            Require(block.Length == given, $"Asked for {asked} bytes and got {block.Length}");
            block.AsSpan().Fill(1);
            stock.Return(block);
            var again = stock.Rent(asked);
            Require(ReferenceEquals(block, again), "A free block was not used again");
            Require(!again.AsSpan().ContainsAnyExcept((byte)0), "A block still holds an earlier upload");
        }

        stock = new Stock(1, 4, never);
        Burst(stock, 6);
        Require(stock.Kept == 4, $"Kept {stock.Kept} blocks, at most 4");

        // A full shelf gives to the next one, and an empty one takes from it.
        var wide = new Stock(3, 2, never);
        Burst(wide, 6);
        Require(wide.Kept == 6, $"Three shelves of two kept {wide.Kept} blocks");
        var before = new HashSet<byte[]>();
        for (int i = 0; i < 6; i++) before.Add(wide.Rent(128 * 1024));
        Require(wide.Kept == 0, "Another CPU's blocks were not used");

        // Steady bursts keep their blocks. One smaller burst lets the rest go.
        for (int i = 0; i < 3; i++)
        {
            stock.Visit();
            Require(stock.Kept == 4, "A visit took blocks that every burst needs");
            Burst(stock, 4);
        }
        stock.Visit();
        Burst(stock, 1);
        stock.Visit();
        Require(stock.Kept == 1, $"{stock.Kept} blocks stay after bursts of one");
        stock.Visit();
        Require(stock.Kept == 0 && !stock.Visiting, "An idle stock keeps its blocks");

        // The timer does the same by itself, and starts again after it stopped.
        stock = new Stock(1, 4, TimeSpan.FromMilliseconds(20));
        for (int i = 0; i < 2; i++)
        {
            Burst(stock, 3);
            long start = Environment.TickCount64;
            while (stock.Visiting)
            {
                Require(Environment.TickCount64 - start < 10_000, "Nobody took the idle blocks");
                await Task.Delay(5);
            }
            Require(stock.Kept == 0, "The visits stopped while blocks were left");
        }

        // Eight threads share blocks with the timer. No block has two owners.
        foreach (int cpus in new[] { 1, 4 })
        {
            stock = new Stock(cpus, 8 / cpus, TimeSpan.FromMilliseconds(1));
            await Task.WhenAll(Enumerable.Range(1, 8).Select(owner => Task.Run(() =>
            {
                for (int i = 0; i < 10_000; i++)
                {
                    var block = stock.Rent(8192 << (i % 3));
                    Require(!block.AsSpan().ContainsAnyExcept((byte)0), "A block still holds an earlier upload");
                    block.AsSpan().Fill((byte)owner);
                    if (i % 16 == 0) Thread.Yield();
                    Require(!block.AsSpan().ContainsAnyExcept((byte)owner), "Two uploads hold one block");
                    stock.Return(block);
                }
            })));
        }

        // Stop a visit in the middle of its look. A block that comes back now
        // must find the visits ended, so that it starts them again.
        stock = new Stock(1, 4, never);
        Burst(stock, 1);
        stock.Visit();
        Task visit;
        lock (stock.Gate)
        {
            visit = Task.Run(stock.Visit);
            Require(SpinWait.SpinUntil(() => !stock.Visiting, 10_000), "A late block would be kept with nobody to visit");
        }
        await visit;
        Require(stock.Kept == 0 && !stock.Visiting, "The held visit did not finish");
        Console.WriteLine("Upload blocks checked.");
    }
}
