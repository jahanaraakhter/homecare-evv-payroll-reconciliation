"""Generate the synthetic sample data used by the README and the tests.

Writes schedule.csv, evv.csv, timesheets.csv and payroll.csv into sample_data/
(or the folder given with --output-dir). A fixed random seed makes the output
identical on every run. All identifiers are made up; no real client, patient
or employee data is involved.

The data covers six caregivers over four weeks (two two-week pay periods) and
deliberately contains discrepancies so that every tool has something to find:
missed and unscheduled visits, late clock-ins, early clock-outs, short visits,
missing clock-outs, overlapping visits, a week over 40 hours, padded and
missing timesheet entries, payroll differences, a missing payroll row, and a
few invalid or duplicate rows in each file.
"""

import argparse
import csv
import os
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta

SEED = 20260302
FIRST_DAY = date(2026, 3, 2)  # a Monday
WEEKS = 4
CAREGIVERS = ["CG%03d" % n for n in range(1, 7)]
CLIENTS = ["CL%03d" % n for n in range(1, 13)]
PAY_PERIODS = [(FIRST_DAY, FIRST_DAY + timedelta(days=13)),
               (FIRST_DAY + timedelta(days=14), FIRST_DAY + timedelta(days=27))]
OVERTIME_CAREGIVER, OVERTIME_WEEK = "CG003", 1

MORNING_STARTS = [time(8, 0), time(8, 30), time(9, 0)]
MORNING_HOURS = [2.0, 3.0, 3.5]
AFTERNOON_STARTS = [time(13, 0), time(13, 30), time(14, 0)]
AFTERNOON_HOURS = [2.0, 3.0, 4.0]


def stamp(value):
    return value.strftime("%Y-%m-%d %H:%M")


def quarter(hours):
    return round(hours * 4) / 4.0


def build_schedule(rng):
    visits = []
    for index, caregiver in enumerate(CAREGIVERS):
        for week in range(WEEKS):
            for weekday in range(5):
                day = FIRST_DAY + timedelta(days=7 * week + weekday)
                if caregiver == OVERTIME_CAREGIVER and week == OVERTIME_WEEK:
                    slots = [(time(7, 30), 4.5), (time(13, 0), 4.5)]
                else:
                    slots = [(rng.choice(MORNING_STARTS), rng.choice(MORNING_HOURS)),
                             (rng.choice(AFTERNOON_STARTS), rng.choice(AFTERNOON_HOURS))]
                for slot, (start_time, hours) in enumerate(slots):
                    start = datetime.combine(day, start_time)
                    visits.append({
                        "caregiver_id": caregiver,
                        "client_id": CLIENTS[index + 6 * slot],
                        "start": start,
                        "end": start + timedelta(hours=hours),
                        "morning": slot == 0,
                    })
    visits.sort(key=lambda v: (v["start"], v["caregiver_id"]))
    for number, visit in enumerate(visits, start=1):
        visit["visit_id"] = "V%04d" % number
    return visits


