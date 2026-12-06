"""Shared helpers for the reconciliation tools.

This module holds the pieces every tool needs: the expected column names for
each input file, row-level checks, date and hour parsing, CSV loading and
output writing. It is imported by the tool scripts and is not a tool itself.

Input files and their required columns
--------------------------------------
schedule    visit_id, caregiver_id, client_id, scheduled_start, scheduled_end
evv         evv_id, caregiver_id, client_id, clock_in, clock_out
timesheets  caregiver_id, work_date, hours_reported
payroll     caregiver_id, pay_period_start, pay_period_end, hours_paid

Date-times are written as "YYYY-MM-DD HH:MM" (seconds and a "T" separator are
also accepted). Dates are written as "YYYY-MM-DD". Hours are decimal numbers.
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import sys
from datetime import datetime, timedelta

ERROR = "ERROR"
WARNING = "WARNING"

DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
)
DATE_FORMAT = "%Y-%m-%d"

COLUMNS = {
    "schedule": ["visit_id", "caregiver_id", "client_id", "scheduled_start", "scheduled_end"],
    "evv": ["evv_id", "caregiver_id", "client_id", "clock_in", "clock_out"],
    "timesheets": ["caregiver_id", "work_date", "hours_reported"],
    "payroll": ["caregiver_id", "pay_period_start", "pay_period_end", "hours_paid"],
}

ISSUE_FIELDNAMES = ["file", "row_number", "severity", "issue_code", "detail"]

LONG_DURATION = timedelta(hours=16)


class InputError(Exception):
    """Raised when an input file cannot be used."""


class MissingColumnsError(InputError):
    """Raised when an input file lacks one or more required columns."""


# --------------------------------------------------------------------------
# Parsing and formatting
# --------------------------------------------------------------------------

def parse_datetime(text):
    """Parse a date-time string, raising ValueError when it is not valid."""
    text = (text or "").strip()
    for fmt in DATETIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError("'%s' is not a valid date-time (expected YYYY-MM-DD HH:MM)" % text)


def parse_date(text):
    """Parse a YYYY-MM-DD date string, raising ValueError when it is not valid."""
    text = (text or "").strip()
    try:
        return datetime.strptime(text, DATE_FORMAT).date()
    except ValueError:
        raise ValueError("'%s' is not a valid date (expected YYYY-MM-DD)" % text)


def parse_hours(text):
    """Parse a decimal number of hours, raising ValueError when it is not a finite number."""
    text = (text or "").strip()
    try:
        value = float(text)
    except ValueError:
        raise ValueError("'%s' is not a number" % text)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("'%s' is not a finite number" % text)
    return value


def format_datetime(value):
    """Format a datetime as YYYY-MM-DD HH:MM, or an empty string for None."""
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def format_hours(value):
    """Format hours with two decimals."""
    return "%.2f" % round(value + 0.0, 2)


def duration_hours(record):
    """Hours between start and end of a visit record; 0 when there is no end time."""
    if record.get("end") is None:
        return 0.0
    return (record["end"] - record["start"]).total_seconds() / 3600.0


def minutes_between(earlier, later):
    """Whole minutes from earlier to later (negative when later precedes earlier)."""
    return int(round((later - earlier).total_seconds() / 60.0))


# --------------------------------------------------------------------------
# Row checks: each returns (record, issues) where issues are
# (severity, issue_code, detail) tuples.
# --------------------------------------------------------------------------

def _require(row, columns, issues):
    for column in columns:
        if not row.get(column):
            issues.append((ERROR, "MISSING_VALUE", "%s is blank" % column))


def _datetime_field(row, column, issues):
    text = row.get(column, "")
    if not text:
        issues.append((ERROR, "MISSING_VALUE", "%s is blank" % column))
        return None
    try:
        return parse_datetime(text)
    except ValueError as exc:
        issues.append((ERROR, "BAD_DATETIME", "%s: %s" % (column, exc)))
        return None


def _date_field(row, column, issues):
    text = row.get(column, "")
    if not text:
        issues.append((ERROR, "MISSING_VALUE", "%s is blank" % column))
        return None
    try:
        return parse_date(text)
    except ValueError as exc:
        issues.append((ERROR, "BAD_DATE", "%s: %s" % (column, exc)))
        return None


def _hours_field(row, column, issues, maximum=None):
    text = row.get(column, "")
    if not text:
        issues.append((ERROR, "MISSING_VALUE", "%s is blank" % column))
        return None
    try:
        value = parse_hours(text)
    except ValueError as exc:
        issues.append((ERROR, "BAD_HOURS", "%s: %s" % (column, exc)))
        return None
    if value < 0:
        issues.append((ERROR, "NEGATIVE_HOURS", "%s is negative (%s)" % (column, text)))
        return None
    if maximum is not None and value > maximum:
        issues.append((ERROR, "HOURS_OUT_OF_RANGE", "%s is over %g (%s)" % (column, maximum, text)))
        return None
    return value


def _check_span(start, end, start_name, end_name, issues):
    if start is None or end is None:
        return
    if end <= start:
        issues.append((ERROR, "END_NOT_AFTER_START", "%s is not after %s" % (end_name, start_name)))
    elif end - start > LONG_DURATION:
        issues.append((WARNING, "LONG_DURATION", "duration is over 16 hours"))


def _check_schedule(row):
    issues = []
    _require(row, ["visit_id", "caregiver_id", "client_id"], issues)
    start = _datetime_field(row, "scheduled_start", issues)
    end = _datetime_field(row, "scheduled_end", issues)
    _check_span(start, end, "scheduled_start", "scheduled_end", issues)
    record = {
        "visit_id": row.get("visit_id", ""),
        "caregiver_id": row.get("caregiver_id", ""),
        "client_id": row.get("client_id", ""),
        "start": start,
        "end": end,
    }
    return record, issues


def _check_evv(row):
    issues = []
    _require(row, ["evv_id", "caregiver_id", "client_id"], issues)
    start = _datetime_field(row, "clock_in", issues)
    end = None
    if row.get("clock_out", ""):
        end = _datetime_field(row, "clock_out", issues)
        _check_span(start, end, "clock_in", "clock_out", issues)
    else:
        issues.append((WARNING, "MISSING_CLOCK_OUT", "clock_out is blank; the visit counts as 0 verified hours"))
    record = {
        "evv_id": row.get("evv_id", ""),
        "caregiver_id": row.get("caregiver_id", ""),
        "client_id": row.get("client_id", ""),
        "start": start,
        "end": end,
    }
    return record, issues


def _check_timesheet(row):
    issues = []
    _require(row, ["caregiver_id"], issues)
    work_date = _date_field(row, "work_date", issues)
    hours = _hours_field(row, "hours_reported", issues, maximum=24)
    record = {"caregiver_id": row.get("caregiver_id", ""), "work_date": work_date, "hours": hours}
    return record, issues


def _check_payroll(row):
    issues = []
    _require(row, ["caregiver_id"], issues)
    start = _date_field(row, "pay_period_start", issues)
    end = _date_field(row, "pay_period_end", issues)
    if start is not None and end is not None and end < start:
        issues.append((ERROR, "END_NOT_AFTER_START", "pay_period_end is before pay_period_start"))
    hours = _hours_field(row, "hours_paid", issues)
    record = {
        "caregiver_id": row.get("caregiver_id", ""),
        "period_start": start,
        "period_end": end,
        "hours": hours,
    }
    return record, issues


_SPECS = {
    "schedule": (_check_schedule, lambda r: r["visit_id"], "DUPLICATE_VISIT_ID"),
    "evv": (_check_evv, lambda r: r["evv_id"], "DUPLICATE_EVV_ID"),
    "timesheets": (_check_timesheet, lambda r: (r["caregiver_id"], r["work_date"]), "DUPLICATE_TIMESHEET_ENTRY"),
    "payroll": (
        _check_payroll,
        lambda r: (r["caregiver_id"], r["period_start"], r["period_end"]),
        "DUPLICATE_PAYROLL_ENTRY",
    ),
}


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

def read_rows(path, required):
    """Read a CSV file and return a list of (row_number, row_dict).

    Row numbers are line numbers in the file (the header is line 1). Values are
    stripped of surrounding whitespace and fully blank lines are ignored.
    """
    if not os.path.isfile(path):
        raise InputError("file not found: %s" % path)
    rows = []
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            header = [(name or "").strip() for name in (reader.fieldnames or [])]
            if not header:
                raise InputError("%s: file is empty or has no header row" % path)
            missing = [name for name in required if name not in header]
            if missing:
                raise MissingColumnsError(
                    "%s: missing required column(s): %s" % (path, ", ".join(missing))
                )
            for row in reader:
                clean = {}
                for key, value in row.items():
                    if key is None:
                        continue
                    clean[key.strip()] = (value or "").strip()
                if any(clean.values()):
                    rows.append((reader.line_num, clean))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise InputError("%s: cannot read file (%s)" % (path, exc))
    return rows


def scan(kind, path):
    """Read and check one input file.

    Returns (records, issues). Rows with an ERROR issue (including repeated
    keys after the first occurrence) are left out of records. Each issue is a
    dict with the keys in ISSUE_FIELDNAMES.
    """
    check, key_of, duplicate_code = _SPECS[kind]
    name = os.path.basename(path)
    records, issues, seen = [], [], {}
    for row_number, row in read_rows(path, COLUMNS[kind]):
        record, found = check(row)
        if not any(severity == ERROR for severity, _, _ in found):
            key = key_of(record)
            if key in seen:
                found.append((ERROR, duplicate_code, "same key as row %d; first occurrence is kept" % seen[key]))
            else:
                seen[key] = row_number
                record["row_number"] = row_number
                records.append(record)
        for severity, code, detail in found:
            issues.append({
                "file": name,
                "row_number": row_number,
                "severity": severity,
                "issue_code": code,
                "detail": detail,
            })
    return records, issues


def load(kind, path, strict=False, issues_out=None):
    """Load the usable records of one input file.

    Rows with errors are skipped with a warning on stderr, or cause an
    InputError when strict is true. When issues_out is a list, all issues found
    are appended to it.
    """
    records, issues = scan(kind, path)
    if issues_out is not None:
        issues_out.extend(issues)
    errors = [issue for issue in issues if issue["severity"] == ERROR]
    if errors:
        first = errors[0]
        count = len({issue["row_number"] for issue in errors})
        if strict:
            raise InputError("%s: %d invalid row(s), first at row %s: %s (%s); fix the file or run without --strict"
                             % (path, count, first["row_number"], first["issue_code"], first["detail"]))
        note("warning: %s: %d invalid row(s) skipped (run validate_inputs.py for details)" % (path, count))
    return records


# --------------------------------------------------------------------------
# Command-line and output helpers
# --------------------------------------------------------------------------

def make_parser(doc):
    """Build an argument parser that shows the module docstring as help text."""
    return argparse.ArgumentParser(
        description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)


def add_output_arguments(parser, strict=True):
    """Add the --output and --strict options shared by the tools."""
    parser.add_argument("--output", "-o", metavar="PATH",
                        help="write the result to this file instead of standard output")
    if strict:
        parser.add_argument("--strict", action="store_true",
                            help="stop with an error if any input row is invalid "
                                 "(default: skip invalid rows with a warning)")


def note(message):
    """Print a message for the operator on stderr."""
    print(message, file=sys.stderr)


def _open_output(output):
    try:
        folder = os.path.dirname(os.path.abspath(output))
        os.makedirs(folder, exist_ok=True)
        return open(output, "w", newline="", encoding="utf-8")
    except OSError as exc:
        raise InputError("cannot write %s (%s)" % (output, exc))


def write_csv(rows, fieldnames, output=None):
    """Write dict rows as CSV to a file, or to standard output when output is None."""
    handle = _open_output(output) if output else sys.stdout
    try:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    finally:
        if output:
            handle.close()


def write_text(text, output=None):
    """Write text to a file, or to standard output when output is None."""
    if not text.endswith("\n"):
        text += "\n"
    if output:
        with _open_output(output) as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)


def run(main):
    """Run a tool's main function and turn InputError into a clear non-zero exit."""
    try:
        code = main()
    except InputError as exc:
        note("error: %s" % exc)
        sys.exit(2)
    sys.exit(code or 0)
