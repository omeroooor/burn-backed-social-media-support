# Experimental methods

## Chapter

**Burn-Backed Standing for Decentralized Social Media: Permanent Creation Charges and Revocable Hosting**

The study evaluated ranking attacks, permanent creation charges and revocable
hosting using an exact-integer/rational reference model. The executed settings
and complete context catalogs are recorded in `provenance/launch_provenance.json`;
configuration files are in `configs/`.

## Cohorts and attack selection

Ranking calibration used seeds 24001-24004. Evaluation used seeds 25001-25020;
confirmation used seeds 23001-23030. The cohorts were disjoint. Each ranking
context/policy/pool selected the attack with highest calibration mean exposure,
then lowest mean expenditure, then its deterministic identifier. The 864 choices
were sealed before the holdout executions. Selection records and digests are
in `data/ranking/`. The analysis reconstructs the choices from calibration data.

## Ranking

The 24 contexts crossed budgets 80/160, equal/heavy-tailed legitimate wealth,
fresh/cheap-unused/cheap-used identity availability, and unit/chosen slots.
Legitimate wealth totaled 1,800. Six legitimate posts and twelve supporters
followed paired support schedules. The study scored eighteen policies using
burn, breadth, qualifying breadth, standing-weighted support, slots and mixtures.
The baseline pool contained twelve strategies; the expanded pool contained 88
candidates including two policy-targeted greedy templates. Ranking allocated
three positions with fractional attention at ties. Separate analyses compared
reselected attacks and fixed actions under different scoring policies.

## Lifecycle

The 36 conditions crossed budgets 80/160, slot charges 1/2/4, NFT transfer,
tombstoning or DID transfer, and permanent/resettable admission. Each 24-block
run began with a 40-RP creator and offered creation with probability 4/5 per
block. A two-RP refresh was attempted every five blocks. Both arms used this
fixed funding schedule and paid actual burn, transaction and internal-funding
fees. The reset comparator used a separate effective-admission counter while
preserving immutable creation records. Offered attempts were paired across arms.

Cost per creation was calculated within each run as expenditure divided by
accepted creations, then averaged over the thirty confirmation runs.
`descriptive_checks.py` reproduces these quantities and unused funds. These
costs describe the executed policy, including setup and maintenance overhead.

## Hosting

The 96 conditions included 72 combinations of owner response after one/three
unavailable blocks or never, support probabilities 1/10, 3/10 or 7/10, offline
support multipliers 0/1, backup off/on, and first-provider loss absent/present.
Runs lasted 48 blocks. Twenty-four sensitivity conditions varied platform
share, provider costs or provider decision horizon at fixed reference contexts.
The reference platform share was 1/4 and the provider decision horizon twelve
blocks. Both serving and withholding were evaluated over the same horizon.

Providers compared serving, withholding and exit under stationary expected
demand and the fixed owner-response rule, with immediate liquidity checks.
Owner observation was perfect; exclusion followed the specified unavailable
block threshold. Recovery used the initial upload, retained copies or backup.
Per-block service, payments and account trajectories are in `data/hosting/`.
Availability used hash-verified content. Costs were hypothetical coin units.

## Statistical analysis and verification

The analysis reported cohort-specific means and 95% percentile intervals from
2,000 bootstrap resamples of whole runs. Paired contrasts used seed-matched
run differences. No multiplicity adjustment was applied. Identical sampled
values produced zero-width intervals. Context catalogs, row inventories,
budget identities, support histories, paired schedules and raw file hashes
were checked. `analyze.py` reproduces the six summary/contrast arrays and
three plots. `descriptive_checks.py` reproduces the chapter's descriptive
comparisons. Numerical arrays match `results/analysis.json` exactly under the
recorded analysis environment in `provenance/analysis_provenance.json`.
