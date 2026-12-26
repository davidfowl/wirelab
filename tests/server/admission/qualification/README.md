# Does every incumbent finish, and what stays charged?

[#244](https://github.com/davidfowl/wirelab/issues/244) checks two parts of the
[connection policy](../../../../spec/CONNECTIONS.md) on Linux. These are
experimental acceptance criteria for the example and test hosts. They cannot
qualify an unspecified deployment.

## Criteria set before capture

* Run the existing whole-GET busy workload with every slot occupied.
  Require all 41 replies per incumbent and the extra waiter's verified
  reply. Keep the 30 ms requested pause, 200 ms waiter delay and 100 ms
  idle floor. Report late client sends separately. An EOF still fails,
  even after a legitimate retirement. A silent peer's one-second
  replacement rule is a different check.
* Give two listeners A/B and serial hosts C/D the same eight-byte
  request budget. Hold two bytes on each. Put one three-byte request
  in each host's accept queue. Stop A, abort C, complete D, then
  complete both successors and B. Require stable free balances
  0, 2, 1, 0, 3, 6, 8. No queued request can receive a grant while
  its host is occupied. An over-budget request must get a final 503
  before 100 Continue. Check a fresh grant after recovery.
* Set a hard 512-descriptor ceiling on each multi-host child. For this
  small fixture require peak resident memory below or equal to 128 MiB
  on .NET and 48 MiB on Blood and Rattle. After cleanup no additional
  socket may remain relative to the startup count minus A. Measure
  the kernel queues separately from accepted sockets. No inference of
  a global backlog cap follows from offering one waiter per host.
