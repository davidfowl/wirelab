# Application boundary tests

Build the [examples](../../examples) in Release mode for C#, as hello for Blood and with the :hello target for Rattle. Stop any manually started listeners. From the repository root run

```sh
dotnet build examples/csharp -c Release
(cd examples/blood && blood build -o hello)
(cd src/rattle && bazel build :hello)
python -m tests.library.consumers
```

Pass csharp, blood or rattle to select a subset. BLOOD_EXAMPLE and RATTLE_EXAMPLE override executable paths. The runner starts and stops each listener on loopback.

[consumers.py](consumers.py) checks HEAD with a successor, 100 Continue, binary echo, trailers, routing, closure and premature EOF. It splits a fixed-length request at every byte offset into two writes. TCP can combine the writes. The check observes responses and their boundaries, without assuming the server made two reads.
