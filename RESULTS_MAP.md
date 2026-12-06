# Results and data map

Supporting evidence for **Burn-Backed Standing for Decentralized Social Media: Permanent Creation Charges and Revocable Hosting**.

## Chapter-to-file map

| Chapter item | Supporting files and lookup |
|---|---|
| Protocol and Table 1 arguments | `social_protocol/model.py`, `social_protocol/model_v0_4.py`, `social_protocol/support_signals.py`, `social_protocol/market.py`; inspect the specified accounting/control operations. The manuscript's proof sketches are not machine-checked proofs. |
| Table 2 settings | `configs/reference_v0_4.json`, `configs/study.json`, and `provenance/launch_provenance.json` (`parameters`, `manifest`, and context arrays). |
| Table 3 and Figure 4 | `data/ranking/`, `social_protocol/followup_ranking.py`, `results/analysis.json` (`ranking_summaries`, `ranking_contrasts`), `figures/Figure4.svg`. Table 3 is confirmation context `r013`: budget 160, equal wealth, fresh identities, chosen slots. Original `legacy` is the chapter's baseline attack pool; `expanded` is the expanded pool. |
| Table 4 and Figure 5 | `data/lifecycle/`, `social_protocol/followup_resources.py` (`lifecycle_case`), `results/analysis.json` (`lifecycle_summaries`, `lifecycle_contrasts`), `figures/Figure5.svg`. Table 4 uses confirmation contexts `l018`-`l023`: budget 160, one slot, three operations, two admission rules. |
| Lifecycle expenditure and cost per creation, Section 5.2 | `descriptive_checks.py`, `results/descriptive_checks.json` (`lifecycle_costs`), computed from `data/lifecycle/confirmation.jsonl`. Costs are each run's `spent / created`, averaged across 30 runs. They are descriptive costs under the fixed funding schedule, not optimized attack prices. |
| Table 5 and Figure 6 | `data/hosting/`, `social_protocol/followup_hosting.py`, `results/analysis.json` (`hosting_summaries`, `hosting_contrasts`), `figures/Figure6.svg`. Table 5 uses confirmation `h022`, `h046`, `h070`: support probability 7/10, multiplier 1, backup on, no loss, platform share 1/4, reference costs/planning. |
| Low-demand hosting qualification, Section 5.3 | `results/descriptive_checks.json` (`low_demand_hosting`) and raw hosting confirmation rows. At probability 1/10, backup on and no loss, all responses give zero availability when offline support stops; when it continues, the three-block response gives mean 11/36, displayed as 0.31. Individual runs have availability 5/16 or 5/24. |
| Repeated Table 5 availability fractions | `results/descriptive_checks.json` (`table5_repeated_availability`). All 30 confirmation runs in each reference condition give 47/48, 15/48 (=5/16), or 0 for the respective response rules. This checks sampled outcomes, not general determinism across other settings. |

`python -B analyze.py --output reanalysis` reproduces the six original arrays
and three plots. `python -B descriptive_checks.py` reproduces the descriptive statistics and concise
Table 3 lookup without installing numerical/plotting dependencies.

## Data dictionary and analysis conventions

- Raw `.jsonl` files contain one JSON object per physical execution. `context`
  refers to a context array in `provenance/launch_provenance.json`; `seed`
  identifies the run. The file name identifies the cohort.
- Ranking rows contain the executed strategy, policy/pool `labels`, per-policy
  `outcomes`, support histories, vectors and expenditure. A physical row can
  supply several reported policy labels. `data/ranking/selection.sealed.json` records the
  864 calibration-only choices; `data/ranking/selection.seal.json` records the digest.
- Lifecycle rows include `created`, `spent`, `remaining`, `burn`, `fees`,
  permanent/admission units, and a 24-block `trace`. `post_transfer` means NFT
  transfer, `tombstone` means tombstoning, and `did_transfer` means DID transfer.
  `reset_comparator: false` denotes permanent admission.
- Hosting rows include `availability`, `offline_income`, `provider_net`, owner
  accounts, recoverability and a 48-block `trace`. Exact rational values may be
  strings such as `47/48`; parse them as fractions rather than decimal strings.
  `provider_net` is provider net operating income. Response 0 means never.
- Summary records use `key` to identify cohort/context/policy/pool as applicable;
  `metrics` contain `mean`, `low`, `high`, `n`. Intervals are 95% percentile
  intervals from 2,000 resamples of whole runs. Paired contrasts resample
  differences between runs with the same seed. No multiplicity adjustment is
  applied. See `METHODS.md` for the completed experimental design.

The 12-module source set is the recursive local import closure of
`social_protocol/followup_ranking.py`, `social_protocol/followup_resources.py`, and `social_protocol/followup_hosting.py`, plus
the Python package initializer. The experiment modules import shared helpers from `social_protocol/pilot.py`.
