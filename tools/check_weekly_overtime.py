"""Check weekly overtime from EVV-verified hours.

Verified hours (clock-out minus clock-in) are summed per caregiver per week
and compared to --threshold (default 40 hours). A visit is counted in the
week of its clock-in date; records without a clock-out count as 0 hours.
Weeks start on Monday unless --week-start sunday is given.

Output columns: caregiver_id, week_start, week_end, visits, verified_hours,
threshold, overtime_hours, status (OVERTIME or WITHIN_THRESHOLD).

This is an hours total for review. It does not apply any pay rule, exemption
or jurisdiction-specific overtime definition.

Input columns
-------------
--evv  evv_id, caregiver_id, client_id, clock_in, clock_out
"""

from collections import defaultdict
from datetime import timedelta

import common

FIELDNAMES = ["caregiver_id", "week_start", "week_end", "visits", "verified_hours",
              "threshold", "overtime_hours", "status"]


def week_start_of(day, week_start="monday"):
    """Return the first day of the week containing day."""
    offset = day.weekday() if week_start == "monday" else (day.weekday() + 1) % 7
    return day - timedelta(days=offset)


def weekly_hours(evv, threshold=40.0, week_start="monday"):
    """Sum verified hours per caregiver per week and return output rows."""
    totals = defaultdict(lambda: [0.0, 0])
    for record in evv:
        entry = totals[(record["caregiver_id"], week_start_of(record["start"].date(), week_start))]
        entry[0] += common.duration_hours(record)
        entry[1] += 1
    rows = []
    for (caregiver_id, start), (hours, visits) in sorted(totals.items()):
        hours = round(hours, 2)
        overtime = round(max(0.0, hours - threshold), 2)
        rows.append({
            "caregiver_id": caregiver_id,
            "week_start": start.isoformat(),
            "week_end": (start + timedelta(days=6)).isoformat(),
            "visits": visits,
            "verified_hours": common.format_hours(hours),
            "threshold": common.format_hours(threshold),
            "overtime_hours": common.format_hours(overtime),
            "status": "OVERTIME" if overtime > 0 else "WITHIN_THRESHOLD",
        })
    return rows


def add_overtime_arguments(parser):
    parser.add_argument("--threshold", type=float, default=40.0, metavar="HOURS",
                        help="weekly hours above which overtime is flagged (default: 40)")
    parser.add_argument("--week-start", choices=["monday", "sunday"], default="monday",
                        help="first day of the work week (default: monday)")


def main(argv=None):
    parser = common.make_parser(__doc__)
    parser.add_argument("--evv", required=True, metavar="CSV", help="EVV records file")
    add_overtime_arguments(parser)
    parser.add_argument("--only-flagged", action="store_true",
                        help="leave WITHIN_THRESHOLD rows out of the output")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    if args.threshold < 0:
        parser.error("--threshold must not be negative")

    evv = common.load("evv", args.evv, args.strict)
    rows = weekly_hours(evv, args.threshold, args.week_start)
    flagged = sum(1 for row in rows if row["status"] == "OVERTIME")
    common.note("caregiver-weeks: %d, over threshold: %d" % (len(rows), flagged))
    if args.only_flagged:
        rows = [row for row in rows if row["status"] == "OVERTIME"]
    common.write_csv(rows, FIELDNAMES, args.output)
    return 0


if __name__ == "__main__":
    common.run(main)
