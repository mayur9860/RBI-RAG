# Seed corpus

These eight files are **offline fixtures**: RBI-format circulars written to mirror the
structure, numbering, tabular layout, cross-references and supersession language of real
RBI Master Circulars / Master Directions. They exist so the system (and the test-suite and
the evaluation harness) is reproducible in an offline environment with no network access, and so the
amendment case-study always has a working chain:

| File | Role |
|---|---|
| `kyc_2016.txt` | Base document (KYC Master Direction, para 6 = periodic updation) |
| `kyc_amendment_2026.txt` | **Amends** para 6 of the above (`in supersession of ...`) — drives the stale-data case study |
| `digital_lending.txt` | Cooling-off period, LSP fees, data privacy |
| `stressed_assets.txt` | SMA classification table, resolution timelines |
| `customer_service.txt` | Compensation table for failed transactions |
| `credit_debit_cards.txt` | Card closure penalty, activation OTP |
| `priority_sector.txt` | PSL targets table |
| `cyber_security.txt` | Incident reporting timeline, CISO requirements |

**They are not a substitute for the primary source.** To index the genuine documents, run:

```bash
python -m clausetrack.ingest.rbi_scraper --category master-circulars --limit 40 --out fixtures/raw
python -m clausetrack.ingest.reindex --path fixtures/raw
```

which downloads the real circulars from rbi.org.in into `fixtures/raw/` (git-ignored) and
indexes them exactly the same way.
