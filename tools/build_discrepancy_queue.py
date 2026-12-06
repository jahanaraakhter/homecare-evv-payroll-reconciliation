"""Build a consolidated discrepancy queue from all reconciliation checks.

Runs the input validation, visit matching, EVV-to-timesheet comparison,
timesheet-to-payroll comparison, overlap detection, visit timing and weekly
overtime checks, and writes every finding as one row in a single CSV work
queue, ordered by severity (HIGH, MEDIUM, LOW), then date and caregiver.

Output columns: queue_id, severity, reason_code, source_check, caregiver_id,
work_date, reference, detail, status (always OPEN when the queue is built).

Reason codes and default severity
---------------------------------
HIGH    MISSED_VISIT, MISSING_CLOCK_OUT, TIMESHEET_WITHOUT_EVV,
        OVERLAPPING_VISITS, PAYROLL_OVERPAID, PAYROLL_UNDERPAID,
        PAID_WITHOUT_TIMESHEET, TIMESHEET_NOT_IN_PAYROLL,
        HOURS_MISMATCH (difference of 1 hour or more),
        DATA_<issue code> for input rows with errors
MEDIUM  UNSCHEDULED_VISIT, EVV_WITHOUT_TIMESHEET, SHORT_VISIT,
        WEEKLY_OVERTIME, HOURS_MISMATCH (difference under 1 hour)
LOW     LATE_CLOCK_IN, EARLY_CLOCK_OUT, DATA_<issue code> for input warnings

Input columns
-------------
--schedule    visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
--evv         evv_id, caregiver_id, client_id, clock_in, clock_out
--timesheets  caregiver_id, work_date, hours_reported
--payroll     caregiver_id, pay_period_start, pay_period_end, hours_paid
"""

import check_visit_timing
import check_weekly_overtime
import common
import compare_evv_timesheet
import compare_timesheet_payroll
import detect_overlaps
import match_visits

FIELDNAMES = ["queue_id", "severity", "reason_code", "source_check", "caregiver_id",
              "work_date", "reference", "detail", "status"]
SEVERITIES = ["HIGH", "MEDIUM", "LOW"]
KINDS = ["schedule", "evv", "timesheets", "payroll"]

DEFAULTS = {
    "window_minutes": 120,
    "hours_tolerance": 0.25,
    "payroll_tolerance": 0.01,
    "grace_minutes": 10,
    "min_percent": 80,
    "threshold": 40.0,
    "week_start": "monday",
}

PAYROLL_REASONS = {
    "OVERPAID": "PAYROLL_OVERPAID",
    "UNDERPAID": "PAYROLL_UNDERPAID",
    "PAID_WITHOUT_TIMESHEET": "PAID_WITHOUT_TIMESHEET",
    "TIMESHEET_NOT_IN_PAYROLL": "TIMESHEET_NOT_IN_PAYROLL",
}
TIMING_SEVERITY = {"LATE_CLOCK_IN": "LOW", "EARLY_CLOCK_OUT": "LOW", "SHORT_VISIT": "MEDIUM"}


def load_inputs(paths, strict=False):
    """Load the four input files. Returns (data, issues) with data keyed by kind."""
    issues = []
    data = {kind: common.load(kind, paths[kind], strict, issues) for kind in KINDS}
    return data, issues


def run_checks(data, options=None):
    """Run every check on loaded data and return the raw result rows keyed by check name."""
    opts = dict(DEFAULTS)
    opts.update(options or {})
    pairs = match_visits.match(data["schedule"], data["evv"], opts["window_minutes"])
    return {
        "match": match_visits.match_rows(pairs),
        "hours": compare_evv_timesheet.compare(data["evv"], data["timesheets"], opts["hours_tolerance"]),
        "payroll": compare_timesheet_payroll.compare(
            data["timesheets"], data["payroll"], opts["payroll_tolerance"]),
        "overlaps": detect_overlaps.find_overlaps(data["evv"], "evv_id"),
        "timing": check_visit_timing.check_timing(pairs, opts["grace_minutes"], opts["min_percent"]),
        "overtime": check_weekly_overtime.weekly_hours(data["evv"], opts["threshold"], opts["week_start"]),
    }


