"""Observe the Native AOT runtime configuration before commanding any GC."""
from pathlib import Path
import sys

LIMIT = 32 * 1024 * 1024
ENV = {"DOTNET_GCHeapHardLimit": hex(LIMIT)}


def check(config, limited):
    if (not isinstance(config, dict)
            or config.keys() != {"GCConserveMem", "GCHeapHardLimit", "TotalAvailableMemoryBytes"}
            or not all(isinstance(value, str) and value.isdecimal() for value in config.values())):
        raise ValueError("missing or invalid GC settings")
    # Stock may already report a container-derived budget. Require a real
    # contrast and agreement with the independent GC memory snapshot.
    hard = int(config["GCHeapHardLimit"])
    available = int(config["TotalAvailableMemoryBytes"])
    if (config["GCConserveMem"] != "0" or available != hard
            or (hard != LIMIT if limited else hard <= LIMIT)):
        raise ValueError(f"unexpected GC configuration {config}")


def instrument(tree):
    host = tree / "comparison/boundary/csharp/Program.cs"
    text = host.read_text()
    marker = "while (Console.ReadLine() is { } command)"
    if text.count(marker) != 1:
        raise ValueError("counter loop changed")
    host.write_text(text.replace(marker, '''foreach (var entry in GC.GetConfigurationVariables())
    if (entry.Key is "GCConserveMem" or "GCHeapHardLimit")
        Console.WriteLine($"{entry.Key} {entry.Value}");
Console.WriteLine($"TotalAvailableMemoryBytes {GC.GetGCMemoryInfo().TotalAvailableMemoryBytes}");
Console.WriteLine("configured");
''' + marker))


if __name__ == "__main__":
    instrument(Path(sys.argv[1]))
