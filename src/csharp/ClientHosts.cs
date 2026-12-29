using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11;

public sealed record ClientHostsOptions
{
    /// <summary>Open connections to all hosts together, counting those being opened or closed. At
    /// least <see cref="ClientPoolOptions.MaxConnections"/> of <see cref="Host"/>, which limits one host.</summary>
    public int MaxConnections { get; init; } = 64;
    /// <summary>Applies to each host by itself. Its wait covers both limits.</summary>
    public ClientPoolOptions Host { get; init; } = new();
    /// <summary>How to connect. A server that takes host names from outside wants
    /// <see cref="ClientConnect.IsPublic"/> here.</summary>
    public ClientConnectOptions Connect { get; init; } = new();
    /// <summary>Speak HTTPS with every host. A port that is not given is then 443. Each certificate is
    /// checked for the host that the request names. Without this it is cleartext HTTP, and no host is
    /// ever asked both ways by one client.</summary>
    public ClientTlsOptions? Tls { get; init; }
    /// <summary>Replaces the connect. With <see cref="Tls"/> the handshake follows on its stream. It gets the host in lower case, without the brackets of an
    /// IPv6 address, and the port. See <see cref="ClientPool"/> for what it must do.</summary>
    public Func<string, int, CancellationToken, ValueTask<Stream>>? Open { get; init; }
}

/// <summary>One client for many hosts, over HTTPS or cleartext HTTP. It keeps a <see cref="ClientPool"/> for each host
/// and port that is in use, and limits the connections of all of them together. See spec/CLIENT-HOSTS.md.</summary>
public sealed class ClientHosts : IAsyncDisposable
{
    internal sealed class Entry
    {
        internal required string Authority;
        internal ClientPool Pool = null!;
        // Requests on their way into the pool. Later the pool counts their places.
        internal int Users;
    }

    readonly ClientHostsOptions options;
    readonly ClientPlaces places;
    readonly ClientTls? tls;
    readonly int usual;
    readonly Lock gate = new();
    readonly Dictionary<string, Entry> hosts = [];
    readonly Dictionary<ClientPool, Entry> entries = [];
    bool closed;

    public ClientHosts(ClientHostsOptions? options = null)
    {
        this.options = options ?? new();
        if (this.options.MaxConnections < this.options.Host.MaxConnections)
            throw new ArgumentOutOfRangeException(nameof(options));
        // Report other bad options here, not on every send.
        _ = new ClientPool("host", static _ => throw new InvalidOperationException(), this.options.Host);
        _ = ClientConnect.To("host", 80, this.options.Connect);
        if (this.options.Tls is { } secure) tls = new(secure);
        usual = tls == null ? 80 : 443;
        places = new(this, this.options.MaxConnections);
    }

    /// <summary>Send one request to a host[:port] and return its complete response. Failures are those of
    /// <see cref="ClientPool.SendAsync"/>. An authority that is not valid is refused in the same way.</summary>
    public ValueTask<ClientResponse> SendAsync(string authority, ClientRequest request, CancellationToken cancellationToken = default) =>
        UseAsync(authority, pool => pool.SendAsync(request, cancellationToken));

    /// <summary>As <see cref="ClientPool.DownloadAsync"/>.</summary>
    public ValueTask<ClientResponse> DownloadAsync(string authority, ClientRequest request, Stream destination, CancellationToken cancellationToken = default) =>
        UseAsync(authority, pool => pool.DownloadAsync(request, destination, cancellationToken));

    /// <summary>As <see cref="ClientPool.OpenAsync"/>.</summary>
    public ValueTask<ClientReply> OpenAsync(string authority, ClientRequest request, CancellationToken cancellationToken = default) =>
        UseAsync(authority, pool => pool.OpenAsync(request, cancellationToken));

    /// <summary>Hosts with a connection or a request right now.</summary>
    public int Count { get { lock (gate) return hosts.Count; } }

    /// <summary>Close every pool and wait for the running requests to end.</summary>
    public async ValueTask DisposeAsync()
    {
        Entry[] all;
        lock (gate)
        {
            closed = true;
            all = [.. hosts.Values];
        }
        places.Close();
        var ends = new List<Task>();
        foreach (var entry in all) ends.Add(entry.Pool.DisposeAsync().AsTask());
        await Task.WhenAll(ends);
    }

    async ValueTask<T> UseAsync<T>(string authority, Func<ClientPool, ValueTask<T>> run)
    {
        ArgumentNullException.ThrowIfNull(authority);
        if (Split(authority, usual) is not { } origin)
            throw new ClientException(ClientFailureReason.Refused, false, new ArgumentException("Expected host[:port]", nameof(authority)));
        var (host, port) = origin;
        // Two spellings share a pool only if they differ in case or in saying the usual port.
        string name = port == usual ? host : $"{host}:{port}";
        Entry? entry;
        lock (gate)
        {
            if (closed) throw new ClientPoolClosedException();
            if (!hosts.TryGetValue(name, out entry))
            {
                entry = new() { Authority = name };
                entry.Pool = new(name, Opener(host, port), options.Host, places);
                hosts.Add(name, entry);
                entries.Add(entry.Pool, entry);
            }
            entry.Users++;
        }
        try { return await run(entry.Pool); }
        finally
        {
            lock (gate) entry.Users--;
            Emptied(entry.Pool);
        }
    }

