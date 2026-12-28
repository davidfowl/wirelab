using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public sealed record ClientConnectOptions
{
    /// <summary>Asked for each address just before a connection to it starts, after the lookup.
    /// Return false to refuse it. An IPv4 address inside IPv6 arrives as IPv4. A server that
    /// connects to names from outside wants <see cref="ClientConnect.IsPublic"/>.</summary>
    public Func<IPAddress, bool>? Allow { get; init; }
    /// <summary>How long one address may be tried alone. After that the next is tried beside it (RFC 8305).</summary>
    public TimeSpan AttemptDelay { get; init; } = TimeSpan.FromMilliseconds(250);
    /// <summary>Replaces the platform's resolver.</summary>
    public Func<string, CancellationToken, Task<IPAddress[]>>? Resolve { get; init; }
}

/// <summary>None of the addresses was allowed. Nothing was sent.</summary>
public sealed class ClientAddressException(string host) : IOException($"No address of {host} is allowed");

/// <summary>Connects by host name. Use it to open the connections of a <see cref="ClientPool"/>.</summary>
public static class ClientConnect
{
    // One answer cannot make us try addresses without end.
    const int MaxAddresses = 16;

    /// <summary>A function that opens a connection to a host name or IP address. Each call looks the
    /// name up again and tries its addresses in turn, both families alternately. Its token bounds the
    /// lookup and all attempts together. The returned stream owns its socket.</summary>
    public static Func<CancellationToken, ValueTask<Stream>> To(string host, int port, ClientConnectOptions? options = null)
    {
        ArgumentException.ThrowIfNullOrEmpty(host);
        if (port is < 1 or > 65535) throw new ArgumentOutOfRangeException(nameof(port));
        options ??= new();
        if (options.AttemptDelay.TotalMilliseconds is < 1 or > int.MaxValue) throw new ArgumentOutOfRangeException(nameof(options));
        return new Target(host, port, options).OpenAsync;
    }

    /// <summary>Whether an address belongs to the public internet. False for loopback, private,
    /// link-local, shared, documentation, multicast and reserved addresses, and for IPv6 ranges that
    /// carry an IPv4 address. See spec/CLIENT-CONNECT.md.</summary>
    public static bool IsPublic(IPAddress address)
    {
        ArgumentNullException.ThrowIfNull(address);
        if (address.IsIPv4MappedToIPv6) address = address.MapToIPv4();
        Span<byte> b = stackalloc byte[16];
        address.TryWriteBytes(b, out int size);
        if (size == 4)
            return !(b[0] is 0 or 10 or 127 or >= 224 ||
                b[0] == 100 && (b[1] & 0xC0) == 64 ||
                b[0] == 169 && b[1] == 254 ||
                b[0] == 172 && (b[1] & 0xF0) == 16 ||
                b[0] == 192 && (b[1] == 168 || b[1] == 0 && b[2] is 0 or 2 || b[1] == 88 && b[2] == 99) ||
                b[0] == 198 && ((b[1] & 0xFE) == 18 || b[1] == 51 && b[2] == 100) ||
                b[0] == 203 && b[1] == 0 && b[2] == 113);
        // Only 2000::/3 is given out. Inside it, leave out 2001::/23, 2001:db8::/32, 2002::/16 and 3fff::/20.
        return (b[0] & 0xE0) == 0x20 &&
            !(b[0] == 0x20 && b[1] == 1 && ((b[2] & 0xFE) == 0 || b[2] == 0x0D && b[3] == 0xB8)) &&
            !(b[0] == 0x20 && b[1] == 2) && !(b[0] == 0x3F && b[1] == 0xFF && (b[2] & 0xF0) == 0);
    }

    sealed class Target(string host, int port, ClientConnectOptions options)
    {
        readonly Lock gate = new();
        // The platform's lookup cannot be stopped, only left alone. Share one that still
        // runs, so that a resolver that hangs never holds more than one thread for us.
        Task<IPAddress[]>? lookup;

        Task<IPAddress[]> Lookup(CancellationToken cancellation)
        {
            if (IPAddress.TryParse(host, out var literal)) return Task.FromResult<IPAddress[]>([literal]);
            lock (gate)
            {
                if (lookup is not { IsCompleted: false })
                    lookup = Task.Run(() => options.Resolve is { } resolve ? resolve(host, CancellationToken.None) : Dns.GetHostAddressesAsync(host));
                return lookup.WaitAsync(cancellation);
            }
        }

        public async ValueTask<Stream> OpenAsync(CancellationToken cancellation)
        {
            var addresses = Order(await Lookup(cancellation));
            using var stop = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
            var running = new List<Task<Socket>>();
            Exception? error = null;
            int next = 0;
            Task? delay = null;
            try
            {
                while (true)
                {
                    cancellation.ThrowIfCancellationRequested();
                    // Start one if nothing runs, or the last one had its time alone.
                    if (next < addresses.Count && (running.Count == 0 || delay is { IsCompleted: true }))
                    {
                        var address = addresses[next++];
                        // The answer is for this very address, so a name cannot change under it.
                        if (options.Allow is { } allow && !allow(address)) continue;
                        running.Add(DialAsync(address, stop.Token));
                        delay = Task.Delay(options.AttemptDelay, stop.Token);
                    }
                    if (running.Count == 0)
                        throw error ?? (addresses.Count == 0 ? new SocketException((int)SocketError.HostNotFound) : new ClientAddressException(host));
                    Task first = Task.WhenAny(running);
                    await (next < addresses.Count ? Task.WhenAny(first, delay!) : first);
                    for (int i = 0; i < running.Count; i++)
                    {
                        if (!running[i].IsCompleted) continue;
                        var ended = running[i];
                        running.RemoveAt(i--);
                        if (ended.IsCompletedSuccessfully) return new NetworkStream(ended.Result, ownsSocket: true);
                        // The first failure is the one to report.
                        try { await ended; }
                        catch (Exception failure) { error ??= failure; }
                        // Do not let the next address wait for the delay.
                        delay = Task.CompletedTask;
                    }
                }
            }
            finally
            {
                stop.Cancel();
                // One of the others can still have connected.
                foreach (var other in running)
                {
                    try { (await other).Dispose(); }
                    catch (Exception) { }
                }
            }
        }

        async Task<Socket> DialAsync(IPAddress address, CancellationToken cancellation)
        {
            var socket = new Socket(address.AddressFamily, SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
            try
            {
                await socket.ConnectAsync(new IPEndPoint(address, port), cancellation);
                return socket;
            }
            catch
            {
                socket.Dispose();
                throw;
            }
        }

        // RFC 8305 §4. Keep the resolver's order, and alternate the families from the first one on.
        static List<IPAddress> Order(IPAddress[] found)
        {
            var same = new Queue<IPAddress>();
            var other = new Queue<IPAddress>();
            var result = new List<IPAddress>();
            AddressFamily? family = null;
            foreach (var raw in found)
            {
                var address = raw.IsIPv4MappedToIPv6 ? raw.MapToIPv4() : raw;
                family ??= address.AddressFamily;
                (address.AddressFamily == family ? same : other).Enqueue(address);
            }
            while (result.Count < MaxAddresses && same.Count + other.Count > 0)
            {
                if (same.TryDequeue(out var a) && !result.Contains(a)) result.Add(a);
                if (result.Count < MaxAddresses && other.TryDequeue(out var b) && !result.Contains(b)) result.Add(b);
            }
            return result;
        }
    }
}
