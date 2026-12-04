"""Synthetic messy small-business order book with a known true schema.

Run: python -m sheet2sql.synth OUT_DIR [--seed N]
Writes orderbook.xlsx (customers, orders, line items + sales reps side by side) and payments.csv.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
from pathlib import Path

FIRST = [
    "Ana",
    "Ben",
    "Cara",
    "Dev",
    "Eli",
    "Fay",
    "Gus",
    "Hana",
    "Ivan",
    "Jo",
    "Kai",
    "Lena",
    "Max",
    "Nia",
    "Omar",
    "Pia",
    "Quin",
    "Rosa",
    "Sam",
    "Tara",
    "Uma",
    "Vic",
    "Wes",
    "Yara",
    "Zed",
]
LAST = [
    "Ames",
    "Brook",
    "Cole",
    "Diaz",
    "Egan",
    "Ford",
    "Gray",
    "Hale",
    "Irwin",
    "Judd",
    "Kerr",
    "Lowe",
    "Moss",
    "Nash",
    "Ortiz",
    "Park",
    "Reyes",
    "Shaw",
    "Tate",
    "Vance",
    "Ward",
    "Young",
]
PRODUCTS = [
    ("SKU-100", "Claw Hammer", "Tools", 14.5),
    ("SKU-101", "Tape Measure", "Tools", 9.25),
    ("SKU-102", "Wood Screws 100pk", "Fasteners", 6.75),
    ("SKU-103", "Drywall Anchors", "Fasteners", 4.4),
    ("SKU-104", "Paint Roller", "Paint", 7.99),
    ("SKU-105", "Masking Tape", "Paint", 3.5),
    ("SKU-106", "Interior Paint 1gal", "Paint", 32.0),
    ("SKU-107", "Utility Knife", "Tools", 8.1),
]
SEGMENTS = ["Retail", "Wholesale", "Online"]
STATUSES = ["Pending", "Shipped", "Delivered", "Cancelled"]
REGIONS = ["North", "South", "East"]
METHODS = ["Card", "Cash", "Check"]

TRUTH = {
    "customers": {
        "pk": ["customer_id"],
        "types": {
            "customer_id": "text",
            "name": "text",
            "email": "email",
            "phone_1": "phone",
            "phone_2": "phone",
            "zip": "text",
            "signup_date": "date",
            "segment": "enum",
            "vip": "bool",
            "credit_limit": "currency",
        },
    },
    "orders": {
        "pk": ["order_id"],
        "types": {
            "order_id": "int",
            "order_date": "date",
            "customer_id": "text",
            "customer_name": "text",
            "rep_id": "text",
            "status": "enum",
            "created_at": "datetime",
            "ship_date": "date",
            "ship_cost": "decimal",
            "discount": "percent",
        },
    },
    "line_items": {
        "pk": ["order_id", "line_no"],
        "types": {
            "order_id": "int",
            "line_no": "int",
            "sku": "text",
            "product_name": "text",
            "category": "enum",
            "qty": "int",
            "unit_price": "decimal",
        },
    },
    "sales_reps": {
        "pk": ["rep_id"],
        "types": {"rep_id": "text", "rep_name": "text", "region": "enum", "active": "bool"},
    },
    "payments": {
        "pk": ["payment_id"],
        "types": {"payment_id": "int", "order_id": "int", "paid_on": "date", "amount": "currency", "method": "enum"},
    },
}
TRUTH_FKS = {
    ("orders", "customer_id", "customers"),
    ("orders", "rep_id", "sales_reps"),
    ("line_items", "order_id", "orders"),
    ("payments", "order_id", "orders"),
}


def _fmt_date(rng: random.Random, d: dt.date, ambiguous_only: bool) -> object:
    """Write a date the way a person might: a real date cell, an Excel serial, or text in some format."""
    pick = rng.random()
    if pick < 0.35:
        return dt.datetime(d.year, d.month, d.day)
    if pick < 0.5:
        return (d - dt.date(1899, 12, 30)).days
    if ambiguous_only or pick < 0.75:
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    return d.isoformat()


def _phone(rng: random.Random) -> str:
    a, b = rng.randint(200, 999), rng.randint(100, 199)
    style = rng.randrange(3)
    if style == 0:
        return f"(555) {a}-0{b}"
    if style == 1:
        return f"555.{a}.0{b}"
    return f"+1 555 {a} 0{b}"


def generate(out_dir: str | Path, seed: int = 1) -> dict:
    """Write the corpus into out_dir. Returns paths plus the true schema."""
    import openpyxl

    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ambiguous = seed % 3 == 0  # some seeds only use mm/dd dates where day <= 12 is common
    base = dt.date(2024, 1, 1)

    # Customers
    n_cust = rng.randint(20, 32)
    customers = []
    for i in range(1, n_cust + 1):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        zip_code = rng.choice(["40501", "02134", "10001", "60614", "94110", "07030", "30301"])
        customers.append(
            {
                "id": f"C{i:03d}",
                "name": f"{first} {last}",
                "email": f"{first.lower()}.{last.lower()}{i}@example.com",
                "phone_1": _phone(rng),
                "phone_2": _phone(rng) if rng.random() < 0.35 else None,
                "zip": int(zip_code) if not zip_code.startswith("0") and rng.random() < 0.6 else zip_code,
                "signup": base - dt.timedelta(days=rng.randint(30, 900)),
                "segment": rng.choice(SEGMENTS),
                "vip": rng.choice(["Yes", "No", "No", "Y"]),
                "credit": f"${rng.choice([500, 1000, 1500, 2500, 5000]):,}.00",
            }
        )
    customers[2]["segment"] = "retail"  # case variant
    customers[5]["segment"] = "Retial"  # typo
    customers[4]["credit"] = "N/A"
    customers[7]["email"] = customers[7]["email"].replace("@example.com", "@example")  # malformed
    dup = dict(customers[3])
    dup["id"] = f"C{n_cust + 1:03d}"
    customers.append(dup)  # same person entered twice under a new id

    reps = [
        {"id": f"R{i:02d}", "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "region": REGIONS[i % 3], "active": rng.random() < 0.8}
        for i in range(1, rng.randint(6, 8) + 1)
    ]
    for i, r in enumerate(reps):
        r["name"] = f"{r['name']} {chr(65 + i)}."

    # Orders and line items
    orders, lines = [], []
    n_orders = rng.randint(50, 80)
    for k in range(n_orders):
        oid = 1001 + k
        cust = rng.choice(customers[:-1])
        od = base + dt.timedelta(days=rng.randint(0, 200))
        status = rng.choice(STATUSES)
        ship = od + dt.timedelta(days=rng.randint(1, 6)) if status in ("Shipped", "Delivered") else None
        created = dt.datetime(od.year, od.month, od.day, rng.randint(8, 18), rng.randint(0, 59))
        orders.append(
            {
                "order_id": oid,
                "order_date": _fmt_date(rng, od, ambiguous),
                "customer_id": cust["id"],
                "customer_name": cust["name"],
                "rep_id": rng.choice(reps)["id"],
                "status": status,
                "created_at": created if rng.random() < 0.5 else created.strftime("%Y-%m-%d %H:%M"),
                "ship_date": dt.datetime(ship.year, ship.month, ship.day) if ship else None,
                "ship_cost": round(rng.uniform(4, 25), 2),
                "discount": f"{rng.choice([0, 5, 10, 15])}%",
            }
        )
        for ln, prod in enumerate(rng.sample(PRODUCTS, rng.randint(1, 4)), 1):
            lines.append(
                {"order_id": oid, "line_no": ln, "sku": prod[0], "product_name": prod[1], "category": prod[2], "qty": rng.randint(1, 12), "unit_price": prod[3]}
            )
    orders[3]["status"] = "shipped"
    orders[9]["customer_id"], orders[9]["customer_name"] = "C999", None  # orphan customer reference
    lines[4]["qty"] = "two"  # type violation
    lines[11]["qty"] = 500  # outlier

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Customers"
    ws["A1"] = "Corner Hardware Co. - customer list (export)"
    hdr = ["Customer ID", "Name", "Email", "Phone 1", "Phone 2", "ZIP", "Signup Date", "Segment", "VIP?", "Credit Limit"]
    ws.append([])
    ws.append(hdr)
    for c in customers:
        ws.append(
            [c["id"], c["name"], c["email"], c["phone_1"], c["phone_2"], c["zip"], _fmt_date(rng, c["signup"], ambiguous), c["segment"], c["vip"], c["credit"]]
        )
    ws.append(["Note: phone 2 is optional; credit limits reviewed yearly"])

    wo = wb.create_sheet("Orders")
    wo.append(["Order ID", "Order details", None, None, None, None, None, "Shipping & pricing", None, None])
    wo.merge_cells("A1:A2")
    wo.merge_cells("B1:G1")
    wo.merge_cells("H1:J1")
    wo.append([None, "Order Date", "Customer ID", "Customer Name", "Rep ID", "Status", "Created At", "Ship Date", "Ship Cost", "Discount"])
    for o in orders:
        wo.append(list(o.values()))
    wo.append(["TOTAL", None, None, None, None, None, None, None, round(sum(o["ship_cost"] for o in orders), 2), None])

    wi = wb.create_sheet("Items & Reps")
    wi["A1"] = "Line Items"
    for j, h in enumerate(["Order ID", "Line No", "SKU", "Product Name", "Category", "Qty", "Unit Price"], 1):
        wi.cell(row=2, column=j, value=h)
    for i, ln in enumerate(lines, 3):
        for j, v in enumerate(ln.values(), 1):
            wi.cell(row=i, column=j, value=v)
    wi.cell(row=len(lines) + 3, column=1, value="Grand Total")
    wi.cell(row=len(lines) + 3, column=7, value=round(sum(p for p in (ln["unit_price"] for ln in lines)), 2))
    wi["J1"] = "Sales Reps"
    for j, h in enumerate(["Rep ID", "Rep Name", "Region", "Active"], 10):
        wi.cell(row=2, column=j, value=h)
    for i, r in enumerate(reps, 3):
        for j, v in enumerate([r["id"], r["name"], r["region"], "TRUE" if r["active"] else "FALSE"], 10):
            wi.cell(row=i, column=j, value=v)
    xlsx = out / "orderbook.xlsx"
    wb.save(xlsx)

    pays = []
    pid = 1
    for o in orders:
        if rng.random() < 0.85:
            amt = round(rng.uniform(10, 400), 2)
            paid = base + dt.timedelta(days=rng.randint(0, 220))
            pays.append(
                [
                    pid,
                    o["order_id"],
                    paid.strftime("%d-%b-%Y") if rng.random() < 0.5 else paid.isoformat(),
                    f"${amt:,.2f}" if rng.random() < 0.8 else f"{amt:.2f}",
                    rng.choice(METHODS),
                ]
            )
            pid += 1
    pays[2][4] = "card"
    csv_path = out / "payments.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Payment ID", "Order ID", "Paid On", "Amount", "Method"])
        w.writerows(pays)
    return {
        "paths": [xlsx, csv_path],
        "truth": TRUTH,
        "fks": TRUTH_FKS,
        "rows": {"customers": len(customers), "orders": len(orders), "line_items": len(lines), "sales_reps": len(reps), "payments": len(pays)},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write a synthetic messy order book (xlsx + csv).")
    ap.add_argument("out_dir")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    res = generate(a.out_dir, a.seed)
    for p in res["paths"]:
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