def assign_discrepancies(rng, visits):
    """Pick which visits get which seeded problem. Returns {visit_id: kind}."""
    by_day = defaultdict(dict)
    for visit in visits:
        by_day[(visit["caregiver_id"], visit["start"].date())]["am" if visit["morning"] else "pm"] = visit

    kinds = {}
    normal_days = sorted(key for key in by_day
                         if not (key[0] == OVERTIME_CAREGIVER
                                 and (key[1] - FIRST_DAY).days // 7 == OVERTIME_WEEK))
    overlap_days = rng.sample(normal_days, 2)
    reserved = set()
    for key in overlap_days:
        kinds[by_day[key]["am"]["visit_id"]] = "overlap"
        reserved.update(v["visit_id"] for v in by_day[key].values())

    pool = [v["visit_id"] for v in visits if v["visit_id"] not in reserved]
    rng.shuffle(pool)
    plan = [("missed", 6), ("late", 8), ("early", 6), ("short", 4), ("no_clock_out", 3)]
    position = 0
    for kind, count in plan:
        for visit_id in pool[position:position + count]:
            kinds[visit_id] = kind
        position += count
    return kinds, by_day


def build_evv(rng, visits, kinds, by_day):
    """Create EVV records and the hours each caregiver would report per day."""
    records = []
    worked = defaultdict(float)
    for visit in visits:
        kind = kinds.get(visit["visit_id"])
        key = (visit["caregiver_id"], visit["start"].date())
        scheduled_hours = (visit["end"] - visit["start"]).total_seconds() / 3600.0
        if kind == "missed":
            if rng.random() < 0.5:
                worked[key] += scheduled_hours  # hours claimed although no EVV record exists
            continue
        clock_in = visit["start"] + timedelta(minutes=rng.randint(-5, 5))
        clock_out = visit["end"] + timedelta(minutes=rng.randint(-5, 5))
        if kind == "late":
            clock_in = visit["start"] + timedelta(minutes=rng.randint(15, 45))
        elif kind == "early":
            clock_out = visit["end"] - timedelta(minutes=rng.randint(15, 40))
        elif kind == "short":
            clock_out = clock_in + (visit["end"] - visit["start"]) / 2
        elif kind == "overlap":
            clock_out = by_day[key]["pm"]["start"] + timedelta(minutes=rng.randint(15, 30))
        elif kind == "no_clock_out":
            clock_out = None

        if kind in ("no_clock_out", "overlap"):
            worked[key] += scheduled_hours
        else:
            worked[key] += (clock_out - clock_in).total_seconds() / 3600.0
        records.append({"caregiver_id": visit["caregiver_id"], "client_id": visit["client_id"],
                        "clock_in": clock_in, "clock_out": clock_out})

    # Unscheduled Saturday visits: the first two are reported on the timesheet, the third is not.
    extras = [("CG001", 5, True), ("CG004", 12, True), ("CG005", 19, False)]
    for caregiver, day_offset, reported in extras:
        day = FIRST_DAY + timedelta(days=day_offset)
        clock_in = datetime.combine(day, time(10, 0)) + timedelta(minutes=rng.randint(0, 20))
        clock_out = clock_in + timedelta(minutes=rng.randint(100, 150))
        records.append({"caregiver_id": caregiver, "client_id": rng.choice(CLIENTS),
                        "clock_in": clock_in, "clock_out": clock_out})
        if reported:
            worked[(caregiver, day)] += (clock_out - clock_in).total_seconds() / 3600.0

    records.sort(key=lambda r: (r["clock_in"], r["caregiver_id"]))
    for number, record in enumerate(records, start=1):
        record["evv_id"] = "E%04d" % number
    return records, worked


def build_timesheets(rng, worked):
    hours = {key: quarter(value) for key, value in worked.items() if quarter(value) > 0}
    keys = sorted(hours)
    chosen = rng.sample(keys, 9)
    for key, extra in zip(chosen[:6], [0.5, 1.0, 1.5, 0.5, 1.0, 2.0]):
        hours[key] += extra  # padded entries
    for key in chosen[6:]:
        del hours[key]  # missing entries
    hours[("CG002", FIRST_DAY + timedelta(days=13))] = 4.0  # Sunday entry with no EVV record
    return hours


def build_payroll(timesheet_hours):
    totals = defaultdict(float)
    for (caregiver, day), hours in timesheet_hours.items():
        for start, end in PAY_PERIODS:
            if start <= day <= end:
                totals[(caregiver, start, end)] += hours
    totals[("CG002",) + PAY_PERIODS[0]] += 2.0   # overpaid
    totals[("CG004",) + PAY_PERIODS[1]] -= 1.5   # underpaid
    del totals[("CG006",) + PAY_PERIODS[1]]      # timesheet hours never paid
    return totals


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return len(rows)


def generate(output_dir):
    rng = random.Random(SEED)
    visits = build_schedule(rng)
    kinds, by_day = assign_discrepancies(rng, visits)
    evv, worked = build_evv(rng, visits, kinds, by_day)
    timesheet_hours = build_timesheets(rng, worked)
    payroll = build_payroll(timesheet_hours)

    schedule_rows = [[v["visit_id"], v["caregiver_id"], v["client_id"], stamp(v["start"]), stamp(v["end"])]
                     for v in visits]
    schedule_rows.append(list(schedule_rows[10]))                                        # duplicate visit_id
    schedule_rows.append(["V9001", "CG001", "CL001", "2026-03-32 09:00", "2026-03-32 11:00"])  # invalid date
    schedule_rows.append(["V9002", "CG002", "CL002", "2026-03-10 15:00", "2026-03-10 13:00"])  # end before start

    evv_rows = [[r["evv_id"], r["caregiver_id"], r["client_id"], stamp(r["clock_in"]),
                 stamp(r["clock_out"]) if r["clock_out"] else ""] for r in evv]
    evv_rows.append(list(evv_rows[25]))                                                  # duplicate evv_id
    evv_rows.append(["E9001", "CG003", "CL003", "03/14/2026 9am", "2026-03-14 12:00"])   # invalid clock_in

    timesheet_rows = [[caregiver, day.isoformat(), "%.2f" % hours]
                      for (caregiver, day), hours in sorted(timesheet_hours.items(), key=lambda i: (i[0][1], i[0][0]))]
    first = timesheet_rows[40]
    timesheet_rows.append([first[0], first[1], "%.2f" % (float(first[2]) + 1)])          # duplicate caregiver/day
    timesheet_rows.append(["CG005", "2026-03-22", "eight"])                              # hours not a number

    payroll_rows = [[caregiver, start.isoformat(), end.isoformat(), "%.2f" % hours]
                    for (caregiver, start, end), hours in sorted(payroll.items(), key=lambda i: (i[0][1], i[0][0]))]
    payroll_rows.append(list(payroll_rows[0]))                                           # duplicate payroll row

    os.makedirs(output_dir, exist_ok=True)
    files = [
        ("schedule.csv", ["visit_id", "caregiver_id", "client_id", "scheduled_start", "scheduled_end"],
         schedule_rows),
        ("evv.csv", ["evv_id", "caregiver_id", "client_id", "clock_in", "clock_out"], evv_rows),
        ("timesheets.csv", ["caregiver_id", "work_date", "hours_reported"], timesheet_rows),
        ("payroll.csv", ["caregiver_id", "pay_period_start", "pay_period_end", "hours_paid"], payroll_rows),
    ]
    for name, header, rows in files:
        count = write_csv(os.path.join(output_dir, name), header, rows)
        print("wrote %s (%d rows)" % (os.path.join(output_dir, name), count))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_data")
    parser.add_argument("--output-dir", default=default_dir, metavar="DIR",
                        help="folder to write the CSV files into (default: sample_data next to this script)")
    args = parser.parse_args()
    generate(args.output_dir)


if __name__ == "__main__":
    main()
