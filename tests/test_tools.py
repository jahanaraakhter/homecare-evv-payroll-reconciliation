"""Run every tool on the sample data and check that the output is sensible.

Run from the repository root with:
    python -m unittest discover -s tests
"""

import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
SAMPLE = os.path.join(ROOT, "sample_data")
SCHEDULE = os.path.join(SAMPLE, "schedule.csv")
EVV = os.path.join(SAMPLE, "evv.csv")
TIMESHEETS = os.path.join(SAMPLE, "timesheets.csv")
PAYROLL = os.path.join(SAMPLE, "payroll.csv")
ALL_INPUTS = ["--schedule", SCHEDULE, "--evv", EVV, "--timesheets", TIMESHEETS, "--payroll", PAYROLL]

TOOL_NAMES = [
    "validate_inputs", "match_visits", "compare_evv_timesheet", "compare_timesheet_payroll",
    "detect_overlaps", "check_visit_timing", "check_weekly_overtime", "build_discrepancy_queue",
    "adjustment_log", "summary_report",
]


def run_script(path, *args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, path] + list(args), cwd=ROOT, env=env,
                          capture_output=True, text=True)


def run_tool(name, *args):
    return run_script(os.path.join(TOOLS, name + ".py"), *args)


def parse_csv(text):
    return list(csv.DictReader(io.StringIO(text)))


def count(rows, field, value):
    return sum(1 for row in rows if row[field] == value)


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def rows(self, name, *args, expected_code=0):
        result = run_tool(name, *args)
        self.assertEqual(result.returncode, expected_code, result.stderr)
        return parse_csv(result.stdout)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", newline="", encoding="utf-8") as handle:
            handle.write(text)
        return path


