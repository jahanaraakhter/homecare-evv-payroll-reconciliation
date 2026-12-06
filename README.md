# Home Care EVV and Payroll Reconciliation Tools

Command-line tools for home care agencies to reconcile four records that
should agree but often do not: the caregiver schedule, electronic visit
verification (EVV) records, timesheets and payroll. The tools flag
discrepancies for a person to review, collect them into one work queue, and
keep a consistent log of the adjustments made in response.

The tools read and write plain CSV files, so they can be used with exports
from whatever scheduling, EVV and payroll systems an agency already has. They
are written in Python using only the standard library.

Author: Jahanara Akther

## The tools

| # | Script | What it does |
| --- | --- | --- |
| 1 | `tools/validate_inputs.py` | Checks input files for required columns, invalid dates and hours, end times before start times, and duplicate keys. |
| 2 | `tools/match_visits.py` | Matches scheduled visits to EVV records and labels each as matched, missed or unscheduled. |
| 3 | `tools/compare_evv_timesheet.py` | Compares EVV-verified hours to timesheet hours per caregiver per day, with a tolerance. |
| 4 | `tools/compare_timesheet_payroll.py` | Compares timesheet hours to payroll paid hours per pay period. |
| 5 | `tools/detect_overlaps.py` | Finds overlapping visits for the same caregiver in EVV records or in the schedule. |
| 6 | `tools/check_visit_timing.py` | Flags late clock-ins, early clock-outs, short visits and missing clock-outs against the schedule. |
| 7 | `tools/check_weekly_overtime.py` | Totals verified hours per caregiver per week and flags weeks over 40 hours. |
| 8 | `tools/build_discrepancy_queue.py` | Runs all checks and writes one consolidated discrepancy queue (CSV) with severity and reason codes. |
| 9 | `tools/adjustment_log.py` | Appends and lists documented adjustments (who, when, reason code, before and after) in a CSV log. |
| 10 | `tools/summary_report.py` | Reports reconciliation rates and discrepancy counts as Markdown or JSON. |

`tools/common.py` is a shared helper module (CSV reading, row checks, output
writing) and is not a tool.

## Requirements

Python 3.9 or later. No third-party packages are needed.

## Quick start

Run the commands from the repository root. They work in PowerShell, Command
Prompt and POSIX shells. The sample data is already included; regenerating it
is optional and produces identical files.

```
python generate_sample_data.py

python tools/validate_inputs.py --schedule sample_data/schedule.csv --evv sample_data/evv.csv --timesheets sample_data/timesheets.csv --payroll sample_data/payroll.csv

python tools/match_visits.py --schedule sample_data/schedule.csv --evv sample_data/evv.csv --only-flagged

python tools/compare_evv_timesheet.py --evv sample_data/evv.csv --timesheets sample_data/timesheets.csv --tolerance 0.25 --only-flagged

python tools/compare_timesheet_payroll.py --timesheets sample_data/timesheets.csv --payroll sample_data/payroll.csv --only-flagged

python tools/detect_overlaps.py --input sample_data/evv.csv

python tools/check_visit_timing.py --schedule sample_data/schedule.csv --evv sample_data/evv.csv --grace-minutes 10 --min-percent 80

python tools/check_weekly_overtime.py --evv sample_data/evv.csv --only-flagged

python tools/build_discrepancy_queue.py --schedule sample_data/schedule.csv --evv sample_data/evv.csv --timesheets sample_data/timesheets.csv --payroll sample_data/payroll.csv --output output/discrepancy_queue.csv

python tools/adjustment_log.py add --log output/adjustments.csv --adjusted-by "Office Manager" --caregiver-id CG006 --work-date 2026-03-10 --record-type evv --field clock_in --before "(none)" --after "2026-03-10 08:30" --reason-code MISSED_CLOCK_IN --reference Q0007 --note "Visit confirmed with client; device battery was empty"

python tools/adjustment_log.py list --log output/adjustments.csv

python tools/summary_report.py --schedule sample_data/schedule.csv --evv sample_data/evv.csv --timesheets sample_data/timesheets.csv --payroll sample_data/payroll.csv --adjustment-log output/adjustments.csv --output output/summary.md
```

Notes on behaviour shared by the tools:

- Results go to standard output unless `--output PATH` is given. Counts and
  warnings go to standard error, so redirected output stays clean.
- Every tool prints its options and input columns with `--help`.
- A missing file or a missing required column stops the tool with an error
  message and exit status 2.
