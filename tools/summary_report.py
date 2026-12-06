"""Write a reconciliation summary report as Markdown or JSON.

Runs the same checks as build_discrepancy_queue.py and reports reconciliation
rates and discrepancy counts:
  - scheduled visits matched to EVV records (match rate)
  - caregiver-days where timesheet and EVV hours agree within tolerance
  - pay-period rows where paid hours agree with timesheet hours
  - overlap, timing and weekly overtime counts
  - discrepancy queue totals by severity and by reason code
  - input rows with errors or warnings per file
  - adjustments by reason code, when --adjustment-log is given

Rates are fractions between 0 and 1 in JSON and percentages in Markdown. A
rate is null (shown as "n/a") when there is nothing to compare.

Input columns
-------------
--schedule    visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
--evv         evv_id, caregiver_id, client_id, clock_in, clock_out
--timesheets  caregiver_id, work_date, hours_reported
--payroll     caregiver_id, pay_period_start, pay_period_end, hours_paid
--adjustment-log (optional): a log written by adjustment_log.py
"""

import json
from collections import Counter

import adjustment_log
import build_discrepancy_queue as queue_tool
import common


def _rate(part, whole):
    return round(part / whole, 4) if whole else None


def _count(rows, field, value):
    return sum(1 for row in rows if row[field] == value)


def _total(rows, field):
    return round(sum(float(row[field] or 0) for row in rows), 2)


def summarize(data, issues, results, queue, adjustments=None):
    """Build the summary as a plain dict suitable for JSON output."""
    match, hours, payroll = results["match"], results["hours"], results["payroll"]
    timing, overtime = results["timing"], results["overtime"]
    scheduled = len(data["schedule"])
    matched = _count(match, "status", "MATCHED")
    within = _count(hours, "status", "WITHIN_TOLERANCE")
    agrees = _count(payroll, "status", "AGREES")
    starts = [visit["start"].date() for visit in data["schedule"]]
    overtime_rows = [row for row in overtime if row["status"] == "OVERTIME"]

    quality = {}
    for kind in queue_tool.KINDS:
        quality[kind] = {"rows_used": len(data[kind]), "rows_with_errors": 0, "warnings": 0}
    names = {issue["file"] for issue in issues}
    by_file = {name: [issue for issue in issues if issue["file"] == name] for name in names}
    for kind, path_name in data.get("_files", {}).items():
        found = by_file.get(path_name, [])
        quality[kind]["rows_with_errors"] = len(
            {issue["row_number"] for issue in found if issue["severity"] == common.ERROR})
        quality[kind]["warnings"] = sum(1 for issue in found if issue["severity"] == common.WARNING)

    summary = {
        "period": {
            "first_scheduled_date": min(starts).isoformat() if starts else None,
            "last_scheduled_date": max(starts).isoformat() if starts else None,
            "caregivers": len({r["caregiver_id"] for kind in queue_tool.KINDS for r in data[kind]}),
        },
        "visits": {
            "scheduled": scheduled,
            "evv_records": len(data["evv"]),
            "matched": matched,
            "missed": _count(match, "status", "MISSED"),
            "unscheduled": _count(match, "status", "UNSCHEDULED"),
            "match_rate": _rate(matched, scheduled),
        },
        "evv_vs_timesheet": {
            "caregiver_days": len(hours),
            "within_tolerance": within,
            "over_tolerance": _count(hours, "status", "OVER_TOLERANCE"),
            "timesheet_without_evv": _count(hours, "status", "TIMESHEET_WITHOUT_EVV"),
            "evv_without_timesheet": _count(hours, "status", "EVV_WITHOUT_TIMESHEET"),
            "agreement_rate": _rate(within, len(hours)),
            "evv_hours": _total(hours, "evv_hours"),
            "timesheet_hours": _total(hours, "timesheet_hours"),
        },
        "timesheet_vs_payroll": {
            "rows_compared": len(payroll),
            "agrees": agrees,
            "overpaid": _count(payroll, "status", "OVERPAID"),
            "underpaid": _count(payroll, "status", "UNDERPAID"),
            "paid_without_timesheet": _count(payroll, "status", "PAID_WITHOUT_TIMESHEET"),
            "timesheet_not_in_payroll": _count(payroll, "status", "TIMESHEET_NOT_IN_PAYROLL"),
            "agreement_rate": _rate(agrees, len(payroll)),
            "timesheet_hours": _total(payroll, "timesheet_hours"),
            "paid_hours": _total(payroll, "paid_hours"),
        },
        "visit_checks": {
            "overlapping_pairs": len(results["overlaps"]),
            "late_clock_in": _count(timing, "flag", "LATE_CLOCK_IN"),
            "early_clock_out": _count(timing, "flag", "EARLY_CLOCK_OUT"),
            "short_visit": _count(timing, "flag", "SHORT_VISIT"),
            "missing_clock_out": sum(1 for record in data["evv"] if record["end"] is None),
        },
        "weekly_overtime": {
            "caregiver_weeks": len(overtime),
            "weeks_over_threshold": len(overtime_rows),
            "overtime_hours": _total(overtime_rows, "overtime_hours"),
        },
        "discrepancy_queue": {
            "total": len(queue),
            "by_severity": {level: _count(queue, "severity", level) for level in queue_tool.SEVERITIES},
            "by_reason_code": dict(sorted(Counter(item["reason_code"] for item in queue).items())),
        },
        "input_quality": quality,
    }
    if adjustments is not None:
        summary["adjustments"] = {
            "total": len(adjustments),
            "by_reason_code": dict(sorted(Counter(row["reason_code"] for row in adjustments).items())),
        }
    return summary


