"""Detect overlapping visits for the same caregiver.

Two visits overlap when one starts before the other ends. By default the
EVV records are checked (clock-in to clock-out); use --source schedule to
check scheduled visits instead. EVV records without a clock-out are skipped
because their end time is unknown.

Output is CSV with one row per overlapping pair. Output columns:
caregiver_id, record_a, client_a, start_a, end_a, record_b, client_b,
start_b, end_b, overlap_minutes.

Input columns
-------------
--input with --source evv (default):
    evv_id, caregiver_id, client_id, clock_in, clock_out
--input with --source schedule:
    visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
"""

from collections import defaultdict

import common

FIELDNAMES = ["caregiver_id", "record_a", "client_a", "start_a", "end_a",
              "record_b", "client_b", "start_b", "end_b", "overlap_minutes"]
ID_FIELD = {"evv": "evv_id", "schedule": "visit_id"}


def find_overlaps(records, id_field, min_overlap_minutes=1):
    """Return one output row for each pair of overlapping records of a caregiver."""
    by_caregiver = defaultdict(list)
    for record in records:
        if record["end"] is not None:
            by_caregiver[record["caregiver_id"]].append(record)

    rows = []
    for caregiver_id in sorted(by_caregiver):
        visits = sorted(by_caregiver[caregiver_id], key=lambda r: (r["start"], r["end"], r[id_field]))
        for i, first in enumerate(visits):
            for second in visits[i + 1:]:
                if second["start"] >= first["end"]:
                    break
                minutes = common.minutes_between(second["start"], min(first["end"], second["end"]))
                if minutes < min_overlap_minutes:
                    continue
                rows.append({
                    "caregiver_id": caregiver_id,
                    "record_a": first[id_field],
                    "client_a": first["client_id"],
                    "start_a": common.format_datetime(first["start"]),
                    "end_a": common.format_datetime(first["end"]),
                    "record_b": second[id_field],
                    "client_b": second["client_id"],
                    "start_b": common.format_datetime(second["start"]),
                    "end_b": common.format_datetime(second["end"]),
                    "overlap_minutes": minutes,
                })
    return rows


def main(argv=None):
    parser = common.make_parser(__doc__)
    parser.add_argument("--input", required=True, metavar="CSV", help="EVV records file or scheduled visits file")
    parser.add_argument("--source", choices=sorted(ID_FIELD), default="evv",
                        help="type of the input file (default: evv)")
    parser.add_argument("--min-overlap-minutes", type=float, default=1, metavar="N",
                        help="ignore overlaps shorter than this many minutes (default: 1)")
    common.add_output_arguments(parser)
    args = parser.parse_args(argv)
    if args.min_overlap_minutes < 0:
        parser.error("--min-overlap-minutes must not be negative")

    records = common.load(args.source, args.input, args.strict)
    rows = find_overlaps(records, ID_FIELD[args.source], args.min_overlap_minutes)
    common.write_csv(rows, FIELDNAMES, args.output)
    common.note("overlapping pairs: %d" % len(rows))
    return 0


if __name__ == "__main__":
    common.run(main)
