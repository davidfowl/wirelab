#:property PublishAot=false
// Run with .NET 11. The arguments are the RC10 kit and strict-job Http11.dll, in that order.
// Compare managed inputs only. Never rewrite a DLL or treat either identity as the other.
using System.Reflection.Metadata;
using System.Reflection.Metadata.Ecma335;
using System.Reflection.PortableExecutable;
using System.Security.Cryptography;

bool azure = args is [_, _, "--azure"];
if (args.Length != 2 && !azure)
    throw new ArgumentException("Expected kit and strict Http11.dll paths, optionally followed by --azure");
int shift = azure ? 8 : 24;

using var kitFile = File.OpenRead(args[0]);
using var jobFile = File.OpenRead(args[1]);
using var kit = new PEReader(kitFile);
using var job = new PEReader(jobFile);
var left = kit.GetMetadataReader();
var right = job.GetMetadataReader();

if (azure)
{
    var entry = job.ReadDebugDirectory().Single(e => e.Type == DebugDirectoryEntryType.CodeView);
    var symbols = job.ReadCodeViewDebugDirectoryData(entry);
    Console.WriteLine($"Module {right.GetGuid(right.GetModuleDefinition().Mvid)}, PDB {symbols.Guid}, path length {symbols.Path.Length}");
}

int count = 0;
foreach (var handle in left.MethodDefinitions)
{
    var rva = left.GetMethodDefinition(handle).RelativeVirtualAddress;
    Require(rva == right.GetMethodDefinition(handle).RelativeVirtualAddress, "method location");
    if (rva == 0)
        continue;

    // Include the method header, local signature, IL and exception regions.
    var length = kit.GetMethodBody(rva).Size;
    Require(length == job.GetMethodBody(rva).Size &&
        kit.GetSectionData(rva).GetContent(0, length).AsSpan().SequenceEqual(
            job.GetSectionData(rva).GetContent(0, length).AsSpan()), "method body");
    count++;
}

// Only the module identifier and the static data addresses may differ in CLI metadata.
// Check the single GUID and the complete FieldRVA table before excluding those ranges.
var kitMetadata = kit.GetMetadata().GetContent().ToArray();
var jobMetadata = job.GetMetadata().GetContent().ToArray();
var guid = left.GetHeapMetadataOffset(HeapIndex.Guid);
Require(guid == right.GetHeapMetadataOffset(HeapIndex.Guid) &&
    left.GetHeapSize(HeapIndex.Guid) == 16 && right.GetHeapSize(HeapIndex.Guid) == 16 &&
    MetadataTokens.GetHeapOffset(left.GetModuleDefinition().Mvid) == 1 &&
    MetadataTokens.GetHeapOffset(right.GetModuleDefinition().Mvid) == 1, "module ID");
kitMetadata.AsSpan(guid, 16).Clear();
jobMetadata.AsSpan(guid, 16).Clear();

const TableIndex table = TableIndex.FieldRva;
var rows = left.GetTableRowCount(table);
var start = left.GetTableMetadataOffset(table);
Require(rows > 0 && rows == right.GetTableRowCount(table) &&
    start == right.GetTableMetadataOffset(table) &&
    left.GetTableRowSize(table) == 6 && right.GetTableRowSize(table) == 6, "field table layout");
var locations = left.FieldDefinitions
    .Select(h => (Kit: left.GetFieldDefinition(h).GetRelativeVirtualAddress(),
                  Job: right.GetFieldDefinition(h).GetRelativeVirtualAddress()))
    .Where(f => f.Kit != 0 || f.Job != 0).ToArray();
Require(locations.Length == rows && locations.All(f => f.Kit > 0 && f.Job - f.Kit == shift),
    "field offsets");
var data = kit.GetSectionData(locations.Min(f => f.Kit)).GetContent();
Require(data.AsSpan().SequenceEqual(job.GetSectionData(locations.Min(f => f.Job)).GetContent().AsSpan()),
    "static data through section end");
for (int i = 0; i < rows; i++)
{
    // Keep the field index in each row. Only the four-byte relative address moves.
    kitMetadata.AsSpan(start + i * 6, 4).Clear();
    jobMetadata.AsSpan(start + i * 6, 4).Clear();
}
Require(kitMetadata.AsSpan().SequenceEqual(jobMetadata), "remaining CLI metadata");
CheckFile(kitFile, "f0590cb28a7d5c2565a56f9da7619f40bfc51db21d2c9eefa4b947245635483e");
CheckFile(jobFile, azure
    ? "72228ae8479d7a52a918cd1347f6725b97b4d38172249e11d8bd317c92a42dab"
    : "948bacd3e8910d037bc3b7a45d1edc5b8e603aaf2b6919a95cdcf191ceb4efc4");
Console.WriteLine($"{count} method bodies, {rows} field addresses shifted by {shift}, {data.Length} static bytes");

static void CheckFile(FileStream file, string expected)
{
    file.Position = 0;
    Require(Convert.ToHexStringLower(SHA256.HashData(file)) == expected, "RC10 identity");
}

static void Require(bool ok, string check)
{
    if (!ok)
        throw new InvalidDataException(check);
}
