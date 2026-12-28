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

    // The generated runner can consume an object without needing the
    // private DLL reference in its own method signatures. HttpResponse
    // is a class, so this upcast does not box.
    [Benchmark] public object Memory() => new HttpResponse(200, Body);
    [Benchmark] public object Write() => HttpResponse.Write(Body.Length, Fill);
    [Benchmark] public object Stream() => HttpResponse.Stream(Produce, Body.Length);
    [Benchmark] public object Text() => HttpResponse.Text("abc");
}
