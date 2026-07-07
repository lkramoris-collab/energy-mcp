"""
seed.py — Fills energy.db with realistic sample data.

Run this AFTER schema.py: python seed.py
Re-running is safe: it clears old rows first.

Generates ~120 customers procedurally (the first 5 are hand-crafted so the
original demo examples still work). Each customer gets meters, six months of
readings, a couple of invoices, and per-channel marketing consents.
"""

import sqlite3
import random
from datetime import date, timedelta

random.seed(42)  # makes the fake data the same every run

conn = sqlite3.connect("energy.db")
cur = conn.cursor()

# Clear existing rows (keeps tables, removes data)
for table in ["consents", "invoices", "readings", "tariffs", "meters", "customers"]:
    cur.execute(f"DELETE FROM {table}")

CHANNELS = ["email", "sms_rcs", "whatsapp", "push", "inbox", "inapp"]

# City → (country dial code, email domain hint) for believable contact details
CITIES = [
    ("Berlin", "de"), ("München", "de"), ("Hamburg", "de"), ("Köln", "de"),
    ("Frankfurt", "de"), ("Madrid", "es"), ("Barcelona", "es"), ("Valencia", "es"),
    ("Milano", "it"), ("Roma", "it"), ("Torino", "it"), ("Wien", "at"),
    ("Amsterdam", "nl"), ("Rotterdam", "nl"), ("Paris", "fr"), ("Lyon", "fr"),
]
STREETS = ["Hauptstr.", "Marktplatz", "Bahnhofstr.", "Calle Mayor", "Via Roma",
           "Gartenweg", "Lindenallee", "Rue de la Paix", "Kerkstraat", "Ringstr."]
FIRST = ["Anna", "Luis", "Sofia", "Max", "Elena", "Jonas", "Marta", "Paolo",
         "Lena", "Diego", "Nora", "Tomas", "Clara", "Hugo", "Ines", "Felix",
         "Sara", "Bruno", "Emma", "Nils", "Alba", "Timo", "Julia", "Marco"]
LAST = ["Becker", "Romero", "Rossi", "Meyer", "García", "Schmidt", "Bianchi",
        "Fischer", "López", "Weber", "Ferrari", "Wagner", "Martín", "Hoffmann",
        "Costa", "Bauer", "Ruiz", "Greco", "Schulz", "Moreau"]
COMPANY = ["Café", "Logistik", "Bäckerei", "Studio", "Werkstatt", "Boutique",
           "Trattoria", "Consulting", "Verlag", "Apotheke", "Hotel", "Markt"]
COMPANY_SUFFIX = ["GmbH", "AG", "S.L.", "S.r.l.", "B.V.", "& Co."]

# ---- Customers (first 5 fixed, rest generated) ----
fixed = [
    (1, "Anna Becker",        "Hauptstr. 12, Berlin",  "residential", "2022-01-15", "anna.becker@example.de", "+49 30 1234567"),
    (2, "Café Mozart GmbH",   "Marktplatz 3, München", "commercial",  "2021-06-01", "kontakt@cafemozart.de",  "+49 89 7654321"),
    (3, "Luis Romero",        "Calle Mayor 8, Madrid", "residential", "2023-03-22", "luis.romero@example.es", "+34 91 5551234"),
    (4, "Nordwind Logistik",  "Hafenweg 40, Hamburg",  "commercial",  "2020-11-10", "ops@nordwind-log.de",    "+49 40 9998877"),
    (5, "Sofia Rossi",        "Via Roma 5, Milano",    "residential", "2023-09-05", "sofia.rossi@example.it", "+39 02 4445566"),
]

DIAL = {"de": "+49", "es": "+34", "it": "+39", "at": "+43", "nl": "+31", "fr": "+33"}

customers = list(fixed)
N_TOTAL = 120
for cid in range(6, N_TOTAL + 1):
    city, cc = random.choice(CITIES)
    is_commercial = random.random() < 0.30
    if is_commercial:
        name = f"{random.choice(COMPANY)} {random.choice(LAST)} {random.choice(COMPANY_SUFFIX)}"
        email = f"info@{name.split()[1].lower()}-{cid}.example.{cc}"
        acct = "commercial"
    else:
        fn, ln = random.choice(FIRST), random.choice(LAST)
        name = f"{fn} {ln}"
        email = f"{fn.lower()}.{ln.lower()}{cid}@example.{cc}"
        acct = "residential"
    address = f"{random.choice(STREETS)} {random.randint(1, 199)}, {city}"
    join = date(random.randint(2019, 2024), random.randint(1, 12), random.randint(1, 28))
    phone = f"{DIAL[cc]} {random.randint(10,99)} {random.randint(1000000,9999999)}"
    customers.append((cid, name, address, acct, join.isoformat(), email, phone))

