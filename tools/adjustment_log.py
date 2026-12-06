"""Append and list documented adjustments in a CSV adjustment log.

Every correction made to a schedule, EVV record, timesheet or payroll entry
can be recorded here with who made it, when, why, and the value before and
after. The log is append-only: "add" writes one new row and never changes
existing rows; "list" reads the log and can filter it.

Commands
--------
add   append one adjustment and print its adjustment_id
list  print adjustments as CSV or JSON, optionally filtered

Log columns (created automatically by "add" when the log does not exist):
adjustment_id, logged_at, adjusted_by, caregiver_id, work_date, record_type,
field, value_before, value_after, reason_code, reference, note

Reason codes: MISSED_CLOCK_IN, MISSED_CLOCK_OUT, DEVICE_FAILURE,
SCHEDULE_CHANGE, CLIENT_CANCELLATION, TIMESHEET_CORRECTION,
PAYROLL_CORRECTION, DUPLICATE_ENTRY, OTHER (OTHER requires --note).
"""

import csv
import json
import os
import re
from datetime import datetime

import common

FIELDNAMES = ["adjustment_id", "logged_at", "adjusted_by", "caregiver_id", "work_date", "record_type",
              "field", "value_before", "value_after", "reason_code", "reference", "note"]
RECORD_TYPES = ["schedule", "evv", "timesheet", "payroll"]
REASON_CODES = ["MISSED_CLOCK_IN", "MISSED_CLOCK_OUT", "DEVICE_FAILURE", "SCHEDULE_CHANGE",
                "CLIENT_CANCELLATION", "TIMESHEET_CORRECTION", "PAYROLL_CORRECTION",
                "DUPLICATE_ENTRY", "OTHER"]
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S"


def read_log(path):
    """Read an adjustment log and return its rows as dicts."""
    return [row for _, row in common.read_rows(path, FIELDNAMES)]


def next_adjustment_id(rows):
    """Return the next ADJ-nnnn identifier after the highest one in rows."""
    highest = 0
    for row in rows:
        found = re.fullmatch(r"ADJ-(\d+)", row.get("adjustment_id", ""))
        if found:
            highest = max(highest, int(found.group(1)))
    return "ADJ-%04d" % (highest + 1)


def append_adjustment(path, entry):
    """Validate entry, append it to the log at path and return the stored row."""
    for name in ("adjusted_by", "caregiver_id", "field"):
        if not (entry.get(name) or "").strip():
            raise common.InputError("%s must not be blank" % name)
    if entry["record_type"] not in RECORD_TYPES:
        raise common.InputError("record_type must be one of: %s" % ", ".join(RECORD_TYPES))
    if entry["reason_code"] not in REASON_CODES:
        raise common.InputError("reason_code must be one of: %s" % ", ".join(REASON_CODES))
    try:
        work_date = common.parse_date(entry["work_date"]).isoformat()
    except ValueError as exc:
        raise common.InputError("work_date: %s" % exc)
    if entry["value_before"].strip() == entry["value_after"].strip():
        raise common.InputError("value_before and value_after are the same; nothing to record")
    if entry["reason_code"] == "OTHER" and not (entry.get("note") or "").strip():
        raise common.InputError("reason code OTHER requires a note")
    if entry.get("logged_at"):
        try:
            logged_at = common.parse_datetime(entry["logged_at"])
        except ValueError as exc:
            raise common.InputError("logged_at: %s" % exc)
    else:
        logged_at = datetime.now().replace(microsecond=0)

    exists = os.path.isfile(path) and os.path.getsize(path) > 0
    rows = read_log(path) if exists else []
    row = {name: (entry.get(name) or "").strip() for name in FIELDNAMES}
    row["adjustment_id"] = next_adjustment_id(rows)
    row["logged_at"] = logged_at.strftime(TIMESTAMP_FORMAT)
    row["work_date"] = work_date
    try:
        with open(path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDNAMES, lineterminator="\n")
            if not exists:
                writer.writeheader()
            writer.writerow(row)
    except OSError as exc:
        raise common.InputError("cannot write %s (%s)" % (path, exc))
    return row


