"""Compare timesheet hours to payroll paid hours per pay period.

For every payroll row, timesheet hours for the same caregiver with a work
date inside the pay period (start and end dates included) are summed and
compared to hours_paid. Each row gets a status:
  AGREES                     the difference is at most --tolerance hours
  OVERPAID                   paid hours exceed timesheet hours
  UNDERPAID                  paid hours are below timesheet hours
  PAID_WITHOUT_TIMESHEET     hours were paid but no timesheet entries exist
  TIMESHEET_NOT_IN_PAYROLL   timesheet entries are not covered by any payroll
                             row for that caregiver (one row per caregiver,
                             spanning the first to last uncovered work date)

Output columns: caregiver_id, pay_period_start, pay_period_end,
timesheet_days, timesheet_hours, paid_hours, difference (paid minus
timesheet), status.

Input columns
-------------
--timesheets  caregiver_id, work_date, hours_reported
--payroll     caregiver_id, pay_period_start, pay_period_end, hours_paid
"""

from collections import defaultdict

import common

FIELDNAMES = ["caregiver_id", "pay_period_start", "pay_period_end", "timesheet_days",
              "timesheet_hours", "paid_hours", "difference", "status"]


def _row(caregiver_id, start, end, days, timesheet_hours, paid_hours, status):
    return {
        "caregiver_id": caregiver_id,
        "pay_period_start": start.isoformat(),
        "pay_period_end": end.isoformat(),
        "timesheet_days": days,
        "timesheet_hours": common.format_hours(timesheet_hours),
        "paid_hours": common.format_hours(paid_hours),
        "difference": common.format_hours(paid_hours - timesheet_hours),
        "status": status,
    }


def compare(timesheets, payroll, tolerance=0.01):
    """Compare timesheet totals to payroll rows and return output rows."""
    by_caregiver = defaultdict(list)
    for entry in timesheets:
        by_caregiver[entry["caregiver_id"]].append(entry)

    covered = set()
    rows = []
    for pay in sorted(payroll, key=lambda p: (p["period_start"], p["caregiver_id"], p["period_end"])):
        entries = [entry for entry in by_caregiver.get(pay["caregiver_id"], [])
                   if pay["period_start"] <= entry["work_date"] <= pay["period_end"]]
        covered.update((entry["caregiver_id"], entry["work_date"]) for entry in entries)
        timesheet_hours = round(sum(entry["hours"] for entry in entries), 2)
        difference = round(pay["hours"] - timesheet_hours, 2)
        if abs(difference) <= tolerance + 1e-9:
            status = "AGREES"
        elif not entries:
            status = "PAID_WITHOUT_TIMESHEET"
        elif difference > 0:
            status = "OVERPAID"
        else:
            status = "UNDERPAID"
        rows.append(_row(pay["caregiver_id"], pay["period_start"], pay["period_end"],
                         len(entries), timesheet_hours, pay["hours"], status))

    for caregiver_id in sorted(by_caregiver):
        uncovered = [entry for entry in by_caregiver[caregiver_id]
                     if (caregiver_id, entry["work_date"]) not in covered and entry["hours"] > 0]
        if uncovered:
            dates = [entry["work_date"] for entry in uncovered]
            rows.append(_row(caregiver_id, min(dates), max(dates), len(uncovered),
                             round(sum(entry["hours"] for entry in uncovered), 2), 0.0,
                             "TIMESHEET_NOT_IN_PAYROLL"))
    return rows


def main(argv=None):
    parser = common.make_parser(__doc__)
    parser.add_argument("--timesheets", required=True, metavar="CSV", help="timesheet file")
    parser.add_argument("--payroll", required=True, metavar="CSV", help="payroll file")
    parser.add_argument("--tolerance", type=float, default=0.01, metavar="HOURS",
                        help="largest accepted difference in hours per pay period (default: 0.01)")
    parser.add_argument("--only-flagged", action="store_true", help="leave AGREES rows out of the output")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    if args.tolerance < 0:
        parser.error("--tolerance must not be negative")

    timesheets = common.load("timesheets", args.timesheets, args.strict)
    payroll = common.load("payroll", args.payroll, args.strict)
    rows = compare(timesheets, payroll, args.tolerance)
    flagged = sum(1 for row in rows if row["status"] != "AGREES")
    common.note("rows compared: %d, flagged: %d" % (len(rows), flagged))
    if args.only_flagged:
        rows = [row for row in rows if row["status"] != "AGREES"]
    common.write_csv(rows, FIELDNAMES, args.output)
    return 0


if __name__ == "__main__":
    common.run(main)
