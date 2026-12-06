"""Flag late clock-ins, early clock-outs and short visits against the schedule.

Scheduled visits are first paired with EVV records in the same way as
match_visits.py. Each matched visit is then checked and one output row is
written per flag:
  LATE_CLOCK_IN      clock-in is more than --grace-minutes after scheduled start
  EARLY_CLOCK_OUT    clock-out is more than --grace-minutes before scheduled end
  SHORT_VISIT        verified duration is below --min-percent of scheduled duration
  MISSING_CLOCK_OUT  the EVV record has no clock-out

Output columns: flag, visit_id, evv_id, caregiver_id, client_id,
scheduled_start, scheduled_end, clock_in, clock_out, minutes, detail.
The minutes column holds minutes late, minutes early, or minutes short of
the scheduled duration, depending on the flag.

Input columns
-------------
--schedule  visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
--evv       evv_id, caregiver_id, client_id, clock_in, clock_out
"""

import common
import match_visits

FIELDNAMES = ["flag", "visit_id", "evv_id", "caregiver_id", "client_id", "scheduled_start",
              "scheduled_end", "clock_in", "clock_out", "minutes", "detail"]


def check_timing(pairs, grace_minutes=10, min_percent=80):
    """Return flag rows for the matched pairs produced by match_visits.match()."""
    rows = []

    def add(visit, record, flag, minutes, detail):
        rows.append({
            "flag": flag,
            "visit_id": visit["visit_id"],
            "evv_id": record["evv_id"],
            "caregiver_id": visit["caregiver_id"],
            "client_id": visit["client_id"],
            "scheduled_start": common.format_datetime(visit["start"]),
            "scheduled_end": common.format_datetime(visit["end"]),
            "clock_in": common.format_datetime(record["start"]),
            "clock_out": common.format_datetime(record["end"]),
            "minutes": minutes,
            "detail": detail,
        })

    for visit, record in pairs:
        if visit is None or record is None:
            continue
        late = common.minutes_between(visit["start"], record["start"])
        if late > grace_minutes:
            add(visit, record, "LATE_CLOCK_IN", late, "clock-in %d min after scheduled start" % late)
        if record["end"] is None:
            add(visit, record, "MISSING_CLOCK_OUT", "", "no clock-out recorded")
            continue
        early = common.minutes_between(record["end"], visit["end"])
        if early > grace_minutes:
            add(visit, record, "EARLY_CLOCK_OUT", early, "clock-out %d min before scheduled end" % early)
        scheduled = common.minutes_between(visit["start"], visit["end"])
        actual = common.minutes_between(record["start"], record["end"])
        if actual < scheduled * min_percent / 100.0:
            add(visit, record, "SHORT_VISIT", scheduled - actual,
                "verified %d of %d scheduled min (%.0f%%)" % (actual, scheduled, 100.0 * actual / scheduled))
    return rows


def add_timing_arguments(parser):
    parser.add_argument("--grace-minutes", type=float, default=10, metavar="N",
                        help="minutes allowed before a clock-in is late or a clock-out is early (default: 10)")
    parser.add_argument("--min-percent", type=float, default=80, metavar="PCT",
                        help="a visit is short below this percent of its scheduled duration (default: 80)")


def check_timing_arguments(parser, args):
    if args.grace_minutes < 0:
        parser.error("--grace-minutes must not be negative")
    if not 0 <= args.min_percent <= 100:
        parser.error("--min-percent must be between 0 and 100")


def main(argv=None):
    parser = common.make_parser(__doc__)
    parser.add_argument("--schedule", required=True, metavar="CSV", help="scheduled visits file")
    parser.add_argument("--evv", required=True, metavar="CSV", help="EVV records file")
    match_visits.add_window_argument(parser)
    add_timing_arguments(parser)
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    match_visits.check_window(parser, args)
    check_timing_arguments(parser, args)

    schedule = common.load("schedule", args.schedule, args.strict)
    evv = common.load("evv", args.evv, args.strict)
    pairs = match_visits.match(schedule, evv, args.window_minutes)
    rows = check_timing(pairs, args.grace_minutes, args.min_percent)
    common.write_csv(rows, FIELDNAMES, args.output)
    common.note("timing flags: %d" % len(rows))
    return 0


if __name__ == "__main__":
    common.run(main)
