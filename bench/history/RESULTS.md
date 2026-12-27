[Method and reproduction](README.md) · [All server medians](summary.csv)

# Store GET history

Each row covers one run. Read across it to compare throughput at the same load. Different rows can have different binaries, host contention, warmup and clients. A dash means the server was absent.

| Run and raw data | Clients | Warmup | Measured | Trials | Kestrel | Go | Node | nginx | C# | Blood | Rattle |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [initial](../library.csv) | 1 | 2,048 | 8,192 | 5 | 2,116 | 2,920 | 7,519 | 16,339 | 3,230 | 14,669 | 11,709 |
| [extended-warmup](../warm.csv) | 1 | 16,384 | 8,192 | 3 | – | – | – | – | 3,815 | 19,662 | 20,495 |
| [field-names](../csharp/fields/engines.csv) | 1 | 2,048 | 8,192 | 5 | 3,932 | 9,103 | 11,721 | 20,721 | 9,853 | 19,310 | 19,520 |
| [seven-1](../servers/engines.csv) | 1 | 2,048 | 8,192 | 7 | 2,561 | 3,114 | 9,256 | 15,127 | 4,283 | 15,840 | 12,435 |
| [seven-4](../servers/four.csv) | 4 | 2,048 | 8,192 | 7 | 4,854 | 10,515 | 5,862 | 13,782 | 5,851 | 18,027 | 14,011 |
| [2026-12-26-store-1](runs/2026-12-26-store-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | 1,841 | 3,776 | 7,967 | 16,228 | 4,336 | 12,246 | 12,223 |
| [2026-12-26-store-4](runs/2026-12-26-store-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | 5,011 | 18,078 | 8,073 | 9,249 | 6,776 | 23,774 | 23,030 |
| [2026-12-26-refresh-1](runs/2026-12-26-refresh-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | 2,431 | 2,821 | 8,411 | 15,638 | 4,360 | 12,452 | 12,474 |
| [2026-12-26-refresh-4](runs/2026-12-26-refresh-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | 5,832 | 11,980 | 7,795 | 12,804 | 10,453 | 23,673 | 18,518 |
| [2026-12-26-batch6-1](runs/2026-12-26-batch6-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | 8,371 | 14,555 | 17,980 | 20,337 | 14,572 | 20,316 | 20,458 |
| [2026-12-26-batch6-4](runs/2026-12-26-batch6-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | 24,622 | 49,775 | 35,065 | 58,155 | 35,128 | 50,309 | 51,253 |
| [2026-12-26-batch6-warm-1](runs/2026-12-26-batch6-warm-1/trials.csv) | 1 | 32,768 | 32,768 | 7 | 12,395 | 15,051 | 19,110 | 20,161 | 16,594 | 20,877 | 21,303 |
| [2026-12-26-batch6-warm-4](runs/2026-12-26-batch6-warm-4/trials.csv) | 4 | 32,768 | 32,768 | 7 | 24,191 | 52,379 | 44,868 | 61,322 | 32,571 | 59,154 | 59,481 |
| [2026-12-27-before-split-1](runs/2026-12-27-before-split-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | – | – | – | – | 4,186 | 14,798 | 17,863 |
| [2026-12-27-before-split-4](runs/2026-12-27-before-split-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | – | – | – | – | 9,772 | 17,816 | 18,027 |
| [2026-12-27-after-split-4](runs/2026-12-27-after-split-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | – | – | – | – | 17,050 | 32,794 | 32,592 |
| [2026-12-27-after-split-1](runs/2026-12-27-after-split-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | – | – | – | – | 5,671 | 17,906 | 18,706 |
| [2026-12-27-repeat-after-1](runs/2026-12-27-repeat-after-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | – | – | – | – | 6,120 | 20,475 | 21,337 |
| [2026-12-27-repeat-after-4](runs/2026-12-27-repeat-after-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | – | – | – | – | 16,311 | 37,577 | 30,876 |
| [2026-12-27-repeat-before-4](runs/2026-12-27-repeat-before-4/trials.csv) | 4 | 2,048 | 8,192 | 7 | – | – | – | – | 16,126 | 20,649 | 33,421 |
| [2026-12-27-repeat-before-1](runs/2026-12-27-repeat-before-1/trials.csv) | 1 | 2,048 | 8,192 | 7 | – | – | – | – | 7,922 | 21,624 | 20,927 |
| [2026-12-27-warm-split-4](runs/2026-12-27-warm-split-4/trials.csv) | 4 | 200,192 | 32,768 | 3 | – | – | – | – | 25,549 | 33,768 | 33,393 |
| [2026-12-27-warm-split-1](runs/2026-12-27-warm-split-1/trials.csv) | 1 | 200,192 | 32,768 | 3 | – | – | – | – | 9,036 | 20,041 | 21,437 |
| [2026-12-27-short-split-1](runs/2026-12-27-short-split-1/trials.csv) | 1 | 2,048 | 32,768 | 3 | – | – | – | – | 8,153 | 20,815 | 20,388 |
| [2026-12-27-short-split-4](runs/2026-12-27-short-split-4/trials.csv) | 4 | 2,048 | 32,768 | 3 | – | – | – | – | 16,699 | 32,595 | 28,215 |
| [323-before-1](runs/323-before-1/trials.csv) | 1 | 200,192 | 32,768 | 3 | – | – | – | – | 24,172 | 26,409 | 25,934 |
| [323-before-4](runs/323-before-4/trials.csv) | 4 | 200,192 | 32,768 | 3 | – | – | – | – | 49,639 | 45,378 | 31,019 |
| [323-after-4](runs/323-after-4/trials.csv) | 4 | 200,192 | 32,768 | 3 | – | – | – | – | 19,699 | 54,102 | 48,696 |
| [323-after-1](runs/323-after-1/trials.csv) | 1 | 200,192 | 32,768 | 3 | – | – | – | – | 24,005 | 24,378 | 25,958 |

Values are median validated requests per second. Warmup and measured counts are totals across clients per server trial. Each latency column below is a median of trial percentiles.

A lead counts a round with the shortest elapsed time for equal work or the lowest recorded p99. Tied servers each get credit. Servers run separately in rotating order. These counts describe variation within one run.

## initial

Recorded in [0f737dd](https://github.com/davidfowl/wirelab/commit/0f737dd12c69c2c56d891b7bb27ed0c5b6b3f672) · [Metadata](legacy.json) · [Trials](../library.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 16,339 | 9,217–21,349 | 19.7 | 1.96 | 42.1 | 332.7 | 3/5 | 2/5 |
| Blood | 14,669 | 8,621–19,933 | 25.9 | 1.05 | 42.1 | 473.8 | 1/5 | 1/5 |
| Rattle | 11,709 | 8,846–20,846 | 27.9 | 0.44 | 42.1 | 371.1 | 1/5 | 2/5 |
| Node | 7,519 | 3,810–7,615 | 97.3 | 52.66 | 67.3 | 1,213.4 | 0/5 | 0/5 |
| C# | 3,230 | 2,494–3,606 | 362.6 | 52.93 | 169.5 | 2,772.2 | 0/5 | 0/5 |
| Go | 2,920 | 2,030–6,026 | 291.6 | 12.57 | 137.6 | 3,862.7 | 0/5 | 0/5 |
| Kestrel | 2,116 | 1,832–2,516 | 582.1 | 69.76 | 252.8 | 3,374.0 | 0/5 | 0/5 |

## extended-warmup

Recorded in [0f737dd](https://github.com/davidfowl/wirelab/commit/0f737dd12c69c2c56d891b7bb27ed0c5b6b3f672) · [Metadata](legacy.json) · [Trials](../warm.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 20,495 | 12,141–21,589 | 19.2 | 0.45 | 41.4 | 174.8 | 2/3 | 2/3 |
| Blood | 19,662 | 14,496–20,627 | 21.4 | 1.05 | 41.2 | 185.2 | 1/3 | 1/3 |
| C# | 3,815 | 3,660–8,079 | 229.5 | 65.45 | 128.7 | 2,022.4 | 0/3 | 0/3 |

## field-names

Recorded in [e71f8c5](https://github.com/davidfowl/wirelab/commit/e71f8c5847b2f23a4c06e9e69b9a27a1e7c8f96c) · [Metadata](legacy.json) · [Trials](../csharp/fields/engines.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 20,721 | 12,314–26,789 | 16.8 | 1.97 | 39.3 | 186.6 | 2/5 | 4/5 |
| Rattle | 19,520 | 15,477–24,438 | 18.1 | 1.14 | 28.5 | 254.7 | 2/5 | 1/5 |
| Blood | 19,310 | 19,287–21,839 | 21.8 | 2.17 | 28.2 | 269.8 | 1/5 | 0/5 |
| Node | 11,721 | 10,983–14,441 | 63.3 | 52.34 | 61.3 | 450.4 | 0/5 | 0/5 |
| C# | 9,853 | 8,548–11,248 | 136.7 | 46.88 | 65.8 | 529.5 | 0/5 | 0/5 |
| Go | 9,103 | 5,287–12,038 | 90.9 | 12.66 | 68.6 | 669.0 | 0/5 | 0/5 |
| Kestrel | 3,932 | 3,650–4,908 | 315.6 | 68.72 | 150.3 | 1,639.2 | 0/5 | 0/5 |

## seven-1

Source [3f14bd8](https://github.com/davidfowl/wirelab/commit/3f14bd89b22b9862d0e3dedd13c80c62cc467a6b) · [Metadata](legacy.json) · [Trials](../servers/engines.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 15,840 | 12,068–22,072 | 29.7 | 2.20 | 40.5 | 495.7 | 3/7 | 2/7 |
| nginx | 15,127 | 10,146–20,603 | 21.1 | 1.94 | 43.1 | 339.3 | 4/7 | 4/7 |
| Rattle | 12,435 | 9,250–19,430 | 29.0 | 1.17 | 41.4 | 562.9 | 0/7 | 1/7 |
| Node | 9,256 | 2,373–10,892 | 77.9 | 51.53 | 65.9 | 635.3 | 0/7 | 0/7 |
| C# | 4,283 | 2,520–9,227 | 290.8 | 44.75 | 153.7 | 1,394.2 | 0/7 | 0/7 |
| Go | 3,114 | 2,460–5,696 | 240.9 | 12.57 | 150.3 | 2,406.9 | 0/7 | 0/7 |
| Kestrel | 2,561 | 2,028–3,272 | 476.0 | 69.59 | 260.3 | 2,449.9 | 0/7 | 0/7 |

## seven-4

Source [3f14bd8](https://github.com/davidfowl/wirelab/commit/3f14bd89b22b9862d0e3dedd13c80c62cc467a6b) · [Metadata](legacy.json) · [Trials](../servers/four.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 18,027 | 9,607–26,206 | 58.6 | 2.21 | 69.3 | 1,633.0 | 4/7 | 4/7 |
| Rattle | 14,011 | 9,726–37,022 | 72.1 | 1.16 | 152.6 | 1,975.3 | 2/7 | 3/7 |
| nginx | 13,782 | 6,010–24,846 | 43.4 | 1.96 | 157.6 | 2,220.9 | 0/7 | 0/7 |
| Go | 10,515 | 5,148–17,563 | 116.4 | 12.75 | 142.3 | 3,067.1 | 1/7 | 0/7 |
| Node | 5,862 | 4,038–7,687 | 173.3 | 52.52 | 380.7 | 4,248.7 | 0/7 | 0/7 |
| C# | 5,851 | 3,287–11,394 | 226.5 | 44.25 | 276.6 | 4,788.7 | 0/7 | 0/7 |
| Kestrel | 4,854 | 1,860–8,678 | 330.1 | 67.59 | 512.2 | 5,761.0 | 0/7 | 0/7 |

## 2026-12-26-store-1

Source [d5bd199](https://github.com/davidfowl/wirelab/commit/d5bd19913ec6c4c48d79dc1f0f06f72ce397e3a4) · [Metadata](runs/2026-12-26-store-1/manifest.json) · [Trials](runs/2026-12-26-store-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 16,228 | 10,491–23,312 | 20.7 | 1.98 | 41.2 | 395.8 | 4/7 | 4/7 |
| Blood | 12,246 | 8,155–23,319 | 36.6 | 2.22 | 40.2 | 776.8 | 2/7 | 2/7 |
| Rattle | 12,223 | 6,274–18,193 | 33.3 | 1.29 | 45.0 | 566.6 | 1/7 | 0/7 |
| Node | 7,967 | 6,959–10,462 | 81.1 | 52.39 | 67.1 | 923.2 | 0/7 | 1/7 |
| C# | 4,336 | 2,443–5,154 | 267.5 | 44.69 | 142.6 | 1,629.2 | 0/7 | 0/7 |
| Go | 3,776 | 1,490–6,432 | 232.4 | 12.78 | 138.6 | 3,284.1 | 0/7 | 0/7 |
| Kestrel | 1,841 | 1,247–2,624 | 726.7 | 69.86 | 287.3 | 3,652.6 | 0/7 | 0/7 |

## 2026-12-26-store-4

Source [d5bd199](https://github.com/davidfowl/wirelab/commit/d5bd19913ec6c4c48d79dc1f0f06f72ce397e3a4) · [Metadata](runs/2026-12-26-store-4/manifest.json) · [Trials](runs/2026-12-26-store-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 23,774 | 12,727–36,904 | 39.2 | 2.23 | 60.6 | 2,083.9 | 3/7 | 3/7 |
| Rattle | 23,030 | 11,582–48,010 | 40.5 | 1.29 | 70.3 | 1,178.6 | 3/7 | 2/7 |
| Go | 18,078 | 4,819–26,484 | 74.3 | 12.88 | 99.8 | 1,713.3 | 0/7 | 1/7 |
| nginx | 9,249 | 6,684–24,926 | 64.7 | 1.98 | 198.8 | 3,087.2 | 1/7 | 1/7 |
| Node | 8,073 | 5,751–18,427 | 124.4 | 51.68 | 298.7 | 3,184.0 | 0/7 | 0/7 |
| C# | 6,776 | 4,003–14,174 | 196.9 | 43.80 | 253.1 | 3,841.2 | 0/7 | 0/7 |
| Kestrel | 5,011 | 3,007–9,208 | 293.2 | 67.88 | 420.3 | 5,203.7 | 0/7 | 0/7 |

## 2026-12-26-refresh-1

Source [78b71f3](https://github.com/davidfowl/wirelab/commit/78b71f312943a19367e6e04e017676f0acc30333) · [Metadata](runs/2026-12-26-refresh-1/manifest.json) · [Trials](runs/2026-12-26-refresh-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 15,638 | 10,300–20,823 | 21.6 | 1.98 | 42.5 | 372.4 | 5/7 | 5/7 |
| Rattle | 12,474 | 4,513–19,373 | 28.9 | 1.23 | 40.8 | 660.3 | 2/7 | 2/7 |
| Blood | 12,452 | 7,776–19,946 | 33.4 | 2.20 | 40.9 | 604.5 | 0/7 | 0/7 |
| Node | 8,411 | 4,031–8,819 | 90.5 | 51.32 | 67.6 | 820.4 | 0/7 | 0/7 |
| C# | 4,360 | 1,824–6,875 | 309.9 | 46.42 | 148.0 | 1,666.7 | 0/7 | 0/7 |
| Go | 2,821 | 2,443–4,617 | 307.9 | 12.95 | 140.3 | 4,026.2 | 0/7 | 0/7 |
| Kestrel | 2,431 | 1,987–2,670 | 510.0 | 69.66 | 262.4 | 3,146.0 | 0/7 | 0/7 |

The shared cgroup recorded 0 throttled periods across 1,190 quota periods and 0 µs of throttling during this run, including warmup and other processes.

## 2026-12-26-refresh-4

Source [78b71f3](https://github.com/davidfowl/wirelab/commit/78b71f312943a19367e6e04e017676f0acc30333) · [Metadata](runs/2026-12-26-refresh-4/manifest.json) · [Trials](runs/2026-12-26-refresh-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 23,673 | 8,111–31,498 | 48.4 | 2.23 | 62.1 | 1,766.4 | 3/7 | 2/7 |
| Rattle | 18,518 | 7,650–50,984 | 50.9 | 1.29 | 74.5 | 1,346.9 | 1/7 | 2/7 |
| nginx | 12,804 | 8,728–27,232 | 46.6 | 1.98 | 91.5 | 1,846.5 | 1/7 | 1/7 |
| Go | 11,980 | 9,611–31,041 | 103.0 | 12.91 | 126.2 | 2,237.8 | 2/7 | 2/7 |
| C# | 10,453 | 3,377–14,633 | 141.1 | 43.65 | 199.0 | 2,482.3 | 0/7 | 0/7 |
| Node | 7,795 | 3,478–15,084 | 125.2 | 51.84 | 239.5 | 4,052.7 | 0/7 | 0/7 |
| Kestrel | 5,832 | 2,081–10,650 | 270.6 | 67.65 | 380.6 | 4,660.6 | 0/7 | 0/7 |

The shared cgroup recorded 2 throttled periods across 682 quota periods and 121,428 µs of throttling during this run, including warmup and other processes.

## 2026-12-26-batch6-1

Source [5d97877](https://github.com/davidfowl/wirelab/commit/5d97877cda608b54320433bb6120158576c0e47a) · [Metadata](runs/2026-12-26-batch6-1/manifest.json) · [Trials](runs/2026-12-26-batch6-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 20,458 | 19,189–21,028 | 17.3 | 1.36 | 44.1 | 127.0 | 2/7 | 0/7 |
| nginx | 20,337 | 19,503–20,601 | 16.5 | 3.31 | 46.6 | 85.5 | 3/7 | 7/7 |
| Blood | 20,316 | 19,721–20,841 | 18.5 | 3.34 | 45.9 | 123.0 | 2/7 | 0/7 |
| Node | 17,980 | 16,699–18,371 | 40.0 | 66.39 | 51.2 | 164.3 | 0/7 | 0/7 |
| C# | 14,572 | 13,624–15,015 | 122.4 | 45.35 | 63.0 | 157.2 | 0/7 | 0/7 |
| Go | 14,555 | 13,815–14,751 | 64.3 | 13.62 | 64.9 | 158.9 | 0/7 | 0/7 |
| Kestrel | 8,371 | 8,156–8,942 | 242.3 | 69.82 | 108.3 | 308.7 | 0/7 | 0/7 |

## 2026-12-26-batch6-4

Source [5d97877](https://github.com/davidfowl/wirelab/commit/5d97877cda608b54320433bb6120158576c0e47a) · [Metadata](runs/2026-12-26-batch6-4/manifest.json) · [Trials](runs/2026-12-26-batch6-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 58,155 | 51,498–61,956 | 13.4 | 3.31 | 56.7 | 153.5 | 5/7 | 7/7 |
| Rattle | 51,253 | 47,309–56,880 | 18.6 | 1.37 | 65.8 | 187.6 | 1/7 | 0/7 |
| Blood | 50,309 | 44,255–72,331 | 20.5 | 3.45 | 66.2 | 204.0 | 1/7 | 0/7 |
| Go | 49,775 | 45,778–57,592 | 29.6 | 14.09 | 69.4 | 257.1 | 0/7 | 0/7 |
| C# | 35,128 | 32,384–36,684 | 48.5 | 44.75 | 81.3 | 634.8 | 0/7 | 0/7 |
| Node | 35,065 | 29,303–37,419 | 36.1 | 67.30 | 83.9 | 363.2 | 0/7 | 0/7 |
| Kestrel | 24,622 | 22,230–26,472 | 76.6 | 69.62 | 112.5 | 977.8 | 0/7 | 0/7 |

## 2026-12-26-batch6-warm-1

Source [5d97877](https://github.com/davidfowl/wirelab/commit/5d97877cda608b54320433bb6120158576c0e47a) · [Metadata](runs/2026-12-26-batch6-warm-1/manifest.json) · [Trials](runs/2026-12-26-batch6-warm-1/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 21,303 | 20,859–64,665 | 16.7 | 1.37 | 43.7 | 98.0 | 4/7 | 1/7 |
| Blood | 20,877 | 19,367–21,425 | 18.3 | 3.34 | 44.5 | 113.6 | 2/7 | 0/7 |
| nginx | 20,161 | 19,807–48,215 | 16.2 | 3.34 | 47.0 | 84.9 | 1/7 | 6/7 |
| Node | 19,110 | 18,259–43,609 | 25.8 | 66.82 | 49.3 | 121.5 | 0/7 | 0/7 |
| C# | 16,594 | 11,709–17,193 | 115.4 | 91.40 | 51.8 | 139.8 | 0/7 | 0/7 |
| Go | 15,051 | 14,469–19,670 | 61.2 | 14.09 | 63.1 | 149.9 | 0/7 | 0/7 |
| Kestrel | 12,395 | 11,698–12,945 | 154.1 | 79.01 | 72.4 | 206.7 | 0/7 | 0/7 |

## 2026-12-26-batch6-warm-4

Source [5d97877](https://github.com/davidfowl/wirelab/commit/5d97877cda608b54320433bb6120158576c0e47a) · [Metadata](runs/2026-12-26-batch6-warm-4/manifest.json) · [Trials](runs/2026-12-26-batch6-warm-4/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nginx | 61,322 | 56,791–62,090 | 13.3 | 3.32 | 53.4 | 143.2 | 3/7 | 6/7 |
| Rattle | 59,481 | 56,485–60,550 | 17.5 | 1.36 | 58.7 | 155.1 | 1/7 | 1/7 |
| Blood | 59,154 | 55,407–66,216 | 18.5 | 3.46 | 57.5 | 163.1 | 3/7 | 0/7 |
| Go | 52,379 | 49,942–56,670 | 27.4 | 14.46 | 66.4 | 227.8 | 0/7 | 0/7 |
| Node | 44,868 | 41,364–45,348 | 22.3 | 69.09 | 76.1 | 233.9 | 0/7 | 0/7 |
| C# | 32,571 | 31,414–33,031 | 53.6 | 76.25 | 96.7 | 461.3 | 0/7 | 0/7 |
| Kestrel | 24,191 | 23,760–25,314 | 77.1 | 71.82 | 131.0 | 637.5 | 0/7 | 0/7 |

## 2026-12-27-before-split-1

Source [3918a5a](https://github.com/davidfowl/wirelab/commit/3918a5ad306141a38c8df9c0c2d706645ab06d88) · [Metadata](runs/2026-12-27-before-split-1/manifest.json) · [Trials](runs/2026-12-27-before-split-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 17,863 | 8,413–22,470 | 21.2 | 1.15 | 42.5 | 326.7 | 4/7 | 4/7 |
| Blood | 14,798 | 6,540–18,971 | 32.4 | 2.53 | 41.5 | 515.8 | 3/7 | 3/7 |
| C# | 4,186 | 2,993–5,274 | 297.6 | 41.50 | 125.5 | 1,991.0 | 0/7 | 0/7 |

The shared cgroup recorded 2 throttled periods across 340 quota periods and 9,532 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-before-split-4

Source [3918a5a](https://github.com/davidfowl/wirelab/commit/3918a5ad306141a38c8df9c0c2d706645ab06d88) · [Metadata](runs/2026-12-27-before-split-4/manifest.json) · [Trials](runs/2026-12-27-before-split-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 18,027 | 11,843–32,206 | 49.6 | 1.40 | 68.3 | 1,639.5 | 4/7 | 5/7 |
| Blood | 17,816 | 13,125–24,361 | 35.9 | 2.54 | 72.5 | 2,186.6 | 3/7 | 2/7 |
| C# | 9,772 | 3,225–14,055 | 144.6 | 40.60 | 162.7 | 3,272.4 | 0/7 | 0/7 |

The shared cgroup recorded 51 throttled periods across 244 quota periods and 3,090,445 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-after-split-4

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-after-split-4/manifest.json) · [Trials](runs/2026-12-27-after-split-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 32,794 | 9,417–59,202 | 21.8 | 2.52 | 56.5 | 606.4 | 3/7 | 3/7 |
| Rattle | 32,592 | 25,767–59,945 | 30.0 | 1.34 | 59.5 | 854.6 | 4/7 | 4/7 |
| C# | 17,050 | 5,044–29,515 | 88.0 | 39.75 | 122.0 | 1,824.3 | 0/7 | 0/7 |

The shared cgroup recorded 2 throttled periods across 166 quota periods and 79,146 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-after-split-1

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-after-split-1/manifest.json) · [Trials](runs/2026-12-27-after-split-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 18,706 | 6,251–21,853 | 20.6 | 1.15 | 41.9 | 227.5 | 3/7 | 5/7 |
| Blood | 17,906 | 10,224–22,879 | 30.1 | 2.52 | 41.5 | 334.8 | 4/7 | 2/7 |
| C# | 5,671 | 3,668–9,510 | 200.6 | 40.60 | 105.1 | 1,331.6 | 0/7 | 0/7 |

The shared cgroup recorded 0 throttled periods across 266 quota periods and 0 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-repeat-after-1

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-repeat-after-1/manifest.json) · [Trials](runs/2026-12-27-repeat-after-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 21,337 | 11,956–22,645 | 18.7 | 1.09 | 41.0 | 162.8 | 5/7 | 5/7 |
| Blood | 20,475 | 15,003–21,564 | 21.9 | 2.52 | 41.2 | 201.8 | 2/7 | 2/7 |
| C# | 6,120 | 3,888–16,126 | 182.6 | 40.45 | 94.2 | 941.8 | 0/7 | 0/7 |

The shared cgroup recorded 0 throttled periods across 224 quota periods and 0 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-repeat-after-4

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-repeat-after-4/manifest.json) · [Trials](runs/2026-12-27-repeat-after-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 37,577 | 32,246–47,720 | 22.1 | 2.52 | 60.4 | 734.5 | 4/7 | 4/7 |
| Rattle | 30,876 | 18,718–53,522 | 36.2 | 1.40 | 56.9 | 789.3 | 3/7 | 3/7 |
| C# | 16,311 | 12,081–21,818 | 85.1 | 39.48 | 130.7 | 1,575.1 | 0/7 | 0/7 |

The shared cgroup recorded 2 throttled periods across 121 quota periods and 132,168 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-repeat-before-4

Source [3918a5a](https://github.com/davidfowl/wirelab/commit/3918a5ad306141a38c8df9c0c2d706645ab06d88) · [Metadata](runs/2026-12-27-repeat-before-4/manifest.json) · [Trials](runs/2026-12-27-repeat-before-4/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 33,421 | 17,873–57,557 | 31.4 | 1.36 | 57.3 | 915.3 | 5/7 | 4/7 |
| Blood | 20,649 | 7,246–55,015 | 46.7 | 2.53 | 75.5 | 1,378.0 | 2/7 | 2/7 |
| C# | 16,126 | 11,288–23,551 | 88.7 | 40.17 | 129.7 | 1,538.3 | 0/7 | 1/7 |

The shared cgroup recorded 2 throttled periods across 139 quota periods and 152,582 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-repeat-before-1

Source [3918a5a](https://github.com/davidfowl/wirelab/commit/3918a5ad306141a38c8df9c0c2d706645ab06d88) · [Metadata](runs/2026-12-27-repeat-before-1/manifest.json) · [Trials](runs/2026-12-27-repeat-before-1/trials.csv) · 8,192 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 21,624 | 13,222–23,167 | 20.5 | 2.53 | 41.7 | 163.0 | 3/7 | 5/7 |
| Rattle | 20,927 | 18,822–25,438 | 18.6 | 1.12 | 41.5 | 162.3 | 4/7 | 2/7 |
| C# | 7,922 | 3,396–12,036 | 157.5 | 41.04 | 79.7 | 660.7 | 0/7 | 0/7 |

The shared cgroup recorded 0 throttled periods across 229 quota periods and 0 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-warm-split-4

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-warm-split-4/manifest.json) · [Trials](runs/2026-12-27-warm-split-4/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 33,768 | 21,077–41,781 | 25.2 | 2.53 | 59.8 | 839.1 | 1/3 | 1/3 |
| Rattle | 33,393 | 30,525–63,331 | 29.4 | 1.46 | 55.5 | 843.8 | 2/3 | 2/3 |
| C# | 25,549 | 23,732–30,704 | 49.9 | 59.93 | 70.5 | 1,213.2 | 0/3 | 0/3 |

The shared cgroup recorded 6 throttled periods across 805 quota periods and 208,080 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-warm-split-1

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-warm-split-1/manifest.json) · [Trials](runs/2026-12-27-warm-split-1/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 21,437 | 20,641–21,909 | 18.5 | 1.15 | 41.4 | 163.0 | 2/3 | 3/3 |
| Blood | 20,041 | 11,111–22,433 | 22.2 | 2.52 | 41.5 | 189.4 | 1/3 | 0/3 |
| C# | 9,036 | 8,969–12,921 | 109.2 | 59.15 | 62.6 | 575.6 | 0/3 | 0/3 |

The shared cgroup recorded 0 throttled periods across 1,607 quota periods and 0 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-short-split-1

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-short-split-1/manifest.json) · [Trials](runs/2026-12-27-short-split-1/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 20,815 | 15,269–21,168 | 21.2 | 2.53 | 41.9 | 205.7 | 3/3 | 2/3 |
| Rattle | 20,388 | 13,230–20,718 | 19.3 | 1.15 | 41.6 | 177.5 | 0/3 | 1/3 |
| C# | 8,153 | 7,234–8,633 | 168.8 | 59.06 | 69.9 | 719.9 | 0/3 | 0/3 |

The shared cgroup recorded 0 throttled periods across 265 quota periods and 0 µs of throttling during this run, including warmup and other processes.

## 2026-12-27-short-split-4

Source [ec7d5dc](https://github.com/davidfowl/wirelab/commit/ec7d5dc2e94b7fa33fbed0ce694e2ea5ef5a8445) · [Metadata](runs/2026-12-27-short-split-4/manifest.json) · [Trials](runs/2026-12-27-short-split-4/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 32,595 | 31,825–36,731 | 27.3 | 2.52 | 59.7 | 936.4 | 2/3 | 2/3 |
| Rattle | 28,215 | 17,352–35,421 | 37.4 | 1.41 | 72.6 | 1,125.2 | 1/3 | 1/3 |
| C# | 16,699 | 14,485–18,637 | 92.3 | 41.35 | 117.3 | 2,004.4 | 0/3 | 0/3 |

The shared cgroup recorded 2 throttled periods across 161 quota periods and 164,397 µs of throttling during this run, including warmup and other processes.

## 323-before-1

Source [839dbb4](https://github.com/davidfowl/wirelab/commit/839dbb4708e4e7f44d906d0058ec052f6e4b21e1) · [Metadata](runs/323-before-1/manifest.json) · [Trials](runs/323-before-1/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 26,409 | 26,354–30,804 | 16.3 | 2.76 | 30.7 | 131.8 | 2/3 | 1/3 |
| Rattle | 25,934 | 24,139–26,861 | 14.9 | 1.20 | 33.8 | 131.1 | 1/3 | 2/3 |
| C# | 24,172 | 14,706–26,147 | 17.2 | 60.27 | 26.4 | 194.7 | 0/3 | 0/3 |

The shared cgroup recorded 67 throttled periods across 934 quota periods and 3,524,324 µs of throttling during this run, including warmup and other processes.

## 323-before-4

Source [839dbb4](https://github.com/davidfowl/wirelab/commit/839dbb4708e4e7f44d906d0058ec052f6e4b21e1) · [Metadata](runs/323-before-4/manifest.json) · [Trials](runs/323-before-4/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C# | 49,639 | 45,257–63,766 | 15.9 | 60.74 | 60.3 | 288.8 | 2/3 | 1/3 |
| Blood | 45,378 | 28,179–58,113 | 14.5 | 2.76 | 56.4 | 360.9 | 1/3 | 2/3 |
| Rattle | 31,019 | 24,850–48,473 | 20.4 | 1.51 | 59.7 | 450.6 | 0/3 | 0/3 |

The shared cgroup recorded 231 throttled periods across 547 quota periods and 13,182,447 µs of throttling during this run, including warmup and other processes.

## 323-after-4

Source [5b24ae3](https://github.com/davidfowl/wirelab/commit/5b24ae3bbfd59adcd1111a527443cf6de9184432) · [Metadata](runs/323-after-4/manifest.json) · [Trials](runs/323-after-4/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 54,102 | 50,129–69,892 | 16.0 | 2.73 | 56.1 | 257.0 | 2/3 | 2/3 |
| Rattle | 48,696 | 42,993–49,474 | 20.1 | 1.52 | 55.0 | 281.9 | 0/3 | 0/3 |
| C# | 19,699 | 18,662–63,254 | 68.6 | 61.50 | 53.8 | 476.6 | 1/3 | 1/3 |

The shared cgroup recorded 9 throttled periods across 542 quota periods and 132,836 µs of throttling during this run, including warmup and other processes.

## 323-after-1

Source [5b24ae3](https://github.com/davidfowl/wirelab/commit/5b24ae3bbfd59adcd1111a527443cf6de9184432) · [Metadata](runs/323-after-1/manifest.json) · [Trials](runs/323-after-1/trials.csv) · 32,768 measured GETs per trial

| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rattle | 25,958 | 22,595–26,327 | 15.2 | 1.21 | 38.5 | 125.1 | 2/3 | 0/3 |
| Blood | 24,378 | 23,512–26,715 | 18.1 | 2.73 | 39.6 | 121.7 | 1/3 | 3/3 |
| C# | 24,005 | 22,746–24,747 | 19.5 | 60.02 | 37.1 | 185.6 | 0/3 | 0/3 |

The shared cgroup recorded 0 throttled periods across 894 quota periods and 0 µs of throttling during this run, including warmup and other processes.