cur.executemany(
    "INSERT INTO customers (id, name, address, account_type, join_date, email, phone) VALUES (?,?,?,?,?,?,?)",
    customers,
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

# ---- Meters ----  (all have electricity; ~45% also have gas)
meters = []
meter_id = 1
# keep the original fixed meter layout for customers 1-5
fixed_meters = [
    (1, "electricity", "Berlin"), (2, "electricity", "München"), (2, "gas", "München"),
    (3, "electricity", "Madrid"), (4, "electricity", "Hamburg"), (4, "gas", "Hamburg"),
    (5, "electricity", "Milano"),
]
for cust_id, mtype, loc in fixed_meters:
    join = customers[cust_id - 1][4]
    meters.append((meter_id, cust_id, mtype, join, loc))
    meter_id += 1

for c in customers[5:]:
    cid, address, join = c[0], c[2], c[4]
    city = address.split(", ")[-1]
    meters.append((meter_id, cid, "electricity", join, city)); meter_id += 1
    if random.random() < 0.45:
        meters.append((meter_id, cid, "gas", join, city)); meter_id += 1

cur.executemany(
    "INSERT INTO meters (id, customer_id, meter_type, install_date, location) VALUES (?,?,?,?,?)",
    meters,
)

# ---- Readings ----  (6 monthly readings per meter)
reading_id = 1
start = date(2024, 1, 1)
readings = []
commercial_ids = {c[0] for c in customers if c[3] == "commercial"}
for m in meters:
    mid, cust_id = m[0], m[1]
    is_commercial = cust_id in commercial_ids
    base = random.uniform(700, 1600) if is_commercial else random.uniform(120, 550)
    for month in range(6):
        d = start + timedelta(days=30 * month)
        value = round(base * random.uniform(0.85, 1.15), 1)
        readings.append((reading_id, mid, d.isoformat(), value))
        reading_id += 1
cur.executemany(
    "INSERT INTO readings (id, meter_id, reading_date, value_kwh) VALUES (?,?,?,?)",
    readings,
)

# ---- Invoices ----  (2 per customer: one paid, second paid/unpaid at random)
invoices = []
inv_id = 1
for c in customers:
    cid = c[0]
    is_commercial = cid in commercial_ids
    amt1 = round(random.uniform(800, 2200) if is_commercial else random.uniform(90, 320), 2)
    amt2 = round(random.uniform(800, 2200) if is_commercial else random.uniform(90, 320), 2)
    invoices.append((inv_id, cid, "2024-01-01", "2024-03-31", amt1, "paid")); inv_id += 1
    status2 = "unpaid" if random.random() < 0.35 else "paid"
    invoices.append((inv_id, cid, "2024-04-01", "2024-06-30", amt2, status2)); inv_id += 1
cur.executemany(
    "INSERT INTO invoices (id, customer_id, period_start, period_end, amount_eur, status) VALUES (?,?,?,?,?,?)",
    invoices,
)

# ---- Consents ----  (one row per customer per channel, opt-in fully random)
consents = []
con_id = 1
for c in customers:
    cid = c[0]
    for ch in CHANNELS:
        opted = 1 if random.random() < 0.5 else 0
        ts = date(2024, random.randint(1, 6), random.randint(1, 28)).isoformat()
        consents.append((con_id, cid, ch, opted, ts)); con_id += 1
cur.executemany(
    "INSERT INTO consents (id, customer_id, channel, opted_in, updated_at) VALUES (?,?,?,?,?)",
    consents,
)

conn.commit()

# Print a summary so you can see it worked
print("Seeded the database:")
for table in ["customers", "meters", "readings", "tariffs", "invoices", "consents"]:
    n = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"  {table:12} {n} rows")

# Consent breakdown per channel
print("\nConsent opt-in rate per channel:")
for ch in CHANNELS:
    yes = cur.execute("SELECT COUNT(*) FROM consents WHERE channel=? AND opted_in=1", (ch,)).fetchone()[0]
    total = cur.execute("SELECT COUNT(*) FROM consents WHERE channel=?", (ch,)).fetchone()[0]
    print(f"  {ch:10} {yes}/{total}")

conn.close()
