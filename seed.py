"""
seed.py — Fills energy.db with realistic sample data.

Run this AFTER schema.py: python seed.py
Re-running is safe: it clears old rows first.
"""

import sqlite3
import random
from datetime import date, timedelta

random.seed(42)  # makes the fake data the same every run

conn = sqlite3.connect("energy.db")
cur = conn.cursor()

# Clear existing rows (keeps tables, removes data)
for table in ["invoices", "readings", "tariffs", "meters", "customers"]:
    cur.execute(f"DELETE FROM {table}")

# ---- Customers ----
customers = [
    (1, "Anna Becker",        "Hauptstr. 12, Berlin",     "residential", "2022-01-15", "anna.becker@example.de", "+49 30 1234567"),
    (2, "Café Mozart GmbH",   "Marktplatz 3, München",    "commercial",  "2021-06-01", "kontakt@cafemozart.de",  "+49 89 7654321"),
    (3, "Luis Romero",        "Calle Mayor 8, Madrid",    "residential", "2023-03-22", "luis.romero@example.es", "+34 91 5551234"),
    (4, "Nordwind Logistik",  "Hafenweg 40, Hamburg",     "commercial",  "2020-11-10", "ops@nordwind-log.de",    "+49 40 9998877"),
    (5, "Sofia Rossi",        "Via Roma 5, Milano",       "residential", "2023-09-05", "sofia.rossi@example.it", "+39 02 4445566"),
]
cur.executemany(
    "INSERT INTO customers (id, name, address, account_type, join_date, email, phone) VALUES (?,?,?,?,?,?,?)",
    customers,
)

# ---- Meters ----  (residential = 1 meter, commercial = both elec + gas)
meters = [
    (1, 1, "electricity", "2022-01-15", "Berlin"),
    (2, 2, "electricity", "2021-06-01", "München"),
    (3, 2, "gas",         "2021-06-01", "München"),
    (4, 3, "electricity", "2023-03-22", "Madrid"),
    (5, 4, "electricity", "2020-11-10", "Hamburg"),
    (6, 4, "gas",         "2020-11-10", "Hamburg"),
    (7, 5, "electricity", "2023-09-05", "Milano"),
]
cur.executemany(
    "INSERT INTO meters (id, customer_id, meter_type, install_date, location) VALUES (?,?,?,?,?)",
    meters,
)

# ---- Tariffs ----
tariffs = [
    (1, "Standard Home",  0.32, 0.25, "2023-01-01"),
    (2, "Business Saver", 0.28, 0.45, "2023-01-01"),
    (3, "Green Energy",   0.35, 0.30, "2023-01-01"),
]
cur.executemany(
    "INSERT INTO tariffs (id, name, rate_per_kwh, standing_charge, valid_from) VALUES (?,?,?,?,?)",
    tariffs,
)

# ---- Readings ----  (6 monthly readings per meter, commercial uses more)
reading_id = 1
start = date(2024, 1, 1)
readings = []
for m in meters:
    meter_id, customer_id, meter_type = m[0], m[1], m[2]
    # commercial customers consume more
    is_commercial = customer_id in (2, 4)
    base = random.uniform(800, 1500) if is_commercial else random.uniform(150, 400)
    for month in range(6):
        d = start + timedelta(days=30 * month)
        value = round(base * random.uniform(0.85, 1.15), 1)
        readings.append((reading_id, meter_id, d.isoformat(), value))
        reading_id += 1
cur.executemany(
    "INSERT INTO readings (id, meter_id, reading_date, value_kwh) VALUES (?,?,?,?)",
    readings,
)

# ---- Invoices ----  (a few per customer, mix of paid/unpaid)
invoices = [
    (1, 1, "2024-01-01", "2024-03-31",  142.50, "paid"),
    (2, 1, "2024-04-01", "2024-06-30",  158.20, "unpaid"),
    (3, 2, "2024-01-01", "2024-03-31", 1340.00, "paid"),
    (4, 2, "2024-04-01", "2024-06-30", 1455.75, "unpaid"),
    (5, 3, "2024-01-01", "2024-03-31",  118.90, "paid"),
    (6, 4, "2024-01-01", "2024-03-31", 1890.40, "paid"),
    (7, 4, "2024-04-01", "2024-06-30", 2010.60, "unpaid"),
    (8, 5, "2024-01-01", "2024-03-31",  134.30, "paid"),
]
cur.executemany(
    "INSERT INTO invoices (id, customer_id, period_start, period_end, amount_eur, status) VALUES (?,?,?,?,?,?)",
    invoices,
)

conn.commit()

# Print a summary so you can see it worked
print("Seeded the database:")
for table in ["customers", "meters", "readings", "tariffs", "invoices"]:
    n = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"  {table:12} {n} rows")

conn.close()
