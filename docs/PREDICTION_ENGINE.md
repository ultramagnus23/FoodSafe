# Disease prediction engine: design

Written 2026-12-12, updated 2026-12-13. Status of each part is stated where it is described. The engine
is a risk-assessment chain, not a trained model, and this page says why.

## What it predicts

"Prediction" here means a scenario with an interval: given a contamination level, a diet
and a susceptible share of the population, how many cases of one disease a year does the
published dose-response imply, and how sure is that. It does not forecast outbreaks and it
does not count illness that has happened. The first disease is liver cancer from aflatoxin
(`docs/RESEARCH_PLAN.md`, RQ3), because it is the one with a published, regulator-grade
dose-response and an independent benchmark to check against.

## Data it needs

| Input | Source | State |
|---|---|---|
| Contamination by food (µg/kg, a distribution) | Literature review (RQ3); RASFF measured values as an export-biased upper bound | RASFF in the database; the review is to do |
| Intake by food and state (g/day) | HCES 2022-23 (state), ICMR-NIN (national adult) | National ICMR rows loaded for 10 foods; HCES not loaded |
| Body weight | ICMR-NIN reference adult | Loaded (60 kg) |
| Susceptibility (hepatitis B carrier share) | Published meta-analysis, range 2.4% to 3.7% | In `models/rasff_burden.py`; state values not loaded |
| Potency | JECFA 2016 (EFSA 2020), central and upper | In `models/burden_engine.py` |
| Population | UN WPP 2024 (national); Census/projections (state) | National only |
| Observed liver-cancer cases by state | ICMR-NCRP registry reports or GBD | **Not loaded: needed for the plausibility bound** |

## Model

Quantitative risk assessment (Codex four steps), with Monte Carlo over the inputs:

    exposure  = sum over foods of  concentration x intake / body weight
    incidence = exposure x sum over groups of  potency_g x share_g
    cases     = incidence x population / 100,000

A trained model would be the wrong tool today: there is no public table that pairs
contamination and illness in the same place, so there is nothing to fit and nothing honest to
train on. A learned layer only becomes possible once such pairs exist (RQ5 lists what would
have to be published). Until then the model is the published dose-response, and the work is in
the inputs and the checks.

## Pieces and status

| Piece | File | Status |
|---|---|---|
| Arithmetic, margin of exposure, Monte Carlo | `models/burden_engine.py` | Built; reproduces Liu & Wu (2010) |
| Scenarios from measured RASFF results | `models/rasff_burden.py` | Built; stored in `rasff_burden_estimates` |
| Input to result over HTTP | `GET /v1/disease/estimate`, `GET /v1/disease/rasff-burden` | Built (this change) |
| **State layer, plausibility bound, consistency check, sensitivity** | `models/burden_state.py` | **Built (this change)** |
| **Occurrence layer: state forecast with calibrated intervals** | `models/state_forecast.py` | **Built (2026-12-13), fitted to real data, scored on earlier years** |
| State inputs (HCES intake, state carrier share, occurrence review) | to load | Next |
| Limit scenarios (cap at India, EU, Codex limit) | `models/burden_state.py` extension | Next |
| Variance-based (Sobol) sensitivity | extension of `sensitivity()` | Later |
| DALYs from cases (FERG weights) | new | Later |


## Occurrence layer (built 2026-12-13)

The dose-response layer needs "how contaminated is the food". The only real, state-by-year, pass/fail
record is the Lok Sabha sampling series (`state_sampling_annual`, 539 rows, 2013-14 to 2025-26). The
occurrence layer forecasts it.

**Question.** For each state, what share of sampled food will be found non-conforming next fiscal year?

**Model.** Last year's state rate pulled toward last year's national rate (`m` = prior strength), then a
Beta-Binomial spread (`kappa`) for how much a state's rate moves between years. Both are chosen by
maximum likelihood on earlier years only. A plain binomial interval would be wrong because it treats last
year's noisy rate as the truth.

**How it is tested.**

1. Hand-worked arithmetic (`tests/test_state_forecast.py`): shrinkage endpoints, binomial interval against a
   table, parameter choice on constructed data, no use of the target year, refusal when history is missing.
2. Simulation (same file, synthetic and labelled so): the calibration check flags an over-confident
   interval and recognises a calibrated one.
3. Real data (`tests/test_state_forecast_real.py`, `data/state_sampling_snapshot.json`): rolling-origin
   calibration. Each year from 2021-22 to 2025-26 is predicted from parameters fitted on earlier years
   only, then compared with the Parliament figure. The thresholds were set before the first run.

**Result on real data (149 state-years scored).**

| Interval | Nominal | Outcome inside | 95% interval on that share | Mean width (rate) |
|---|---|---|---|---|
| Fitted model | 80% | 85% | 79% to 90% | 0.18 |
| Fitted model | 50% | 60% | 52% to 68% | 0.10 |
| Plain binomial | 80% | 11% | 7% to 18% | 0.02 |

The fitted intervals are slightly conservative (they hold the outcome a little more often than claimed) and
wide: about 18 points across at 80%. The point forecast sits close to each state's last observed rate, which
agrees with `docs/BACKTEST_SAMPLING.md`: nothing beat persistence. What this layer adds is an honest
interval, not a sharper guess.

**What it is not.** A forecast of inspector-sampled non-conformity. It is not illness, not contamination of
food as eaten, and a state's rate partly reflects how it enforces. It enters the dose-response layer only
once a state-level concentration source exists, and then as a prior on occurrence, never as a dose.

**Where the data is synthetic.** Nowhere in the product. The three simulation tests build artificial counts
to check the arithmetic and the calibration code; they are labelled as such and assert nothing about India.

## How the dose-response layer is tested

1. **Replication.** From Liu & Wu's inputs the engine returns their published incidences
   exactly (`tests/test_burden_engine.py`).
2. **Hand-checked arithmetic.** `tests/test_burden_state.py` uses inputs small enough to work
   out on paper and asserts the exposure, incidence, cases and margin of exposure.
3. **Plausibility bound.** Attributable cases must stay below the observed total in each
   state. A violation is reported as a failure of the inputs or the model, never hidden
   (`plausibility()`; unit-tested for ok, upper-bound and median violations).
4. **External consistency.** The national total against Liu & Wu's range and WHO's 2021 global
   aflatoxin total (`consistency()`).
5. **Sensitivity.** Halving each input's spread in turn and reporting how much the 95%
   interval narrows, with a fixed seed so the differences are the input's, not noise.
6. **Refusals.** Missing, negative or mismatched inputs raise; a state with no inputs is
   skipped, not filled in.
7. **Route tests.** The open endpoints are tested for the engine formula, for bad input and
   for the empty case.

## What is not claimed

No number from this engine is a count of illness in India. The RASFF scenarios are biased
high (consignments flagged by EU authorities). The state layer has no real state inputs
yet, so it produces nothing for any state until they are loaded.