- Individual invalid rows (for example an unreadable date or a repeated
  `visit_id`) are skipped with a warning so the remaining rows can still be
  reconciled. Add `--strict` to stop instead. `validate_inputs.py` lists every
  such row and exits with status 1 when it finds errors, which is what happens
  with the sample data because invalid rows are included on purpose.
- The `output/` folder used above is created automatically and is listed in
  `.gitignore`.

## Input file formats

All files are CSV with a header row. Extra columns are ignored. Date-times
are `YYYY-MM-DD HH:MM` (seconds and a `T` separator are also accepted), dates
are `YYYY-MM-DD`, and hours are decimal numbers such as `7.5`.

**Schedule** (`schedule.csv`)

| Column | Meaning |
| --- | --- |
| `visit_id` | Unique identifier of the scheduled visit |
| `caregiver_id` | Caregiver assigned to the visit |
| `client_id` | Client receiving the visit |
| `scheduled_start` | Scheduled start date-time |
| `scheduled_end` | Scheduled end date-time |

**EVV records** (`evv.csv`)

| Column | Meaning |
| --- | --- |
| `evv_id` | Unique identifier of the EVV record |
| `caregiver_id` | Caregiver who clocked in |
| `client_id` | Client visited |
| `clock_in` | Verified clock-in date-time |
| `clock_out` | Verified clock-out date-time; may be blank when no clock-out was recorded |

**Timesheets** (`timesheets.csv`)

| Column | Meaning |
| --- | --- |
| `caregiver_id` | Caregiver reporting the hours |
| `work_date` | Date worked |
| `hours_reported` | Total hours reported for that date (one row per caregiver per date) |

**Payroll** (`payroll.csv`)

| Column | Meaning |
| --- | --- |
| `caregiver_id` | Caregiver paid |
| `pay_period_start` | First date of the pay period |
| `pay_period_end` | Last date of the pay period (inclusive) |
| `hours_paid` | Hours paid for the period |

**Adjustment log** (written by `adjustment_log.py`)

`adjustment_id`, `logged_at`, `adjusted_by`, `caregiver_id`, `work_date`,
`record_type` (`schedule`, `evv`, `timesheet` or `payroll`), `field`,
`value_before`, `value_after`, `reason_code`, `reference`, `note`.

Reason codes: `MISSED_CLOCK_IN`, `MISSED_CLOCK_OUT`, `DEVICE_FAILURE`,
`SCHEDULE_CHANGE`, `CLIENT_CANCELLATION`, `TIMESHEET_CORRECTION`,
`PAYROLL_CORRECTION`, `DUPLICATE_ENTRY`, `OTHER` (requires a note).

## How the checks work

- **Matching.** A scheduled visit and an EVV record match when caregiver and
  client are the same and the clock-in is within `--window-minutes` (default
  120) of the scheduled start. The closest pairs are matched first and each
  record is used once.
- **Daily hours.** EVV hours are clock-out minus clock-in, summed by
  caregiver and clock-in date, and compared to the timesheet with
  `--tolerance` (default 0.25 hours).
- **Pay periods.** Timesheet hours inside each payroll row's date range are
  summed and compared to `hours_paid` (default tolerance 0.01 hours).
  Timesheet days not covered by any payroll row are reported separately.
- **Timing.** A clock-in is late and a clock-out is early beyond
  `--grace-minutes` (default 10). A visit is short when its verified duration
  is below `--min-percent` (default 80) of the scheduled duration.
- **Overtime.** Verified hours are summed per caregiver per week (Monday
  start by default) and compared to `--threshold` (default 40).

### Discrepancy queue severity and reason codes

| Severity | Reason codes |
| --- | --- |
| HIGH | `MISSED_VISIT`, `MISSING_CLOCK_OUT`, `TIMESHEET_WITHOUT_EVV`, `OVERLAPPING_VISITS`, `PAYROLL_OVERPAID`, `PAYROLL_UNDERPAID`, `PAID_WITHOUT_TIMESHEET`, `TIMESHEET_NOT_IN_PAYROLL`, `HOURS_MISMATCH` (1 hour or more), `DATA_<issue code>` for input rows with errors |
| MEDIUM | `UNSCHEDULED_VISIT`, `EVV_WITHOUT_TIMESHEET`, `SHORT_VISIT`, `WEEKLY_OVERTIME`, `HOURS_MISMATCH` (under 1 hour) |
| LOW | `LATE_CLOCK_IN`, `EARLY_CLOCK_OUT`, `DATA_<issue code>` for input warnings |

