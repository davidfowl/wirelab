## Production readiness

**All seven criteria remain open for each server.** The table lists the evidence
still needed for one build and deployment. It is a maintained snapshot of the
[release checklist](https://github.com/davidfowl/wirelab/blob/main/docs/READINESS.md#production-exit-criteria).
Follow the linked trackers for individual checks. CI updates fast check results and soak trends automatically.

| Criterion | C# · .NET 11 | Blood | Native Rattle |
|---|---|---|---|
| [HTTP/1.1 behavior](https://github.com/davidfowl/wirelab/issues/6) | Candidate profiles and cancellation | Candidate profiles and ownership | Candidate profiles and [duplex progress](https://github.com/davidfowl/wirelab/issues/175) |
| [Security and proofs](https://github.com/davidfowl/wirelab/issues/7) | Owner review on shipped build | Owner review on shipped build | Owner review on shipped build |
| [Interoperability](https://github.com/davidfowl/wirelab/issues/8) | Deployed proxy matrix | Deployed proxy matrix | [Proxy coverage](https://github.com/davidfowl/wirelab/issues/79) |
| [Resources](https://github.com/davidfowl/wirelab/issues/2) and [progress](https://github.com/davidfowl/wirelab/issues/4) | Busy clients and process limits | Scoped worker contention | Blocking worker contention |
| [Sustained performance](https://github.com/davidfowl/wirelab/issues/9) | Dedicated hosts and budgets | Dedicated hosts and budgets | Soak adapter, hosts and budgets |
| [Operations](https://github.com/davidfowl/wirelab/issues/10) | Drain and rollback under load | Drain and rollback under load | Drain and rollback under load |
| [Reproducibility](https://github.com/davidfowl/wirelab/issues/11) | Clean build and independent review | Clean build and independent review | [Clean compiler build](https://github.com/davidfowl/wirelab/issues/14) and review |

[Release tracker](https://github.com/davidfowl/wirelab/issues/1) ·
[Admission limits](https://github.com/davidfowl/wirelab/issues/3) ·
[Performance comparisons](https://github.com/davidfowl/wirelab/issues/5)

Qualification needs agreed traffic, hardware and limits, separate client scheduling
and server progress measurements, CPU, allocation and descriptor counts, and
repeated correct trials. Shared runners cannot establish a speed ranking.
