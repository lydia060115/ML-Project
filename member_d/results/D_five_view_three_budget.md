# Five Test views at three budget levels

Paired by candidate key: the same rows, the same replay rule, the only difference being whether `courier_open_orders` is an input. Coverage is over known-late orders, precision over alerts with a known outcome.

| View | K | with coverage | without coverage | gap | net hits | with alerts | without alerts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| clean | 5 | 77.30% (6,315) | 72.47% (5,921) | +4.82 pp | +394 | 112,343 | 111,819 |
| clean | 10 | 93.04% (7,601) | 90.99% (7,434) | +2.04 pp | +167 | 176,302 | 177,261 |
| clean | 20 | 99.63% (8,140) | 99.27% (8,110) | +0.37 pp | +30 | 248,753 | 251,458 |
| noise only | 5 | 76.44% (6,245) | 72.29% (5,906) | +4.15 pp | +339 | 112,386 | 111,865 |
| noise only | 10 | 92.99% (7,597) | 90.99% (7,434) | +2.00 pp | +163 | 176,268 | 177,255 |
| noise only | 20 | 99.61% (8,138) | 99.25% (8,109) | +0.35 pp | +29 | 248,600 | 251,490 |
| missing only | 5 | 76.73% (6,269) | 72.46% (5,920) | +4.27 pp | +349 | 112,956 | 112,825 |
| missing only | 10 | 93.02% (7,600) | 91.13% (7,445) | +1.90 pp | +155 | 176,584 | 178,048 |
| missing only | 20 | 99.53% (8,132) | 99.28% (8,111) | +0.26 pp | +21 | 247,339 | 251,688 |
| outage only | 5 | 77.15% (6,303) | 72.44% (5,918) | +4.71 pp | +385 | 112,368 | 111,913 |
| outage only | 10 | 93.00% (7,598) | 90.95% (7,431) | +2.04 pp | +167 | 176,259 | 177,296 |
| outage only | 20 | 99.63% (8,140) | 99.25% (8,109) | +0.38 pp | +31 | 248,650 | 251,477 |
| mixed | 5 | 76.12% (6,219) | 72.09% (5,890) | +4.03 pp | +329 | 113,077 | 112,844 |
| mixed | 10 | 92.40% (7,549) | 91.24% (7,454) | +1.16 pp | +95 | 176,514 | 178,173 |
| mixed | 20 | 99.40% (8,121) | 99.27% (8,110) | +0.13 pp | +11 | 247,407 | 251,692 |

The gap narrows as the budget widens. At K=5 the with-load arm finds 329-394 more late orders (+4.03 to +4.82 pp); at K=10 it is 95-167 (+1.16 to +2.04 pp); at K=20 both arms sit at 99.2-99.6 % and only 11-31 orders separate them, because twenty slots per round nearly cover every late order regardless of ranking. The mixed view gives the smallest gain at every budget - +4.03, +1.16 and +0.13 pp - which is what a feed that is noisy, incomplete and interrupted at once should do.
