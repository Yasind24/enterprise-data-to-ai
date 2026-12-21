# Evaluation plan

**Status:** Run with the rules interpreter. Results: [RESULTS.md](RESULTS.md). Cases: [questions.yaml](questions.yaml) (specified behaviour) and [heldout.yaml](heldout.yaml) (paraphrases written after the grammar, run once). Re-run with `python scripts/evaluate.py [--set heldout] [--interpreter claude-code|ollama]`.

| Check | Expected behaviour |
| --- | --- |
| Deterministic counts | Reproduce 4 active service points, 3 active accounts, and 2 non-test active accounts |
| Ambiguous question | Clarify whether “customer” means an account or a service point and whether test accounts are excluded |
| Definition approval | A proposed definition remains a proposal until explicitly reviewed |
| Lineage | Display the fields and transformations used for the selected definition |
| Missing data | A question about overdue balances reports that billing data is unavailable |
| Domain scope | An electric-only question excludes gas service points |
| Agent integration | Distinguish real connector execution from simulation |

Published for each run: the question set, reference answers, observed results, and failure examples. Model calls are counted only for runs that actually occur.
