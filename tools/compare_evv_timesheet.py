"""Compare EVV-verified hours to timesheet hours per caregiver per day.

EVV hours for a day are the sum of clock-out minus clock-in for every EVV
record whose clock-in falls on that day (a visit that runs past midnight is
counted on its clock-in date; a record without a clock-out counts as 0 hours).
Each caregiver-day gets a status:
  WITHIN_TOLERANCE       the difference is at most --tolerance hours
  OVER_TOLERANCE         the difference is larger than --tolerance hours
  TIMESHEET_WITHOUT_EVV  hours were reported but there is no EVV record
  EVV_WITHOUT_TIMESHEET  there are EVV records but no timesheet entry

Output columns: caregiver_id, work_date, evv_visits, evv_hours,
timesheet_hours, difference (timesheet minus EVV), status.

Input columns
-------------
--evv         evv_id, caregiver_id, client_id, clock_in, clock_out
--timesheets  caregiver_id, work_date, hours_reported
"""

from collections import defaultdict

import common

FIELDNAMES = ["caregiver_id", "work_date", "evv_visits", "evv_hours", "timesheet_hours",
              "difference", "status"]
FLAGGED = ("OVER_TOLERANCE", "TIMESHEET_WITHOUT_EVV", "EVV_WITHOUT_TIMESHEET")


def daily_evv_hours(evv):
    """Return {(caregiver_id, date): [hours, visit_count]} from EVV records."""
    totals = defaultdict(lambda: [0.0, 0])
    for record in evv:
        entry = totals[(record["caregiver_id"], record["start"].date())]
        entry[0] += common.duration_hours(record)
        entry[1] += 1
    return totals


def compare(evv, timesheets, tolerance=0.25):
    """Compare daily EVV hours to timesheet hours and return output rows."""
    verified = daily_evv_hours(evv)
    reported = {(entry["caregiver_id"], entry["work_date"]): entry["hours"] for entry in timesheets}
    rows = []
    for key in sorted(set(verified) | set(reported)):
        evv_hours, visits = verified.get(key, (0.0, 0))
        evv_hours = round(evv_hours, 2)
        timesheet_hours = reported.get(key)
        if key not in reported:
            status, difference = "EVV_WITHOUT_TIMESHEET", round(-evv_hours, 2)
        else:
            difference = round(timesheet_hours - evv_hours, 2)
            if key not in verified:
                status = "TIMESHEET_WITHOUT_EVV"
            elif abs(difference) > tolerance + 1e-9:
                status = "OVER_TOLERANCE"
            else:
                status = "WITHIN_TOLERANCE"
        rows.append({
            "caregiver_id": key[0],
            "work_date": key[1].isoformat(),
            "evv_visits": visits,
            "evv_hours": common.format_hours(evv_hours),
            "timesheet_hours": common.format_hours(timesheet_hours) if timesheet_hours is not None else "",
            "difference": common.format_hours(difference),
            "status": status,
        })
    return rows


def main(argv=None):
    parser = common.make_parser(__doc__)
    parser.add_argument("--evv", required=True, metavar="CSV", help="EVV records file")
    parser.add_argument("--timesheets", required=True, metavar="CSV", help="timesheet file")
    parser.add_argument("--tolerance", type=float, default=0.25, metavar="HOURS",
                        help="largest accepted difference in hours per day (default: 0.25)")
    parser.add_argument("--only-flagged", action="store_true",
                        help="leave WITHIN_TOLERANCE rows out of the output")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    if args.tolerance < 0:
        parser.error("--tolerance must not be negative")

    evv = common.load("evv", args.evv, args.strict)
    timesheets = common.load("timesheets", args.timesheets, args.strict)
    rows = compare(evv, timesheets, args.tolerance)
    flagged = sum(1 for row in rows if row["status"] in FLAGGED)
    common.note("caregiver-days compared: %d, flagged: %d" % (len(rows), flagged))
    if args.only_flagged:
        rows = [row for row in rows if row["status"] in FLAGGED]
    common.write_csv(rows, FIELDNAMES, args.output)
    return 0


if __name__ == "__main__":
    common.run(main)
