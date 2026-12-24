using System;
using Http11;

// Only the standalone loopback programs use this profile. The Http11
// library accepts ServerOptions from its caller and has no test addresses.
internal static class FixtureOptions
{
    internal static readonly ServerOptions Server = new() { Port = 18094, MaxConnections = 4 };
    internal static readonly string TunnelAuthority = $"localhost:{Server.Port}";
    internal const string Protocol = "fixture/1";
    internal const string HandoffPath = "/handoff";
    internal const string HealthPath = "/health";
    internal const string EchoPath = "/echo";
    internal const string TrailerPath = "/trailers";
    internal const int OriginPort = 18093;
    internal static readonly TimeSpan ConnectTimeout = TimeSpan.FromSeconds(10);
    internal static readonly TimeSpan ExchangeTimeout = TimeSpan.FromSeconds(30);
    internal static readonly TimeSpan HandoffTimeout = TimeSpan.FromSeconds(5);
}