def build_queue(data, issues, results):
    """Turn validation issues and check results into ordered queue rows."""
    items = []

    def add(severity, reason, source, caregiver_id, work_date, reference, detail):
        items.append({
            "severity": severity, "reason_code": reason, "source_check": source,
            "caregiver_id": caregiver_id, "work_date": work_date, "reference": reference,
            "detail": detail, "status": "OPEN",
        })

    for issue in issues:
        if issue["issue_code"] == "MISSING_CLOCK_OUT":
            continue  # reported below from the EVV records, with caregiver and date
        add("HIGH" if issue["severity"] == common.ERROR else "LOW", "DATA_" + issue["issue_code"],
            "validate_inputs", "", "", "%s row %s" % (issue["file"], issue["row_number"]), issue["detail"])

    for record in data["evv"]:
        if record["end"] is None:
            add("HIGH", "MISSING_CLOCK_OUT", "check_visit_timing", record["caregiver_id"],
                record["start"].date().isoformat(), record["evv_id"],
                "clock-in %s has no clock-out; visit counts as 0 verified hours"
                % common.format_datetime(record["start"]))

    for row in results["match"]:
        if row["status"] == "MISSED":
            add("HIGH", "MISSED_VISIT", "match_visits", row["caregiver_id"], row["scheduled_start"][:10],
                row["visit_id"], "no EVV record for visit to %s scheduled %s to %s"
                % (row["client_id"], row["scheduled_start"], row["scheduled_end"][11:]))
        elif row["status"] == "UNSCHEDULED":
            add("MEDIUM", "UNSCHEDULED_VISIT", "match_visits", row["caregiver_id"], row["clock_in"][:10],
                row["evv_id"], "EVV record for %s at %s has no scheduled visit"
                % (row["client_id"], row["clock_in"]))

    for row in results["hours"]:
        reference = "%s %s" % (row["caregiver_id"], row["work_date"])
        if row["status"] == "OVER_TOLERANCE":
            severity = "HIGH" if abs(float(row["difference"])) >= 1.0 else "MEDIUM"
            add(severity, "HOURS_MISMATCH", "compare_evv_timesheet", row["caregiver_id"], row["work_date"],
                reference, "timesheet %s h vs EVV %s h (difference %s h)"
                % (row["timesheet_hours"], row["evv_hours"], row["difference"]))
        elif row["status"] == "TIMESHEET_WITHOUT_EVV":
            add("HIGH", "TIMESHEET_WITHOUT_EVV", "compare_evv_timesheet", row["caregiver_id"],
                row["work_date"], reference, "timesheet %s h with no EVV record" % row["timesheet_hours"])
        elif row["status"] == "EVV_WITHOUT_TIMESHEET":
            add("MEDIUM", "EVV_WITHOUT_TIMESHEET", "compare_evv_timesheet", row["caregiver_id"],
                row["work_date"], reference, "EVV %s h with no timesheet entry" % row["evv_hours"])

    for row in results["payroll"]:
        if row["status"] in PAYROLL_REASONS:
            add("HIGH", PAYROLL_REASONS[row["status"]], "compare_timesheet_payroll", row["caregiver_id"],
                row["pay_period_start"], "%s to %s" % (row["pay_period_start"], row["pay_period_end"]),
                "paid %s h vs timesheet %s h (difference %s h)"
                % (row["paid_hours"], row["timesheet_hours"], row["difference"]))

    for row in results["overlaps"]:
        add("HIGH", "OVERLAPPING_VISITS", "detect_overlaps", row["caregiver_id"], row["start_a"][:10],
            "%s / %s" % (row["record_a"], row["record_b"]),
            "%s (%s to %s) overlaps %s (%s to %s) by %s min"
            % (row["client_a"], row["start_a"][11:], row["end_a"][11:],
               row["client_b"], row["start_b"][11:], row["end_b"][11:], row["overlap_minutes"]))

    for row in results["timing"]:
        if row["flag"] in TIMING_SEVERITY:
            add(TIMING_SEVERITY[row["flag"]], row["flag"], "check_visit_timing", row["caregiver_id"],
                row["scheduled_start"][:10], "%s / %s" % (row["visit_id"], row["evv_id"]), row["detail"])

    for row in results["overtime"]:
        if row["status"] == "OVERTIME":
            add("MEDIUM", "WEEKLY_OVERTIME", "check_weekly_overtime", row["caregiver_id"], row["week_start"],
                "week %s to %s" % (row["week_start"], row["week_end"]),
                "%s verified h, %s h over the %s h threshold"
                % (row["verified_hours"], row["overtime_hours"], row["threshold"]))

    items.sort(key=lambda item: (SEVERITIES.index(item["severity"]), item["work_date"] or "9999",
                                 item["caregiver_id"], item["reason_code"], item["reference"]))
    for number, item in enumerate(items, start=1):
        item["queue_id"] = "Q%04d" % number
    return items


def add_input_arguments(parser):
    parser.add_argument("--schedule", required=True, metavar="CSV", help="scheduled visits file")
    parser.add_argument("--evv", required=True, metavar="CSV", help="EVV records file")
    parser.add_argument("--timesheets", required=True, metavar="CSV", help="timesheet file")
    parser.add_argument("--payroll", required=True, metavar="CSV", help="payroll file")


def add_check_arguments(parser):
    match_visits.add_window_argument(parser)
    parser.add_argument("--hours-tolerance", type=float, default=DEFAULTS["hours_tolerance"], metavar="HOURS",
                        help="accepted daily difference between EVV and timesheet hours (default: 0.25)")
    parser.add_argument("--payroll-tolerance", type=float, default=DEFAULTS["payroll_tolerance"],
                        metavar="HOURS",
                        help="accepted pay-period difference between timesheet and paid hours (default: 0.01)")
    check_visit_timing.add_timing_arguments(parser)
    check_weekly_overtime.add_overtime_arguments(parser)


def options_from_args(parser, args):
    """Validate the shared check options and return them as a dict."""
    match_visits.check_window(parser, args)
    check_visit_timing.check_timing_arguments(parser, args)
    for name in ("hours_tolerance", "payroll_tolerance", "threshold"):
        if getattr(args, name) < 0:
            parser.error("--%s must not be negative" % name.replace("_", "-"))
    return {name: getattr(args, name) for name in DEFAULTS}


def main(argv=None):
    parser = common.make_parser(__doc__)
    add_input_arguments(parser)
    add_check_arguments(parser)
    parser.add_argument("--min-severity", choices=SEVERITIES, default="LOW",
                        help="lowest severity to include in the queue (default: LOW)")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    options = options_from_args(parser, args)

    data, issues = load_inputs({kind: getattr(args, kind) for kind in KINDS}, args.strict)
    queue = build_queue(data, issues, run_checks(data, options))
    limit = SEVERITIES.index(args.min_severity)
    queue = [item for item in queue if SEVERITIES.index(item["severity"]) <= limit]
    common.write_csv(queue, FIELDNAMES, args.output)
    counts = ", ".join("%s: %d" % (level, sum(1 for item in queue if item["severity"] == level))
                       for level in SEVERITIES)
    common.note("queue items: %d (%s)" % (len(queue), counts))
    return 0


if __name__ == "__main__":
    common.run(main)
