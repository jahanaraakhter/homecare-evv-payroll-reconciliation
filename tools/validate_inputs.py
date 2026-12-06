"""Validate the input CSV files before reconciliation.

Checks each file given for required columns, blank required values, invalid
dates and date-times, end times that are not after start times, invalid or
negative hours, and duplicate keys. Writes one row per issue as CSV with the
columns: file, row_number, severity, issue_code, detail.

Input columns
-------------
--schedule    visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
--evv         evv_id, caregiver_id, client_id, clock_in, clock_out
--timesheets  caregiver_id, work_date, hours_reported
--payroll     caregiver_id, pay_period_start, pay_period_end, hours_paid

Duplicate keys: visit_id (schedule), evv_id (EVV), caregiver_id + work_date
(timesheets), caregiver_id + pay period (payroll).

Exit status: 0 when no ERROR issues were found, 1 when at least one ERROR
issue was found, 2 when a file could not be read at all.
"""

import common

KINDS = ["schedule", "evv", "timesheets", "payroll"]


def validate(paths):
    """Check each file in paths (a dict of kind -> path) and return a list of issues."""
    issues = []
    for kind in KINDS:
        path = paths.get(kind)
        if not path:
            continue
        try:
            _, found = common.scan(kind, path)
        except common.MissingColumnsError as exc:
            found = [{
                "file": path.replace("\\", "/").split("/")[-1],
                "row_number": 1,
                "severity": common.ERROR,
                "issue_code": "MISSING_COLUMNS",
                "detail": str(exc).split(": ", 1)[-1],
            }]
        issues.extend(found)
    return issues


def build_parser():
    parser = common.make_parser(__doc__)
    parser.add_argument("--schedule", metavar="CSV", help="scheduled visits file")
    parser.add_argument("--evv", metavar="CSV", help="EVV records file")
    parser.add_argument("--timesheets", metavar="CSV", help="timesheet file")
    parser.add_argument("--payroll", metavar="CSV", help="payroll file")
    common.add_output_arguments(parser, strict=False)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = {kind: getattr(args, kind) for kind in KINDS}
    if not any(paths.values()):
        parser.error("give at least one of --schedule, --evv, --timesheets, --payroll")
    issues = validate(paths)
    common.write_csv(issues, common.ISSUE_FIELDNAMES, args.output)
    errors = sum(1 for issue in issues if issue["severity"] == common.ERROR)
    common.note("%d issue(s) found: %d error(s), %d warning(s)" % (len(issues), errors, len(issues) - errors))
    return 1 if errors else 0


if __name__ == "__main__":
    common.run(main)
