# Does adding a late-probability model improve B4?

**Keep B4 as the group’s main pickup-alert model.** Adding a small weight on C changes which borderline orders receive an alert. The gain depends on the validation window and the type of missing data.

### How we tested it

For each region and half-hour, rank B4’s predicted ETA overrun and C’s late probability in the full candidate pool. Combine their percentile ranks and run A’s original deduplication and backfill policy. We tested 11 weights on two chronological Shanghai windows. The endpoint checks recovered the original B4 and C alert sequences.

### What happened

- The strongest interior candidate put 90% weight on B4. In the first validation window it missed five more late orders than B4 under Mixed input. In the second it identified six more. None of the nine interior weights passed the predeclared worst-case rule.
- On the retrospective Mixed test at K=10 the frozen blend identified **7,768 of 8,170** late orders (95.080%). B4 identified **7,758** (94.957%). The blend added 30 hits, lost 20 and issued 34 fewer alerts. The paired coverage difference was **+0.122 pp**, 95% interval **[−0.032, +0.294]**.
- Under random missingness the blend lost eight hits relative to B4. In the Mixed view at K=5 it lost three. At K=10 the number of alerts at least 60 minutes early also fell by seven. Full-view scoring took roughly 2.5× as long as B4.
- The blend beat weighted C by 117 hits on Mixed at K=10, while sending 9,073 more alerts. All five views reuse the same orders. A previous project evaluation used this test period.

### Figures for a three-slide explanation

1. **Method and decision rule** — use `figures/01_architecture.png` and `figures/06_alpha.png`.
2. **Retrospective result and uncertainty** — use `figures/07_paired_gain.png` with the 30 gained / 20 lost comparison.
3. **Where the changes occurred** — use `figures/08_overlap.png`. Among 30 added hits, 29 orders appeared at ranks 8–12 in a competitive Hybrid queue. These are historically identified orders; prevention of actual late pickups would require an intervention study.
