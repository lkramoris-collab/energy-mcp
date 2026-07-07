"""
schema.py — Creates the energy company database and its tables.

Run this once: python schema.py
It produces a file called energy.db in the same folder.
"""

import sqlite3

# Connect to (and create if missing) the database file
conn = sqlite3.connect("energy.db")
cur = conn.cursor()

# Drop existing tables so re-running gives a clean slate
for table in ["consents", "invoices", "readings", "tariffs", "meters", "customers"]:
    cur.execute(f"DROP TABLE IF EXISTS {table}")

# 1. Customers
cur.execute("""
CREATE TABLE customers (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    address       TEXT,
    account_type  TEXT CHECK(account_type IN ('residential', 'commercial')),
    join_date     TEXT,
    email         TEXT,
    phone         TEXT
)
""")

# 2. Meters — each belongs to a customer; electricity or gas
cur.execute("""
CREATE TABLE meters (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL,
    meter_type    TEXT CHECK(meter_type IN ('electricity', 'gas')),
    install_date  TEXT,
    location      TEXT,
    FOREIGN KEY (customer_id) REFERENCES customers(id)
)
""")

# 3. Readings — meter usage values over time, in kWh
cur.execute("""
CREATE TABLE readings (
    id            INTEGER PRIMARY KEY,
    meter_id      INTEGER NOT NULL,
    reading_date  TEXT,
    value_kwh     REAL,
    FOREIGN KEY (meter_id) REFERENCES meters(id)
)
""")

# 4. Tariffs — pricing plans in euros
cur.execute("""
CREATE TABLE tariffs (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    rate_per_kwh    REAL,     -- euros per kWh
    standing_charge REAL,     -- euros per day
    valid_from      TEXT
)
""")

# 5. Invoices — bills issued to customers, in euros
cur.execute("""
CREATE TABLE invoices (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL,
    period_start  TEXT,
    period_end    TEXT,
    amount_eur    REAL,
    status        TEXT CHECK(status IN ('paid', 'unpaid')),
    FOREIGN KEY (customer_id) REFERENCES customers(id)
)
""")

# 6. Consents — one row per customer per channel; marketing opt-in state.
#    Storing consent as its own table (rather than columns on customers)
#    mirrors real consent systems: each grant/withdrawal is auditable and
#    carries a timestamp.
cur.execute("""
CREATE TABLE consents (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL,
    channel       TEXT CHECK(channel IN
                    ('email', 'sms_rcs', 'whatsapp', 'push', 'inbox', 'inapp')),
    opted_in      INTEGER CHECK(opted_in IN (0, 1)),   -- 1 = consented
    updated_at    TEXT,
    FOREIGN KEY (customer_id) REFERENCES customers(id)
)
""")

conn.commit()
conn.close()
print("Created energy.db with 6 tables: customers, meters, readings, tariffs, invoices, consents")
