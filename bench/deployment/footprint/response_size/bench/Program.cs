using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;
using Http11;

var runs = BenchmarkSwitcher.FromAssembly(typeof(Responses).Assembly).Run(args);
return !runs.Any() || runs.Any(s => s.HasCriticalValidationErrors || s.Reports.Any(r => !r.Success)) ? 1 : 0;

[MemoryDiagnoser]
public class Responses
{
    // The input bytes and both callbacks exist before the first invocation.
    static readonly ReadOnlyMemory<byte> Body = "abc"u8.ToArray();
    static readonly ResponseBodyWriter Fill = static destination =>
    {
        Body.Span.CopyTo(destination);
        return Body.Length;
    };
    static readonly AsyncResponseBodyWriter Produce = static (writer, token) => writer.WriteAsync(Body, token);

    [Benchmark] public HttpResponse Memory() => new(200, Body);
    [Benchmark] public HttpResponse Write() => HttpResponse.Write(Body.Length, Fill);
    [Benchmark] public HttpResponse Stream() => HttpResponse.Stream(Produce, Body.Length);
    [Benchmark] public HttpResponse Text() => HttpResponse.Text("abc");
}
