#:property PublishAot=false
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

// Inspect the compiled consumers' Release library without running its code.
var root = args.Single();
Console.WriteLine("build,dll_bytes,text_virtual_bytes,field_il_bytes,literal_bytes");
foreach (string build in new[] { "before", "after" })
{
    using var file = File.OpenRead(Path.Combine(root, build, "csharp", "Http11.dll"));
    using var pe = new PEReader(file);
    int text = pe.PEHeaders.SectionHeaders.Single(s => s.Name == ".text").VirtualSize;
    MetadataReader md = pe.GetMetadataReader();
    var buffer = md.TypeDefinitions.Select(md.GetTypeDefinition)
        .Single(t => md.GetString(t.Name) == "ResponseBuffer");
    var field = buffer.GetMethods().Select(md.GetMethodDefinition)
        .Single(m => md.GetString(m.Name) == "Field");
    int il = pe.GetMethodBody(field.RelativeVirtualAddress).GetILReader().Length;
    var line = "Content-Type: text/plain; charset=utf-8\r\n\0"u8;
    int bytes = 0;
    foreach (var handle in md.FieldDefinitions)
    {
        int rva = md.GetFieldDefinition(handle).GetRelativeVirtualAddress();
        if (rva == 0) continue;
        var block = pe.GetSectionData(rva);
        if (block.Length >= line.Length && block.GetContent(0, line.Length).AsSpan().SequenceEqual(line))
            bytes += line.Length;
    }
    Console.WriteLine($"{build},{file.Length},{text},{il},{bytes}");
}
