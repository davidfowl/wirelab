foreach (string name in Exchange.Cases)
{
    using var stream = new Exchange(name);
    var timeout = TimeSpan.FromSeconds(10);
    stream.Run();
    await stream.CheckDelayedAsync().WaitAsync(timeout);
    await stream.CheckFailedWriteAsync(cancel: false).WaitAsync(timeout);
    await stream.CheckFailedWriteAsync(cancel: true).WaitAsync(timeout);
    Console.WriteLine($"Verified inline, delayed, I/O failure and cancellation for {name}");
}
