"""Builds demo/sheet.csv from demo/company.sqlite: shifts needed vs. filled per city and week (the Flinkbox planning sheet).

Run: python demo/make_sheet.py
"""

import csv
import sqlite3
from pathlib import Path

HERE = Path(__file__).parent

SQL = """SELECT city AS region, 'Food-Rider' AS role, date(day, 'weekday 0', '-6 days') AS week,
                SUM(needed) AS jobs, SUM(filled) AS available_staff
         FROM shifts GROUP BY city, week ORDER BY city, week"""

if __name__ == "__main__":
    db = sqlite3.connect(f"file:{HERE / 'company.sqlite'}?mode=ro", uri=True)
    rows = db.execute(SQL).fetchall()
    with (HERE / "sheet.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["region", "role", "week", "jobs", "available_staff"])
        w.writerows(rows)
    print(f"{len(rows)} rows -> sheet.csv")