def filter_rows(rows, caregiver_id=None, reason_code=None, record_type=None, since=None, until=None):
    """Return the rows that satisfy every filter given (work-date range is inclusive)."""
    selected = []
    for row in rows:
        if caregiver_id and row["caregiver_id"] != caregiver_id:
            continue
        if reason_code and row["reason_code"] != reason_code:
            continue
        if record_type and row["record_type"] != record_type:
            continue
        if since and row["work_date"] < since:
            continue
        if until and row["work_date"] > until:
            continue
        selected.append(row)
    return selected


def _date_argument(parser, value, name):
    if value is None:
        return None
    try:
        return common.parse_date(value).isoformat()
    except ValueError as exc:
        parser.error("%s: %s" % (name, exc))


def build_parser():
    parser = common.make_parser(__doc__)
    commands = parser.add_subparsers(dest="command", metavar="{add,list}")
    commands.required = True

    add = commands.add_parser("add", help="append one adjustment to the log")
    add.add_argument("--log", required=True, metavar="CSV", help="adjustment log file (created if missing)")
    add.add_argument("--adjusted-by", required=True, metavar="NAME", help="person recording the adjustment")
    add.add_argument("--caregiver-id", required=True, metavar="ID", help="caregiver the adjustment applies to")
    add.add_argument("--work-date", required=True, metavar="YYYY-MM-DD", help="date of the adjusted work")
    add.add_argument("--record-type", required=True, choices=RECORD_TYPES, help="which record was adjusted")
    add.add_argument("--field", required=True, metavar="NAME", help="field that was changed, e.g. clock_out")
    add.add_argument("--before", required=True, metavar="VALUE", help="value before the adjustment")
    add.add_argument("--after", required=True, metavar="VALUE", help="value after the adjustment")
    add.add_argument("--reason-code", required=True, choices=REASON_CODES, help="why the adjustment was made")
    add.add_argument("--reference", default="", metavar="TEXT",
                     help="related identifier, e.g. a queue_id, visit_id or evv_id")
    add.add_argument("--note", default="", metavar="TEXT", help="free-text explanation (required for OTHER)")
    add.add_argument("--logged-at", metavar="YYYY-MM-DDTHH:MM:SS",
                     help="timestamp to record (default: current local time)")

    show = commands.add_parser("list", help="list adjustments from the log")
    show.add_argument("--log", required=True, metavar="CSV", help="adjustment log file")
    show.add_argument("--caregiver-id", metavar="ID", help="only this caregiver")
    show.add_argument("--reason-code", choices=REASON_CODES, help="only this reason code")
    show.add_argument("--record-type", choices=RECORD_TYPES, help="only this record type")
    show.add_argument("--since", metavar="YYYY-MM-DD", help="only work dates on or after this date")
    show.add_argument("--until", metavar="YYYY-MM-DD", help="only work dates on or before this date")
    show.add_argument("--format", choices=["csv", "json"], default="csv", help="output format (default: csv)")
    show.add_argument("--output", "-o", metavar="PATH",
                      help="write the result to this file instead of standard output")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "add":
        row = append_adjustment(args.log, {
            "logged_at": args.logged_at,
            "adjusted_by": args.adjusted_by,
            "caregiver_id": args.caregiver_id,
            "work_date": args.work_date,
            "record_type": args.record_type,
            "field": args.field,
            "value_before": args.before,
            "value_after": args.after,
            "reason_code": args.reason_code,
            "reference": args.reference,
            "note": args.note,
        })
        print(row["adjustment_id"])
        common.note("recorded %s in %s" % (row["adjustment_id"], args.log))
        return 0

    rows = filter_rows(read_log(args.log), args.caregiver_id, args.reason_code, args.record_type,
                       _date_argument(parser, args.since, "--since"),
                       _date_argument(parser, args.until, "--until"))
    if args.format == "json":
        common.write_text(json.dumps(rows, indent=2), args.output)
    else:
        common.write_csv(rows, FIELDNAMES, args.output)
    common.note("adjustments listed: %d" % len(rows))
    return 0


if __name__ == "__main__":
    common.run(main)