def _percent(rate):
    return "n/a" if rate is None else "%.1f%%" % (rate * 100)


def _table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(" --- " for _ in header) + "|"]
    lines.extend("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows)
    return lines


def to_markdown(summary):
    """Render the summary dict as a Markdown report."""
    period, visits = summary["period"], summary["visits"]
    hours, payroll = summary["evv_vs_timesheet"], summary["timesheet_vs_payroll"]
    checks, overtime, queue = summary["visit_checks"], summary["weekly_overtime"], summary["discrepancy_queue"]
    lines = ["# Reconciliation summary", ""]
    lines.append("Scheduled visits from %s to %s, %d caregiver(s)." % (
        period["first_scheduled_date"] or "n/a", period["last_scheduled_date"] or "n/a", period["caregivers"]))
    lines += ["", "## Reconciliation rates", ""]
    lines += _table(["Comparison", "Reconciled", "Total", "Rate"], [
        ["Scheduled visits matched to EVV", visits["matched"], visits["scheduled"],
         _percent(visits["match_rate"])],
        ["Caregiver-days with timesheet within tolerance of EVV", hours["within_tolerance"],
         hours["caregiver_days"], _percent(hours["agreement_rate"])],
        ["Pay-period rows where paid hours agree with timesheet", payroll["agrees"],
         payroll["rows_compared"], _percent(payroll["agreement_rate"])],
    ])
    lines += ["", "## Hours", ""]
    lines += _table(["Source", "Hours"], [
        ["EVV verified", "%.2f" % hours["evv_hours"]],
        ["Timesheet reported", "%.2f" % hours["timesheet_hours"]],
        ["Payroll paid", "%.2f" % payroll["paid_hours"]],
    ])
    lines += ["", "## Discrepancy counts", ""]
    lines += _table(["Check", "Finding", "Count"], [
        ["Visit matching", "Missed visits", visits["missed"]],
        ["Visit matching", "Unscheduled EVV records", visits["unscheduled"]],
        ["EVV vs timesheet", "Days over tolerance", hours["over_tolerance"]],
        ["EVV vs timesheet", "Timesheet without EVV", hours["timesheet_without_evv"]],
        ["EVV vs timesheet", "EVV without timesheet", hours["evv_without_timesheet"]],
        ["Timesheet vs payroll", "Overpaid", payroll["overpaid"]],
        ["Timesheet vs payroll", "Underpaid", payroll["underpaid"]],
        ["Timesheet vs payroll", "Paid without timesheet", payroll["paid_without_timesheet"]],
        ["Timesheet vs payroll", "Timesheet not in payroll", payroll["timesheet_not_in_payroll"]],
        ["Overlaps", "Overlapping visit pairs", checks["overlapping_pairs"]],
        ["Visit timing", "Late clock-in", checks["late_clock_in"]],
        ["Visit timing", "Early clock-out", checks["early_clock_out"]],
        ["Visit timing", "Short visit", checks["short_visit"]],
        ["Visit timing", "Missing clock-out", checks["missing_clock_out"]],
        ["Weekly overtime", "Caregiver-weeks over threshold (%.2f overtime hours)"
         % overtime["overtime_hours"], overtime["weeks_over_threshold"]],
    ])
    lines += ["", "## Discrepancy queue", ""]
    lines.append("%d item(s): %s." % (queue["total"], ", ".join(
        "%d %s" % (count, level) for level, count in queue["by_severity"].items())))
    lines.append("")
    lines += _table(["Reason code", "Count"], sorted(queue["by_reason_code"].items()))
    lines += ["", "## Input quality", ""]
    lines += _table(["File", "Rows used", "Rows with errors (skipped)", "Warnings"], [
        [kind, entry["rows_used"], entry["rows_with_errors"], entry["warnings"]]
        for kind, entry in summary["input_quality"].items()])
    if "adjustments" in summary:
        lines += ["", "## Documented adjustments", ""]
        lines.append("%d adjustment(s) in the log." % summary["adjustments"]["total"])
        if summary["adjustments"]["by_reason_code"]:
            lines.append("")
            lines += _table(["Reason code", "Count"], sorted(summary["adjustments"]["by_reason_code"].items()))
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = common.make_parser(__doc__)
    queue_tool.add_input_arguments(parser)
    parser.add_argument("--adjustment-log", metavar="CSV", help="adjustment log to include in the report")
    queue_tool.add_check_arguments(parser)
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown",
                        help="output format (default: markdown)")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    options = queue_tool.options_from_args(parser, args)

    paths = {kind: getattr(args, kind) for kind in queue_tool.KINDS}
    data, issues = queue_tool.load_inputs(paths, args.strict)
    results = queue_tool.run_checks(data, options)
    queue = queue_tool.build_queue(data, issues, results)
    adjustments = adjustment_log.read_log(args.adjustment_log) if args.adjustment_log else None
    data["_files"] = {kind: path.replace("\\", "/").split("/")[-1] for kind, path in paths.items()}
    summary = summarize(data, issues, results, queue, adjustments)
    text = json.dumps(summary, indent=2) if args.format == "json" else to_markdown(summary)
    common.write_text(text, args.output)
    return 0


if __name__ == "__main__":
    common.run(main)
