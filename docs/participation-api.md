# Participation Analytics API

Read-only canonical JSON endpoint for participation-aware analysis.

## Endpoint

`GET /api/analytics/participation`

## Query Parameters

- `previous_year` required integer
- `current_year` required integer
- `indicator` required indicator code such as `BMI`
- `department` optional organizational filter
- `lang` optional `en` or `th`

## Example

```bash
curl "http://127.0.0.1:5000/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&department=Ops&lang=en"
```

## Example Response

```json
{
  "schema_version": "1.0",
  "previous_year": 2025,
  "current_year": 2026,
  "indicator": "BMI",
  "applied_filters": {
    "department": "Ops"
  },
  "cohort_counts": {
    "previous_year_participants": 3,
    "current_year_participants": 3,
    "returners": 2,
    "new_participants": 1,
    "non_returners": 1,
    "return_rate": 66.67
  },
  "cross_sectional_change_percentage_points": -50.0,
  "paired_returner_change_percentage_points": -50.0,
  "difference_between_crude_and_paired_estimates_percentage_points": 0.0,
  "suppression_flags": {
    "previous_year_overall_summary": false,
    "current_year_overall_summary": false
  },
  "caution_flags": [
    "Do not infer why non-returners were absent after their last observed check-up."
  ],
  "deterministic_interpretation": "Observed BMI prevalence decreased ..."
}
```

Suppressed values are returned as `null` and will not expose row-level records or participant identifiers.
