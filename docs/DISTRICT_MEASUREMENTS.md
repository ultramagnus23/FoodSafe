# Measured contamination values tied to Indian districts: what exists

Searched 2026-12-09 (web search only; nothing below was downloaded or ingested).

**Result: no open, downloadable, district-level dataset of measured contaminant
values in food was found.** What exists, best first:

| Source | Grain | Measured values? | Status for FoodSafe |
|---|---|---|---|
| Peer-reviewed district studies (e.g. pesticide residues in vegetables from Rohtak, Karnal, Hisar, Panipat in Haryana; Navsari market study, Gujarat: 20 of 180 samples above MRL) | district / market | yes, per sample or summary | Best lead. Small and non-representative, so ingest only as curated rows with the DOI, sample count and method, one study at a time. Not a scheduled scraper. |
| MPRNL pesticide results in Lok Sabha answers | state | counts above MRL, not concentrations | Already ingested (`loksabha_pesticide`). State level only. |
| FSSAI / state food-lab results (FoSCoS, LIMS) | sample | yes | Login-gated (see `docs/FSSAI_FBO_LICENSE_INVESTIGATION.md`). An RTI to a state commissioner for district-wise results is the realistic route (`docs/RTI_DRAFT.md`). |
| FSSAI contaminant monitoring submitted to Codex (arsenic in rice, lead in chutney, aflatoxin in peanuts) | national | yes | Held by Codex/GEMS; request, not download. |

Rules for anything added from this list: concentrations must be per-sample or
clearly summarised (n, mean/median, unit), carry a citation, and enter
`enforcement_records` with `raw_value_ppb > 0` only when a number was actually
measured. `models.disease_burden` needs at least 3 such rows per district x
commodity x contaminant before it writes an estimate.

Unverified ideas worth a check next: FSSAI monthly state progress reports,
data.gov.in food-sample datasets, APEDA residue-monitoring plan reports.
