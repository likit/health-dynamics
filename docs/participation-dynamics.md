# Participation Dynamics

This note documents the cohort logic used by the dashboard to distinguish crude annual prevalence from paired longitudinal change.

## Cohort Definitions

For a selected consecutive year pair:

- `previous_ids` are participants observed in the previous year
- `current_ids` are participants observed in the current year
- `returners` are `previous_ids ∩ current_ids`
- `new participants` are `current_ids - previous_ids`
- `non-returners` are `previous_ids - current_ids`

The dashboard uses the same participant identifier and checkup-year fields already present in the app database.

## Valid Interpretation

The dashboard separates three comparisons:

- Cross-sectional change: current-year overall percentage minus previous-year overall percentage
- Paired returner change: current-year percentage among returners minus previous-year percentage among the same returners
- Difference between crude and paired estimates: cross-sectional change minus paired returner change

All percentage comparisons are shown in percentage points.

The participant-composition difference is not causal. It indicates that the crude annual change and the paired returner change differ because the participant population changed between years.

## Denominator Rules

The dashboard shows the cohort size, the available-result count, and the missing-result count for each comparison group.

- Cross-sectional comparisons use all participants in the selected year, while percentages are calculated from available results only
- Paired comparisons use only returners, while percentages are calculated from available results only
- Non-returners are shown only for their last observed year
- New participants are shown only in the current year

This prevents the dashboard from mixing annual prevalence with longitudinal movement.

## Guardrails

- Do not label the whole organization as improving or worsening from crude annual percentages alone
- Use improving or worsening only for paired longitudinal changes or existing trajectory logic
- Do not infer why non-returners were absent after their last observed check-up
- Suppress very small cells using the configured minimum cell size
- Flag low return rates and very small returner cohorts as caution conditions

## Technical Note

The reusable cohort-classification logic lives in `analytics/participation.py`.

Future modules such as the Probabilistic Health State Network and Health Archetype Engine can consume:

- cohort sets and counts
- participation rates
- per-indicator cross-sectional and paired-returner comparisons
- caution flags for low return rates and missing results

The dashboard currently consumes these outputs directly for its Participation Dynamics section and drill-down page.
