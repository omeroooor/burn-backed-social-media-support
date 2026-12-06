# Supporting code and data

## Chapter

**Burn-Backed Standing for Decentralized Social Media: Permanent Creation Charges and Revocable Hosting**

The package contains the executed model code, experimental settings, saved
observations, selected attack strategies, statistical analyses and experimental
figures for the chapter's ranking, lifecycle and hosting studies.

## Reproduction

Open a terminal in the extracted package directory. With Python 3.10 or later:

```text
python -B verify.py
python -B descriptive_checks.py
```

These commands use the Python standard library. The integrity check validates
the package inventory, recorded source and data hashes, raw record counts,
calibration digest and sealed selection digest. It also checks consistency of
the original launch fingerprint retained in the selection and package metadata.
The fingerprint identifies the historical launch record; that record's full
contents are not authenticated by this package's checks. The manifest records
file integrity and is not a cryptographic signature.

The descriptive check reproduces lifecycle expenditure and cost per creation,
capacity bounds, low-demand hosting availability, repeated Table 5 fractions,
and the Table 3 comparison from the saved observations and summaries.

To reproduce the statistical summaries, paired contrasts and plots:

```text
python -m pip install -r requirements.txt
python -B analyze.py --output reanalysis
```

Python 3.10 and the recorded dependency versions provide exact numerical
reproduction. The output directory must be new. The analysis checks all raw
rows, calibration-only attack selections and paired inventories, and applies
2,000 whole-run bootstrap resamples. All six summary/contrast arrays are
compared with the saved results before outputs are written. Reproduction uses
saved observations rather than launching new simulations.

## Contents

| Package-relative location | Contents |
|---|---|
| `METHODS.md` | Completed experimental design, settings and analysis methods. |
| `RESULTS_MAP.md` | Connections between chapter results, source modules and data. |
| `social_protocol/` | Twelve model/experiment modules and shared calculation helpers. |
| `configs/` | Executed protocol and study configuration files. |
| `data/ranking/` | Calibration and both holdout cohorts, sealed selections and their digest. |
| `data/lifecycle/`, `data/hosting/` | Both holdout cohorts, with per-block trajectories. |
| `results/analysis.json` | Six summary/contrast arrays, including 3,204 paired contrasts. |
| `results/descriptive_checks.json` | Descriptive statistics and result checks. |
| `figures/Figure4.svg`, `figures/Figure5.svg`, `figures/Figure6.svg` | The chapter's experimental plots. |
| `provenance/launch_provenance.json` | Executed context catalog, parameters, seeds and source hashes for the included studies. |
| `provenance/analysis_provenance.json` | Recorded analysis environment and input-data hashes. |
| `analyze.py`, `descriptive_checks.py`, `verify.py` | Statistical analysis, descriptive calculations and integrity checks. |
| `requirements.txt`, `MANIFEST.json` | Analysis dependency versions and package file inventory. |

The data contain 8,448 ranking calibration executions and 18,200 physical
holdout executions: 11,600 ranking, 1,800 lifecycle and 4,800 hosting. Shared
ranking policy labels account for the chapter's 49,800 reported holdout records.
Evaluation and confirmation cohorts are kept separate.

The source modules contain the complete local import set of the three experiment
implementations. Shared modules provide the model, workloads and serialization
helpers used by those experiments. Package reproduction covers analysis of the included saved data.
Coin amounts and operating costs are synthetic experimental quantities.