The severity levels are fixed defaults chosen for triage order. They are a
starting point, not a statement about any agency's or payer's rules.

## Example output

Output of the following command on the included sample data:

```
python tools/compare_timesheet_payroll.py --timesheets sample_data/timesheets.csv --payroll sample_data/payroll.csv --only-flagged
```

```
caregiver_id,pay_period_start,pay_period_end,timesheet_days,timesheet_hours,paid_hours,difference,status
CG002,2026-03-02,2026-03-15,11,66.25,68.25,2.00,OVERPAID
CG004,2026-03-16,2026-03-29,10,59.00,57.50,-1.50,UNDERPAID
CG006,2026-03-16,2026-03-27,10,61.25,0.00,-61.25,TIMESHEET_NOT_IN_PAYROLL
```

The first rows of the discrepancy queue built from the sample data:

```
queue_id,severity,reason_code,source_check,caregiver_id,work_date,reference,detail,status
Q0001,HIGH,PAYROLL_OVERPAID,compare_timesheet_payroll,CG002,2026-03-02,2026-03-02 to 2026-03-15,paid 68.25 h vs timesheet 66.25 h (difference 2.00 h),OPEN
Q0002,HIGH,MISSED_VISIT,match_visits,CG003,2026-03-02,V0007,no EVV record for visit to CL009 scheduled 2026-03-02 13:00 to 15:00,OPEN
Q0003,HIGH,HOURS_MISMATCH,compare_evv_timesheet,CG001,2026-03-04,CG001 2026-03-04,timesheet 5.00 h vs EVV 1.88 h (difference 3.12 h),OPEN
Q0004,HIGH,MISSED_VISIT,match_visits,CG001,2026-03-04,V0035,no EVV record for visit to CL007 scheduled 2026-03-04 14:00 to 17:00,OPEN
```

The rates table from `summary_report.py` on the sample data:

```
| Comparison | Reconciled | Total | Rate |
| --- | --- | --- | --- |
| Scheduled visits matched to EVV | 234 | 240 | 97.5% |
| Caregiver-days with timesheet within tolerance of EVV | 106 | 124 | 85.5% |
| Pay-period rows where paid hours agree with timesheet | 9 | 12 | 75.0% |
```

These figures describe the synthetic sample data only. The discrepancies in
it were placed there deliberately and say nothing about real agencies.

## Tests

```
python -m unittest discover -s tests
```

The tests run every tool on `sample_data/` and check the output.

## Limitations

- The tools flag records for review. They do not decide whether a visit is
  billable or payable and do not change any source system.
- This project makes no claim of compliance with any EVV, labor, payroll or
  privacy regulation. Thresholds such as the 40-hour week and the timing
  grace period are configurable defaults, not legal determinations. Overtime
  rules differ by jurisdiction and employment arrangement.
- Matching relies on caregiver, client and start time. Two visits to the same
  client by the same caregiver close together in time may be paired
  differently from how a person would pair them.
- A visit that runs past midnight is counted entirely on its clock-in date,
  for both daily hours and weekly totals.
- An EVV record without a clock-out counts as 0 verified hours until it is
  corrected in the source data.
- Times are compared as written. Time zones and daylight saving changes are
  not handled.
- Timesheets are expected as one total per caregiver per date; a second row
  for the same date is treated as a duplicate and skipped.
- Pay rates, pay amounts, travel time, breaks, GPS location and service codes
  are outside the scope of these tools.
- The adjustment log is a plain CSV file. It is append-only through the tool
  but has no access control or tamper protection of its own.
- Files are read fully into memory, which suits exports of ordinary size but
  not very large files.

## Data and privacy

All data in `sample_data/` is synthetic. It is produced by
`generate_sample_data.py` from a fixed random seed, uses made-up identifiers
such as `CG001` and `CL001`, and contains no patient, client or employee
information.

Real schedule, EVV, timesheet and payroll exports contain personal and
possibly health-related information. Keep such files out of version control
and handle them according to your organization's policies.

## Related research

Akther, J. "Health information systems governance in home health agencies: A
managerial framework and post-adoption oversight of scheduling and
cost-control systems," American Journal of Health and Medical Sciences, 2024.

## License

MIT License. See [LICENSE](LICENSE).
