"""Match scheduled visits to EVV records.

A scheduled visit and an EVV record are paired when they have the same
caregiver_id and client_id and the clock-in is within --window-minutes of the
scheduled start. When several pairings are possible, the closest start times
are paired first and each record is used at most once.

Output is CSV with one row per scheduled visit or EVV record and a status:
  MATCHED      the visit has an EVV record
  MISSED       the visit has no EVV record
  UNSCHEDULED  the EVV record has no scheduled visit

Output columns: status, visit_id, evv_id, caregiver_id, client_id,
scheduled_start, scheduled_end, clock_in, clock_out, start_offset_minutes
(clock-in minus scheduled start; positive means late).

Input columns
-------------
--schedule  visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
--evv       evv_id, caregiver_id, client_id, clock_in, clock_out
"""

from collections import defaultdict
from datetime import timedelta

import common

FIELDNAMES = ["status", "visit_id", "evv_id", "caregiver_id", "client_id", "scheduled_start",
              "scheduled_end", "clock_in", "clock_out", "start_offset_minutes"]


def match(schedule, evv, window_minutes=120):
    """Pair schedule and EVV records. Returns a list of (visit, evv_record) tuples.

    Either element is None for a missed visit or an unscheduled EVV record.
    """
    window = timedelta(minutes=window_minutes)
    evv_by_key = defaultdict(list)
    for index, record in enumerate(evv):
        evv_by_key[(record["caregiver_id"], record["client_id"])].append(index)

    candidates = []
    for visit_index, visit in enumerate(schedule):
        for evv_index in evv_by_key.get((visit["caregiver_id"], visit["client_id"]), []):
            gap = abs(evv[evv_index]["start"] - visit["start"])
            if gap <= window:
                candidates.append((gap, visit_index, evv_index))
    candidates.sort()

    visit_to_evv, used_evv = {}, set()
    for _, visit_index, evv_index in candidates:
        if visit_index in visit_to_evv or evv_index in used_evv:
            continue
        visit_to_evv[visit_index] = evv_index
        used_evv.add(evv_index)

    pairs = []
    for visit_index, visit in enumerate(schedule):
        evv_index = visit_to_evv.get(visit_index)
        pairs.append((visit, evv[evv_index] if evv_index is not None else None))
    for evv_index, record in enumerate(evv):
        if evv_index not in used_evv:
            pairs.append((None, record))
    pairs.sort(key=lambda pair: ((pair[0] or pair[1])["start"], (pair[0] or pair[1])["caregiver_id"]))
    return pairs


def match_rows(pairs):
    """Turn match() pairs into output rows."""
    rows = []
    for visit, record in pairs:
        base = visit or record
        status = "MATCHED" if visit and record else ("MISSED" if visit else "UNSCHEDULED")
        rows.append({
            "status": status,
            "visit_id": visit["visit_id"] if visit else "",
            "evv_id": record["evv_id"] if record else "",
            "caregiver_id": base["caregiver_id"],
            "client_id": base["client_id"],
            "scheduled_start": common.format_datetime(visit["start"]) if visit else "",
            "scheduled_end": common.format_datetime(visit["end"]) if visit else "",
            "clock_in": common.format_datetime(record["start"]) if record else "",
            "clock_out": common.format_datetime(record["end"]) if record else "",
            "start_offset_minutes": common.minutes_between(visit["start"], record["start"])
            if visit and record else "",
        })
    return rows


def add_window_argument(parser):
    parser.add_argument("--window-minutes", type=float, default=120, metavar="N",
                        help="largest gap between scheduled start and clock-in for a match (default: 120)")


def check_window(parser, args):
    if args.window_minutes < 0:
        parser.error("--window-minutes must not be negative")


def main(argv=None):
    parser = common.make_parser(__doc__)
    parser.add_argument("--schedule", required=True, metavar="CSV", help="scheduled visits file")
    parser.add_argument("--evv", required=True, metavar="CSV", help="EVV records file")
    add_window_argument(parser)
    parser.add_argument("--only-flagged", action="store_true", help="leave MATCHED rows out of the output")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    check_window(parser, args)

    schedule = common.load("schedule", args.schedule, args.strict)
    evv = common.load("evv", args.evv, args.strict)
    rows = match_rows(match(schedule, evv, args.window_minutes))
    counts = {status: sum(1 for row in rows if row["status"] == status)
              for status in ("MATCHED", "MISSED", "UNSCHEDULED")}
    if args.only_flagged:
        rows = [row for row in rows if row["status"] != "MATCHED"]
    common.write_csv(rows, FIELDNAMES, args.output)
    common.note("matched: %(MATCHED)d, missed: %(MISSED)d, unscheduled: %(UNSCHEDULED)d" % counts)
    return 0


if __name__ == "__main__":
    common.run(main)