class GeneralTests(ToolTestCase):
    def test_exactly_ten_tools(self):
        scripts = sorted(name[:-3] for name in os.listdir(TOOLS)
                         if name.endswith(".py") and name != "common.py")
        self.assertEqual(scripts, sorted(TOOL_NAMES))

    def test_help_works_for_every_tool(self):
        for name in TOOL_NAMES:
            result = run_tool(name, "--help")
            self.assertEqual(result.returncode, 0, name)
            self.assertIn("usage:", result.stdout, name)

    def test_sample_data_is_reproducible(self):
        result = run_script(os.path.join(ROOT, "generate_sample_data.py"), "--output-dir", self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("schedule.csv", "evv.csv", "timesheets.csv", "payroll.csv"):
            with open(os.path.join(self.tmp, name), "rb") as new, open(os.path.join(SAMPLE, name), "rb") as old:
                self.assertEqual(new.read().replace(b"\r\n", b"\n"), old.read().replace(b"\r\n", b"\n"), name)

    def test_missing_file_fails_clearly(self):
        result = run_tool("match_visits", "--schedule", os.path.join(self.tmp, "nope.csv"), "--evv", EVV)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("file not found", result.stderr)

    def test_missing_column_fails_clearly(self):
        bad = self.write("evv.csv", "evv_id,caregiver_id,clock_in,clock_out\nE1,CG1,2026-03-02 08:00,2026-03-02 09:00\n")
        result = run_tool("check_weekly_overtime", "--evv", bad)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing required column", result.stderr)
        self.assertIn("client_id", result.stderr)

    def test_strict_rejects_invalid_rows(self):
        result = run_tool("match_visits", "--schedule", SCHEDULE, "--evv", EVV, "--strict")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid row", result.stderr)

    def test_output_option_writes_file(self):
        out = os.path.join(self.tmp, "overtime.csv")
        result = run_tool("check_weekly_overtime", "--evv", EVV, "--output", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        with open(out, newline="", encoding="utf-8") as handle:
            self.assertGreater(len(list(csv.DictReader(handle))), 0)


class CheckTests(ToolTestCase):
    def test_validate_inputs(self):
        rows = self.rows("validate_inputs", *ALL_INPUTS, expected_code=1)
        codes = {row["issue_code"] for row in rows}
        for expected in ("DUPLICATE_VISIT_ID", "DUPLICATE_EVV_ID", "DUPLICATE_TIMESHEET_ENTRY",
                         "DUPLICATE_PAYROLL_ENTRY", "BAD_DATETIME", "BAD_HOURS",
                         "END_NOT_AFTER_START", "MISSING_CLOCK_OUT"):
            self.assertIn(expected, codes)
        self.assertEqual({row["file"] for row in rows},
                         {"schedule.csv", "evv.csv", "timesheets.csv", "payroll.csv"})

    def test_validate_inputs_clean_file_and_missing_columns(self):
        good = self.write("payroll.csv", "caregiver_id,pay_period_start,pay_period_end,hours_paid\n"
                                         "CG1,2026-03-02,2026-03-15,70\n")
        self.assertEqual(self.rows("validate_inputs", "--payroll", good), [])
        bad = self.write("timesheets.csv", "caregiver_id,date,hours\nCG1,2026-03-02,7\n")
        rows = self.rows("validate_inputs", "--timesheets", bad, expected_code=1)
        self.assertEqual([row["issue_code"] for row in rows], ["MISSING_COLUMNS"])

    def test_match_visits(self):
        rows = self.rows("match_visits", "--schedule", SCHEDULE, "--evv", EVV)
        self.assertEqual(count(rows, "status", "MATCHED"), 234)
        self.assertEqual(count(rows, "status", "MISSED"), 6)
        self.assertEqual(count(rows, "status", "UNSCHEDULED"), 3)
        for row in rows:
            self.assertEqual(bool(row["visit_id"]), row["status"] != "UNSCHEDULED")
            self.assertEqual(bool(row["evv_id"]), row["status"] != "MISSED")
        evv_ids = [row["evv_id"] for row in rows if row["evv_id"]]
        self.assertEqual(len(evv_ids), len(set(evv_ids)))

    def test_match_visits_window(self):
        schedule = self.write("s.csv", "visit_id,caregiver_id,client_id,scheduled_start,scheduled_end\n"
                                       "V1,CG1,CL1,2026-03-02 08:00,2026-03-02 10:00\n")
        evv = self.write("e.csv", "evv_id,caregiver_id,client_id,clock_in,clock_out\n"
                                  "E1,CG1,CL1,2026-03-02 09:00,2026-03-02 11:00\n")
        rows = self.rows("match_visits", "--schedule", schedule, "--evv", evv)
        self.assertEqual([row["status"] for row in rows], ["MATCHED"])
        self.assertEqual(rows[0]["start_offset_minutes"], "60")
        rows = self.rows("match_visits", "--schedule", schedule, "--evv", evv, "--window-minutes", "30")
        self.assertEqual(sorted(row["status"] for row in rows), ["MISSED", "UNSCHEDULED"])

    def test_compare_evv_timesheet(self):
        rows = self.rows("compare_evv_timesheet", "--evv", EVV, "--timesheets", TIMESHEETS)
        statuses = {row["status"] for row in rows}
        self.assertEqual(statuses, {"WITHIN_TOLERANCE", "OVER_TOLERANCE", "TIMESHEET_WITHOUT_EVV",
                                    "EVV_WITHOUT_TIMESHEET"})
        self.assertGreater(count(rows, "status", "WITHIN_TOLERANCE"), len(rows) / 2)
        for row in rows:
            if row["status"] == "WITHIN_TOLERANCE":
                self.assertLessEqual(abs(float(row["difference"])), 0.25)
            elif row["status"] == "OVER_TOLERANCE":
                self.assertGreater(abs(float(row["difference"])), 0.25)
        wide = self.rows("compare_evv_timesheet", "--evv", EVV, "--timesheets", TIMESHEETS, "--tolerance", "24")
        self.assertEqual(count(wide, "status", "OVER_TOLERANCE"), 0)
        flagged = self.rows("compare_evv_timesheet", "--evv", EVV, "--timesheets", TIMESHEETS, "--only-flagged")
        self.assertEqual(len(flagged), len(rows) - count(rows, "status", "WITHIN_TOLERANCE"))

    def test_compare_timesheet_payroll(self):
        rows = self.rows("compare_timesheet_payroll", "--timesheets", TIMESHEETS, "--payroll", PAYROLL)
        by_key = {(row["caregiver_id"], row["pay_period_start"]): row for row in rows}
        self.assertEqual(by_key[("CG002", "2026-03-02")]["status"], "OVERPAID")
        self.assertEqual(by_key[("CG002", "2026-03-02")]["difference"], "2.00")
        self.assertEqual(by_key[("CG004", "2026-03-16")]["status"], "UNDERPAID")
        self.assertEqual(by_key[("CG004", "2026-03-16")]["difference"], "-1.50")
        self.assertEqual(by_key[("CG006", "2026-03-16")]["status"], "TIMESHEET_NOT_IN_PAYROLL")
        self.assertEqual(count(rows, "status", "AGREES"), 9)

    def test_detect_overlaps(self):
        rows = self.rows("detect_overlaps", "--input", EVV)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertGreater(int(row["overlap_minutes"]), 0)
            self.assertLess(row["start_b"], row["end_a"])
            self.assertNotEqual(row["record_a"], row["record_b"])
        self.assertEqual(self.rows("detect_overlaps", "--input", SCHEDULE, "--source", "schedule"), [])

    def test_check_visit_timing(self):
        rows = self.rows("check_visit_timing", "--schedule", SCHEDULE, "--evv", EVV)
        flags = {row["flag"] for row in rows}
        self.assertEqual(flags, {"LATE_CLOCK_IN", "EARLY_CLOCK_OUT", "SHORT_VISIT", "MISSING_CLOCK_OUT"})
        self.assertEqual(count(rows, "flag", "LATE_CLOCK_IN"), 8)
        self.assertEqual(count(rows, "flag", "MISSING_CLOCK_OUT"), 3)
        for row in rows:
            if row["flag"] in ("LATE_CLOCK_IN", "EARLY_CLOCK_OUT"):
                self.assertGreater(int(row["minutes"]), 10)
        strict = self.rows("check_visit_timing", "--schedule", SCHEDULE, "--evv", EVV, "--grace-minutes", "0")
        self.assertGreater(len(strict), len(rows))

    def test_check_weekly_overtime(self):
        rows = self.rows("check_weekly_overtime", "--evv", EVV, "--only-flagged")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["caregiver_id"], rows[0]["week_start"]), ("CG003", "2026-03-09"))
        self.assertGreater(float(rows[0]["verified_hours"]), 40)
        self.assertAlmostEqual(float(rows[0]["overtime_hours"]), float(rows[0]["verified_hours"]) - 40, places=2)
        every = self.rows("check_weekly_overtime", "--evv", EVV)
        self.assertEqual(len(every), 24)
        low = self.rows("check_weekly_overtime", "--evv", EVV, "--threshold", "20", "--only-flagged")
        self.assertGreater(len(low), 1)

    def test_build_discrepancy_queue(self):
        rows = self.rows("build_discrepancy_queue", *ALL_INPUTS)
        reasons = {row["reason_code"] for row in rows}
        for expected in ("MISSED_VISIT", "UNSCHEDULED_VISIT", "HOURS_MISMATCH", "TIMESHEET_WITHOUT_EVV",
                         "EVV_WITHOUT_TIMESHEET", "PAYROLL_OVERPAID", "PAYROLL_UNDERPAID",
                         "TIMESHEET_NOT_IN_PAYROLL", "OVERLAPPING_VISITS", "LATE_CLOCK_IN",
                         "EARLY_CLOCK_OUT", "SHORT_VISIT", "MISSING_CLOCK_OUT", "WEEKLY_OVERTIME",
                         "DATA_DUPLICATE_VISIT_ID", "DATA_BAD_DATETIME"):
            self.assertIn(expected, reasons)
        order = [["HIGH", "MEDIUM", "LOW"].index(row["severity"]) for row in rows]
        self.assertEqual(order, sorted(order))
        self.assertEqual([row["queue_id"] for row in rows], ["Q%04d" % n for n in range(1, len(rows) + 1)])
        self.assertTrue(all(row["status"] == "OPEN" and row["detail"] for row in rows))
        self.assertEqual(count(rows, "reason_code", "MISSED_VISIT"), 6)
        high = self.rows("build_discrepancy_queue", *ALL_INPUTS, "--min-severity", "HIGH")
        self.assertEqual(len(high), count(rows, "severity", "HIGH"))

    def test_adjustment_log(self):
        log = os.path.join(self.tmp, "adjustments.csv")
        common_args = ["--log", log, "--adjusted-by", "Scheduler A", "--work-date", "2026-03-10"]
        first = run_tool("adjustment_log", "add", *common_args, "--caregiver-id", "CG006",
                         "--record-type", "evv", "--field", "clock_out", "--before", "",
                         "--after", "2026-03-10 11:30", "--reason-code", "MISSED_CLOCK_OUT",
                         "--reference", "Q0004", "--logged-at", "2026-03-30T09:15:00")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout.strip(), "ADJ-0001")
        second = run_tool("adjustment_log", "add", *common_args, "--caregiver-id", "CG002",
                          "--record-type", "payroll", "--field", "hours_paid", "--before", "62.00",
                          "--after", "60.00", "--reason-code", "PAYROLL_CORRECTION")
        self.assertEqual(second.stdout.strip(), "ADJ-0002")

        rows = self.rows("adjustment_log", "list", "--log", log)
        self.assertEqual([row["adjustment_id"] for row in rows], ["ADJ-0001", "ADJ-0002"])
        self.assertEqual(rows[0]["logged_at"], "2026-03-30T09:15:00")
        self.assertEqual((rows[1]["value_before"], rows[1]["value_after"]), ("62.00", "60.00"))
        self.assertTrue(rows[1]["logged_at"])

        result = run_tool("adjustment_log", "list", "--log", log, "--caregiver-id", "CG002", "--format", "json")
        listed = json.loads(result.stdout)
        self.assertEqual([row["adjustment_id"] for row in listed], ["ADJ-0002"])

        same = run_tool("adjustment_log", "add", *common_args, "--caregiver-id", "CG002",
                        "--record-type", "timesheet", "--field", "hours_reported", "--before", "7",
                        "--after", "7", "--reason-code", "TIMESHEET_CORRECTION")
        self.assertNotEqual(same.returncode, 0)
        other = run_tool("adjustment_log", "add", *common_args, "--caregiver-id", "CG002",
                         "--record-type", "timesheet", "--field", "hours_reported", "--before", "7",
                         "--after", "6", "--reason-code", "OTHER")
        self.assertNotEqual(other.returncode, 0)
        self.assertIn("note", other.stderr)
        self.assertEqual(len(self.rows("adjustment_log", "list", "--log", log)), 2)
        missing = run_tool("adjustment_log", "list", "--log", os.path.join(self.tmp, "none.csv"))
        self.assertNotEqual(missing.returncode, 0)

    def test_summary_report(self):
        result = run_tool("summary_report", *ALL_INPUTS, "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        visits = summary["visits"]
        self.assertEqual(visits["scheduled"], 240)
        self.assertEqual(visits["matched"] + visits["missed"], visits["scheduled"])
        self.assertAlmostEqual(visits["match_rate"], visits["matched"] / visits["scheduled"], places=4)
        for section in ("evv_vs_timesheet", "timesheet_vs_payroll"):
            self.assertGreater(summary[section]["agreement_rate"], 0)
            self.assertLess(summary[section]["agreement_rate"], 1)
        queue = summary["discrepancy_queue"]
        self.assertEqual(sum(queue["by_severity"].values()), queue["total"])
        self.assertEqual(sum(queue["by_reason_code"].values()), queue["total"])
        self.assertEqual(queue["total"], len(self.rows("build_discrepancy_queue", *ALL_INPUTS)))
        self.assertEqual(summary["weekly_overtime"]["weeks_over_threshold"], 1)
        self.assertEqual(summary["input_quality"]["schedule"]["rows_with_errors"], 3)
        self.assertNotIn("adjustments", summary)

        log = os.path.join(self.tmp, "adjustments.csv")
        added = run_tool("adjustment_log", "add", "--log", log, "--adjusted-by", "Scheduler A",
                         "--caregiver-id", "CG001", "--work-date", "2026-03-04", "--record-type", "timesheet",
                         "--field", "hours_reported", "--before", "5.00", "--after", "2.00",
                         "--reason-code", "TIMESHEET_CORRECTION")
        self.assertEqual(added.returncode, 0, added.stderr)
        out = os.path.join(self.tmp, "summary.md")
        result = run_tool("summary_report", *ALL_INPUTS, "--adjustment-log", log, "--output", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(out, encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("# Reconciliation summary"))
        self.assertIn("| Scheduled visits matched to EVV | 234 | 240 | 97.5% |", text)
        self.assertIn("## Documented adjustments", text)
        self.assertIn("| TIMESHEET_CORRECTION | 1 |", text)


if __name__ == "__main__":
    unittest.main()
