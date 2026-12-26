# Formatting and storage in the C# response writer

Run from WireLab at `95e1c6754be2b15325c6fba3fe8d9e0e2cc515ad` with the
benchmark files present. The output directory must be fresh. Use CPUs 3
and 4 and a shared parent directory with the other Wire microbenchmarks.

```sh
here=bench/representations/wire/writer
bash "$here/run.sh" ../scratch/wire/writer
python3 "$here/report.py" ../scratch/wire/writer/results.csv
grep -E 'Assembly listing|Total bytes of code' ../scratch/wire/writer/*.asm
```

The runner copies the public library project and adds a partial Wire entry
point to that disposable assembly. Both builds use the shipping writer. One
changes just the 200 branch of ResponseBuffer.Start to append the constant
status prefix once. Both still read UTC now, format an RFC 1123 date, and
write the actual length and fields. This does not change the ownership of
the buffer or expose any new API.

- Get uses the fixed-text example's 12-byte body and Content-Type. Echo3
  and Echo4096 use a preexisting memory response without additional fields.
  The harness calls PlanResponse, SerializeEnvelope, SelectWrite and Append
  for these HTTP/1.1 content responses. These cases keep the 8 KiB output
  buffer through Reset. GetRent instead disposes after every response,
  including the clear on pool return. The pool is warm.
- Start covers the status line, Date and terminator. Number formats just 200.
  Both include Reset and the loop overhead. Their times do not add up to
  the cost of Get.
- Fit appends an 8 KiB block followed by an empty span. Grow appends one
  extra byte, forcing another rental, copying 8 KiB, clearing both rentals
  on return and renting the first again next time. Reset releases oversized
  storage. These are synthetic Append controls. SelectWrite would send a
  large memory body separately when it exceeds the free space.

Before timing, each case checks the full bytes, including parsing Date,
and retained capacity after Reset. After 8,192 warmups it checks the sum
of byte counts. Response objects, the connection and inputs are prepared
outside the loop. There is no transport, request handling, deadline, or
application execution here. Results do not establish a server speedup.

Linux x64, Xeon Platinum 8573C, SDK 11.0.101, runtime 11.0.1, Release, one logical
processor exposed to .NET, tiering disabled. Each round uses fresh
processes, alternating build order and reversing case order every two
rounds. Wall and process CPU durations are in 100 ns ticks. CPU can be
coarse on Linux. Allocations are managed bytes on the executing thread,
excluding warmup and initial pool population. JIT listings come from
separate processes after timing.

## Results

All 128 samples in [results.csv](results.csv) recorded zero timed managed
allocation. The table gives median process CPU ns/op. Changes and wins use
the eight paired ratios. A win means the literal used less CPU.

| Case | Current | Literal | Paired change | Wins |
|---|---:|---:|---:|---:|
| Number | 28.70 | 27.64 | −8.9% | 5/8 |
| Start | 222.61 | 182.51 | −16.8% | 8/8 |
| Get | 548.38 | 516.43 | −4.7% | 6/8 |
| GetRent | 881.65 | 844.83 | −3.8% | 6/8 |
| Echo3 | 350.87 | 309.80 | −12.5% | 8/8 |
| Echo4096 | 490.14 | 477.11 | −1.2% | 5/8 |
| Fit | 232.38 | 243.17 | +9.3% | 2/8 |
| Grow | 1187.83 | 1129.48 | −9.0% | 6/8 |

In FullOpts x64, Start grew from 868 to 901 code bytes. The current
status formatter inlines the positive decimal conversion. For status 200
the literal jumps over it, reducing Reserve calls on that path from five
to three. UTC and date-format calls remain. SerializeEnvelope stayed at
2,102 code bytes. Its length formatter still runs.

The strongest storage effect was returning and clearing an array or
crossing its size boundary. Keep the existing reuse and separate-write
decision. On this shared host even unchanged Number, Fit and Grow moved
about 9% in paired CPU. Start and Echo3 both improved in six wall-time
pairs. Echo4096 split four each way. Test the prefix in a separate
end-to-end trial with non-200 and close responses before shipping.