    Func<CancellationToken, ValueTask<Stream>> Opener(string host, int port)
    {
        if (host[0] == '[') host = host[1..^1];
        Func<CancellationToken, ValueTask<Stream>> plain = options.Open is { } open ? cancellation => open(host, port, cancellation) : ClientConnect.To(host, port, options.Connect);
        return tls is { } secure ? async cancellation => await secure.OverAsync(await plain(cancellation), host, cancellation) : plain;
    }

    internal static (string Host, int Port)? Split(string authority, int usual)
    {
        if (!Wire.ClientAuthority(authority)) return null;
        int colon = authority.LastIndexOf(':');
        if (colon < 0 || authority[^1] == ']') return (authority.ToLowerInvariant(), usual);
        if (colon == 0 || !int.TryParse(authority.AsSpan(colon + 1), System.Globalization.NumberStyles.None, null, out int port) || port is < 1 or > 65535)
            return null;
        return (authority[..colon].ToLowerInvariant(), port);
    }

    // A pool without a connection or a request is nobody's. It keeps no memory for a host
    // that was asked once.
    internal void Emptied(ClientPool pool)
    {
        lock (gate)
        {
            if (!entries.TryGetValue(pool, out var entry) || entry.Users != 0 || !pool.Empty) return;
            entries.Remove(pool);
            hosts.Remove(entry.Authority);
        }
        _ = pool.DisposeAsync().AsTask();
    }

    // Close the connection that has been idle longest, whoever's it is.
    internal void Evict()
    {
        ClientPool? oldest = null;
        lock (gate)
        {
            long least = long.MaxValue;
            foreach (var pool in entries.Keys)
                if (pool.Oldest is { } since && since < least) (least, oldest) = (since, pool);
        }
        oldest?.Evict();
    }
}

/// <summary>The places that the pools of one <see cref="ClientHosts"/> share, first come, first served.</summary>
sealed class ClientPlaces(ClientHosts hosts, int most)
{
    readonly Lock gate = new();
    // A request that waits here already has a place in its own pool.
    readonly LinkedList<(ClientPool Pool, TaskCompletionSource<ClientPool.Held?> Turn)> waiters = [];
    int taken;
    bool closed;

    internal bool Wanted { get { lock (gate) return waiters.Count != 0; } }

    // Null is the right to open a connection.
    internal async ValueTask<ClientPool.Held?> TakeAsync(ClientPool pool, TimeSpan wait, CancellationToken cancellation)
    {
        LinkedListNode<(ClientPool Pool, TaskCompletionSource<ClientPool.Held?> Turn)> waiter;
        lock (gate)
        {
            if (closed) throw new ClientPoolClosedException();
            if (taken < most)
            {
                taken++;
                return null;
            }
            waiter = waiters.AddLast((pool, new(TaskCreationOptions.RunContinuationsAsynchronously)));
        }
        hosts.Evict();
        try { return await waiter.Value.Turn.Task.WaitAsync(wait, cancellation); }
        catch (Exception error) when (error is TimeoutException or OperationCanceledException)
        {
            lock (gate)
            {
                if (waiter.List != null)
                {
                    waiters.Remove(waiter);
                    if (error is TimeoutException) throw new ClientPoolFullException();
                    throw new ClientCanceledException(false, error, cancellation);
                }
            }
        }
        // As in the pool, an answer that came as the wait ended has to be accepted.
        return await waiter.Value.Turn.Task;
    }

    internal void Close()
    {
        lock (gate)
        {
            closed = true;
            foreach (var (_, turn) in waiters) turn.SetException(new ClientPoolClosedException());
            waiters.Clear();
        }
    }

    internal void Give()
    {
        lock (gate)
        {
            if (waiters.First is not { } waiter) { taken--; return; }
            waiters.Remove(waiter);
            waiter.Value.Turn.SetResult(null);
        }
    }

    // A connection and its place, if it is the turn of a request to the same host.
    internal bool Offer(ClientPool pool, ClientPool.Held held)
    {
        lock (gate)
        {
            if (waiters.First is not { } waiter || waiter.Value.Pool != pool) return false;
            waiters.Remove(waiter);
            waiter.Value.Turn.SetResult(held);
            return true;
        }
    }

    internal void Evict() => hosts.Evict();
    internal void Emptied(ClientPool pool) => hosts.Emptied(pool);
}
