#!/usr/bin/env python3
"""
inventory_income_sales_tax_app_fixed.py
Patched: Safe date handling + SafeDateEntry + tkcalendar compatibility wrapper
Dependencies: ttkbootstrap, matplotlib, reportlab, tkcalendar, pillow (PIL)
If you don't have tkcalendar installed you can `pip install tkcalendar`.
If you don't have ttkbootstrap installed you can `pip install ttkbootstrap`.
"""

import os
import csv
import calendar
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import ttkbootstrap as tb
from ttkbootstrap.constants import *
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# Optional import for popup calendar - used if available
try:
    from tkcalendar import Calendar
    TKCALENDAR_AVAILABLE = True
except Exception:
    TKCALENDAR_AVAILABLE = False

# -------------------------
# Helpers & Config
# -------------------------
DATA_DIR = "data"
ITEMS_CSV = os.path.join(DATA_DIR, "items.csv")
PURCHASES_CSV = os.path.join(DATA_DIR, "purchases.csv")
SALES_CSV = os.path.join(DATA_DIR, "sales.csv")
SETTINGS_CSV = os.path.join(DATA_DIR, "settings.csv")

os.makedirs(DATA_DIR, exist_ok=True)

def D(v):
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")

def ensure_csv(path, headers):
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(headers)

ensure_csv(ITEMS_CSV, ["sku", "name", "qty_on_hand", "unit_cost"])
ensure_csv(PURCHASES_CSV, ["id", "date", "sku", "qty", "unit_cost"])
ensure_csv(SALES_CSV, ["id", "date", "sku", "qty", "unit_price"])
ensure_csv(SETTINGS_CSV, ["key", "value"])

DEFAULT_SETTINGS = {
    "income_tax_pct": "20.0",   # default income tax percent (flat % on profit)
    "sales_tax_pct": "8.0",     # default sales tax percent collected on sales
}

# -------------------------
# Safe Date utilities
# -------------------------
def safe_parse_date_iso(s):
    """Parse a date string in several common formats and return a date or None."""
    if not s or not isinstance(s, str):
        return None
    s2 = s.strip()
    # try common formats
    fmts = ["%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%m-%d-%Y", "%d-%m-%Y", "%Y.%m.%d"]
    for fmt in fmts:
        try:
            return datetime.strptime(s2, fmt).date()
        except Exception:
            pass
    # try ISO-ish flexible parsing for YYYYMMDD
    import re
    m = re.search(r"(\d{4}).?(\d{2}).?(\d{2})", s2)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception:
            return None
    # fallback: try datetime.fromisoformat
    try:
        return datetime.fromisoformat(s2).date()
    except Exception:
        return None

def to_iso_date(s):
    """Convert common date strings to ISO YYYY-MM-DD or raise ValueError."""
    d = safe_parse_date_iso(s)
    if d is None:
        raise ValueError("Unrecognized date format: " + str(s))
    return d.isoformat()

# -------------------------
# CSV utilities
# -------------------------
def read_csv(path):
    """Read CSV into list of dicts, tolerant of empty file or malformed rows."""
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        try:
            reader = csv.DictReader(f)
            for r in reader:
                # ensure keys exist (avoid None issues)
                rows.append({k: (v if v is not None else "") for k, v in r.items()})
        except Exception:
            # fallback: read raw rows and synthesize dicts
            f.seek(0)
            raw = list(csv.reader(f))
            if not raw:
                return []
            headers = raw[0]
            for row in raw[1:]:
                d = {}
                for i, h in enumerate(headers):
                    d[h] = row[i] if i < len(row) else ""
                rows.append(d)
    return rows

def write_csv(path, rows, headers):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
#####################################################
# ----------------------------
# Update inventory when purchase is saved
# ----------------------------

################################################

###################################################
def append_csv(path, row, headers):
    exists = os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


#########################################
def apply_purchase_to_inventory(sku, qty, unit_cost):
    items = read_csv(ITEMS_CSV)

    found = None
    for item in items:
        if item.get("sku", "").lower() == sku.lower():
            found = item
            break

    # Auto-create item if needed
    if not found:
        found = {
            "sku": sku,
            "name": sku,
            "qty_on_hand": "0",
            "unit_cost": "0"
        }
        items.append(found)

    # Update quantity
    current_qty = int(float(found.get("qty_on_hand", "0")))
    found["qty_on_hand"] = str(current_qty + qty)

    # Update cost
    found["unit_cost"] = str(unit_cost)

    # --- IMPORTANT: Write with proper headers ---
    headers = ["sku", "name", "qty_on_hand", "unit_cost"]
    write_csv(ITEMS_CSV, items, headers)


####################################################

# -------------------------
# Settings load/save
# -------------------------
def load_settings(path=SETTINGS_CSV):
    settings = dict(DEFAULT_SETTINGS)
    if not os.path.exists(path):
        # write defaults
        for k, v in DEFAULT_SETTINGS.items():
            append_csv(path, {"key": k, "value": v}, ["key", "value"])
        return settings
    for r in read_csv(path):
        k = r.get("key"); v = r.get("value")
        if k:
            settings[k] = v
    return settings

def save_settings(settings_dict):
    rows = [{"key": k, "value": str(v)} for k, v in settings_dict.items()]
    write_csv(SETTINGS_CSV, rows, ["key", "value"])

# -------------------------
# Business logic (items/purchases/sales)
# -------------------------
def get_item_by_sku(sku):
    for r in read_csv(ITEMS_CSV):
        if r.get("sku") == sku:
            return r
    return None

def save_item(record):
    rows = read_csv(ITEMS_CSV)
    found = False
    for r in rows:
        if r.get("sku") == record.get("sku"):
            r.update(record); found = True; break
    if not found:
        rows.append(record)
    write_csv(ITEMS_CSV, rows, ["sku", "name", "qty_on_hand", "unit_cost"])

def delete_item(sku):
    rows = [r for r in read_csv(ITEMS_CSV) if r.get("sku") != sku]
    write_csv(ITEMS_CSV, rows, ["sku", "name", "qty_on_hand", "unit_cost"])

def add_purchase(sku, qty, unit_cost, dt=None):
    dt = dt or date.today().isoformat()
    rows = read_csv(PURCHASES_CSV)
    try:
        new_id = str(int(rows[-1].get("id","0")) + 1) if rows else "1"
    except Exception:
        new_id = str(len(rows) + 1)
    append_csv(PURCHASES_CSV, {"id": new_id, "date": dt, "sku": sku, "qty": str(qty), "unit_cost": str(D(unit_cost))},
               ["id", "date", "sku", "qty", "unit_cost"])
    item = get_item_by_sku(sku)
    if item:
        try:
            item["qty_on_hand"] = str(int(item.get("qty_on_hand","0")) + int(qty))
        except Exception:
            item["qty_on_hand"] = str(qty)
        item["unit_cost"] = str(D(unit_cost))
        save_item(item)

def add_sale(sku, qty, unit_price, dt=None):
    dt = dt or date.today().isoformat()
    rows = read_csv(SALES_CSV)
    try:
        new_id = str(int(rows[-1].get("id","0")) + 1) if rows else "1"
    except Exception:
        new_id = str(len(rows) + 1)
    append_csv(SALES_CSV, {"id": new_id, "date": dt, "sku": sku, "qty": str(qty), "unit_price": str(D(unit_price))},
               ["id", "date", "sku", "qty", "unit_price"])
    item = get_item_by_sku(sku)
    if item:
        try:
            item["qty_on_hand"] = str(int(item.get("qty_on_hand","0")) - int(qty))
        except Exception:
            item["qty_on_hand"] = "0"
        save_item(item)

# inventory value helper
def inventory_value(items_rows):
    total = Decimal("0.00")
    for r in items_rows:
        qty = D(r.get("qty_on_hand", "0"))
        uc = D(r.get("unit_cost", "0"))
        total += qty * uc
    return total

# compute beginning/ending inventory approx by rolling back purchases/sales (reasonable approximation)
def compute_beginning_ending(start_date_str, end_date_str):
    items = read_csv(ITEMS_CSV)
    start = safe_parse_date_iso(start_date_str) or date.fromisoformat(start_date_str)
    end = safe_parse_date_iso(end_date_str) or date.fromisoformat(end_date_str)
    snapshot = {}
    for r in items:
        try:
            snapshot[r.get("sku","")] = {"qty": int(float(r.get("qty_on_hand","0") or 0)), "unit_cost": D(r.get("unit_cost","0"))}
        except Exception:
            snapshot[r.get("sku","")] = {"qty": 0, "unit_cost": D("0.00")}
    # roll back purchases and sales after start to get beginning snapshot
    for rec in read_csv(PURCHASES_CSV):
        rec_date = safe_parse_date_iso(rec.get("date",""))
        if rec_date is None:
            continue
        if rec_date > start:
            sku = rec.get("sku","")
            if sku in snapshot:
                try:
                    snapshot[sku]["qty"] -= int(float(rec.get("qty","0") or 0))
                except Exception:
                    pass
    for rec in read_csv(SALES_CSV):
        rec_date = safe_parse_date_iso(rec.get("date",""))
        if rec_date is None:
            continue
        if rec_date > start:
            sku = rec.get("sku","")
            if sku in snapshot:
                try:
                    snapshot[sku]["qty"] += int(float(rec.get("qty","0") or 0))
                except Exception:
                    pass
    beginning_rows = [{"sku": s, "qty_on_hand": str(v["qty"]), "unit_cost": str(v["unit_cost"])} for s, v in snapshot.items()]
    beginning_value = inventory_value(beginning_rows)
    purchases_total = Decimal("0.00")
    for rec in read_csv(PURCHASES_CSV):
        rec_date = safe_parse_date_iso(rec.get("date",""))
        if rec_date is None:
            continue
        if start <= rec_date <= end:
            purchases_total += D(rec.get("qty","0")) * D(rec.get("unit_cost","0"))
    # ending snapshot: roll back after end
    end_snapshot = {r.get("sku",""): {"qty": int(float(r.get("qty_on_hand","0") or 0)), "unit_cost": D(r.get("unit_cost","0"))} for r in items}
    for rec in read_csv(PURCHASES_CSV):
        rec_date = safe_parse_date_iso(rec.get("date",""))
        if rec_date is None:
            continue
        if rec_date > end:
            sku = rec.get("sku","")
            if sku in end_snapshot:
                try:
                    end_snapshot[sku]["qty"] -= int(float(rec.get("qty","0") or 0))
                except Exception:
                    pass
    for rec in read_csv(SALES_CSV):
        rec_date = safe_parse_date_iso(rec.get("date",""))
        if rec_date is None:
            continue
        if rec_date > end:
            sku = rec.get("sku","")
            if sku in end_snapshot:
                try:
                    end_snapshot[sku]["qty"] += int(float(rec.get("qty","0") or 0))
                except Exception:
                    pass
    ending_rows = [{"sku": s, "qty_on_hand": str(v["qty"]), "unit_cost": str(v["unit_cost"])} for s, v in end_snapshot.items()]
    ending_value = inventory_value(ending_rows)
    return D(beginning_value), D(purchases_total), D(ending_value)

# sales/profit in a period
def compute_sales_and_profit(start_date_str, end_date_str):
    start = safe_parse_date_iso(start_date_str) or date.fromisoformat(start_date_str)
    end = safe_parse_date_iso(end_date_str) or date.fromisoformat(end_date_str)
    sales_total = Decimal("0.00")
    for rec in read_csv(SALES_CSV):
        rec_date = safe_parse_date_iso(rec.get("date",""))
        if rec_date is None:
            continue
        if start <= rec_date <= end:
            sales_total += D(rec.get("qty","0")) * D(rec.get("unit_price","0"))
    beginning, purchases, ending = compute_beginning_ending(start_date_str, end_date_str)
    cogs = beginning + purchases - ending
    profit = sales_total - cogs
    return D(sales_total), D(cogs), D(profit)

# monthly aggregation for a year
def monthly_aggregation(year):
    months = {m: {"sales": D("0.00"), "purchases": D("0.00"), "cogs": D("0.00"), "profit": D("0.00")} for m in range(1, 13)}
    for m in range(1, 13):
        start = date(year, m, 1)
        last_day = calendar.monthrange(year, m)[1]
        end = date(year, m, last_day)
        s = start.isoformat(); e = end.isoformat()
        sales, cogs, profit = compute_sales_and_profit(s, e)
        purchases_total = D("0.00")
        for rec in read_csv(PURCHASES_CSV):
            rd = safe_parse_date_iso(rec.get("date",""))
            if rd is None:
                continue
            if start <= rd <= end:
                purchases_total += D(rec.get("qty","0")) * D(rec.get("unit_cost","0"))
        months[m]["sales"] = sales
        months[m]["purchases"] = purchases_total
        months[m]["cogs"] = cogs
        months[m]["profit"] = profit
    return months

# -------------------------
# Export helpers (CSV & PDF)
# -------------------------
def export_monthly_report_csv(filename, year, month, metrics, settings):
    with open(filename, "w", newline='', encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["month", "year", "sales", "purchases", "cogs", "profit"])
        writer.writerow([month, year, f"{metrics['sales']:.2f}", f"{metrics['purchases']:.2f}", f"{metrics['cogs']:.2f}", f"{metrics['profit']:.2f}"])
        writer.writerow([])
        writer.writerow(["tax_setting", "value"])
        writer.writerow(["income_tax_pct", settings.get("income_tax_pct","")])
        writer.writerow(["sales_tax_pct", settings.get("sales_tax_pct","")])
        income_tax_rate = D(settings.get("income_tax_pct","0")) / Decimal(100)
        income_tax = (metrics["profit"] * income_tax_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if metrics["profit"] > 0 else D("0.00")
        sales_tax_collected = (metrics["sales"] * (D(settings.get("sales_tax_pct","0")) / Decimal(100))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        writer.writerow([])
        writer.writerow(["income_tax_rate_combined", f"{income_tax_rate:.4f}"])
        writer.writerow(["estimated_income_tax", f"{income_tax:.2f}"])
        writer.writerow(["sales_tax_collected", f"{sales_tax_collected:.2f}"])
        writer.writerow(["net_income_after_income_tax", f"{(metrics['profit'] - income_tax):.2f}"])

def export_monthly_report_pdf(filename, year, month, metrics, settings):
    c = canvas.Canvas(filename, pagesize=letter)
    width, height = letter
    x = 50; y = height - 50
    month_name = datetime(year, month, 1).strftime("%B")
    c.setFont("Helvetica-Bold", 16)
    c.drawString(x, y, f"Monthly Report - {month_name} {year}")
    y -= 26
    c.setFont("Helvetica", 11)
    lines = [
        f"Generated: {datetime.now().isoformat()}",
        "",
        f"Sales (Revenue): ${metrics['sales']:,.2f}",
        f"Purchases: ${metrics['purchases']:,.2f}",
        f"COGS (estimated): ${metrics['cogs']:,.2f}",
        f"Profit: ${metrics['profit']:,.2f}",
        "",
        f"Tax Settings:",
        f"  Income Tax %: {settings.get('income_tax_pct','')}%",
        f"  Sales Tax %: {settings.get('sales_tax_pct','')}%",
        "",
    ]
    income_tax_rate = D(settings.get("income_tax_pct","0")) / Decimal(100)
    income_tax = (metrics["profit"] * income_tax_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if metrics["profit"] > 0 else D("0.00")
    sales_tax_collected = (metrics["sales"] * (D(settings.get("sales_tax_pct","0")) / Decimal(100))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    lines += [
        f"Combined Income Tax Rate: {income_tax_rate:.2%}",
        f"Estimated Income Tax: ${income_tax:,.2f}",
        f"Sales Tax Collected: ${sales_tax_collected:,.2f}",
        f"Net Income After Income Tax: ${(metrics['profit'] - income_tax):,.2f}",
    ]
    for line in lines:
        c.drawString(x, y, line)
        y -= 16
        if y < 80:
            c.showPage(); y = height - 50
    c.showPage(); c.save()


# -------------------------
# SafeDateEntry widget (Entry + small calendar popup)
# -------------------------
import calendar as _calendar
import tkinter as tk
from tkinter import ttk
from datetime import date, datetime

WEEKDAY_NAMES = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]

class SafeDateEntry(ttk.Frame):
    def __init__(self, master, initial=None, date_format="%Y-%m-%d", **kwargs):
        super().__init__(master)
        self._date_format = date_format
        self._var = tk.StringVar()
        self.entry = ttk.Entry(self, textvariable=self._var, width=12)
        self.btn = ttk.Button(self, text="▾", width=2, command=self._open_calendar)
        self.entry.pack(side="left", fill="x", expand=True)
        self.btn.pack(side="left")
        self._popup = None
        if initial is None:
            self.set_date(date.today())
        else:
            self.set_date(initial)

    # --- public API
    def get(self):
        """Return ISO string YYYY-MM-DD (or according to date_format if changed)."""
        return self._var.get()

    def get_date(self):
        v = self.get()
        try:
            return datetime.fromisoformat(v).date()
        except Exception:
            # try custom parsing
            try:
                return datetime.strptime(v, self._date_format).date()
            except Exception:
                return None

    def set_date(self, d):
        """Accept date object or ISO string or 'YYYY-MM-DD' string."""
        if isinstance(d, str):
            # try isofirst
            try:
                _ = datetime.fromisoformat(d)
                self._var.set(d)
                return
            except Exception:
                pass
            # try parse with format
            try:
                dt = datetime.strptime(d, self._date_format)
                self._var.set(dt.date().isoformat())
                return
            except Exception:
                # fallback to today
                d = date.today()
        if isinstance(d, (date, datetime)):
            self._var.set(d.isoformat())
        else:
            self._var.set(date.today().isoformat())

    # --- popup calendar ---
    def _open_calendar(self):
        if self._popup and tk.Toplevel.winfo_exists(self._popup):
            try:
                self._popup.lift()
            except Exception:
                pass
            return

        # create popup
        self._popup = tk.Toplevel(self)
        self._popup.wm_overrideredirect(False)
        self._popup.transient(self.winfo_toplevel())
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        self._popup.geometry(f"+{x}+{y}")
        # frame
        fr = ttk.Frame(self._popup, borderwidth=1, relief="ridge")
        fr.pack(expand=True, fill="both")
        # header with month navigation
        today = self.get_date() or date.today()
        self._cal_year = today.year
        self._cal_month = today.month

        nav = ttk.Frame(fr)
        nav.pack(fill="x", pady=(6,2))
        self._prev_btn = ttk.Button(nav, text="<", width=3, command=self._prev_month)
        self._prev_btn.pack(side="left", padx=(6,2))
        self._month_lbl = ttk.Label(nav, text="", anchor="center")
        self._month_lbl.pack(side="left", padx=6, expand=True, fill="x")
        self._next_btn = ttk.Button(nav, text=">", width=3, command=self._next_month)
        self._next_btn.pack(side="right", padx=(2,6))

        # calendar grid
        self._cal_frame = ttk.Frame(fr)
        self._cal_frame.pack(padx=6, pady=6)
        self._render_calendar()

        # footer with buttons
        footer = ttk.Frame(fr)
        footer.pack(fill="x", pady=(0,6))
        ttk.Button(footer, text="Today", command=self._select_today).pack(side="left", padx=6)
        ttk.Button(footer, text="Clear", command=self._clear_date).pack(side="left", padx=6)
        ttk.Button(footer, text="Close", command=self._close_popup).pack(side="right", padx=6)

        # handle click outside: bind to root
        self._popup.focus_set()
        self._popup.grab_set()

    def _render_calendar(self):
        for w in self._cal_frame.winfo_children():
            w.destroy()
        # month label
        self._month_lbl.config(text=f"{_calendar.month_name[self._cal_month]} {self._cal_year}")
        # weekday headers
        hdr = ttk.Frame(self._cal_frame)
        hdr.pack()
        for wd in WEEKDAY_NAMES:
            ttk.Label(hdr, text=wd, width=3, anchor="center").pack(side="left", padx=1)

        # days
        cal = _calendar.Calendar(firstweekday=0)
        month_days = cal.monthdayscalendar(self._cal_year, self._cal_month)
        for week in month_days:
            row = ttk.Frame(self._cal_frame)
            row.pack()
            for d in week:
                if d == 0:
                    ttk.Label(row, text="   ", width=3).pack(side="left", padx=1, pady=1)
                else:
                    b = ttk.Button(row, text=f"{d:2d}", width=3,
                                   command=lambda day=d: self._on_day_selected(day))
                    b.pack(side="left", padx=1, pady=1)

    def _on_day_selected(self, day):
        try:
            d = date(self._cal_year, self._cal_month, day)
            self.set_date(d)
        except Exception:
            self.set_date(date.today())
        self._close_popup()

    def _prev_month(self):
        m = self._cal_month - 1
        y = self._cal_year
        if m < 1:
            m = 12; y -= 1
        self._cal_month = m; self._cal_year = y
        self._render_calendar()

    def _next_month(self):
        m = self._cal_month + 1
        y = self._cal_year
        if m > 12:
            m = 1; y += 1
        self._cal_month = m; self._cal_year = y
        self._render_calendar()

    def _select_today(self):
        self.set_date(date.today())
        self._close_popup()

    def _clear_date(self):
        self._var.set("")
        self._close_popup()

    def _close_popup(self):
        try:
            if self._popup:
                try:
                    self._popup.grab_release()
                except Exception:
                    pass
                self._popup.destroy()
        finally:
            self._popup = None
 ###################################################
def apply_purchase_to_inventory(sku, qty, unit_cost):
    items = read_csv(ITEMS_CSV)

    # Try to find the item
    found = None
    for item in items:
        if item["sku"] == sku:
            found = item
            break

    # If the sku does not exist, create it automatically
    if not found:
        found = {
            "sku": sku,
            "name": sku,
            "qty_on_hand": "0",
            "unit_cost": "0"
        }
        items.append(found)

    # Increase quantity
    current_qty = int(float(found.get("qty_on_hand", "0")))
    found["qty_on_hand"] = str(current_qty + qty)

    # Update unit cost to latest purchase
    found["unit_cost"] = str(D(unit_cost))

    # Save back to CSV
    write_csv(ITEMS_CSV, items)


####################################################
def update_inventory_from_purchases():
    items = read_csv(ITEMS_CSV)
    purchases = read_csv(PURCHASES_CSV)

    # Convert to dict for fast lookup
    items_map = {item["sku"]: item for item in items}

    for p in purchases:
        sku = p["sku"]
        qty = int(float(p["qty"] or 0))
        cost = D(p["unit_cost"] or "0")

        if sku not in items_map:
            items_map[sku] = {
                "sku": sku,
                "name": sku,
                "qty_on_hand": "0",
                "unit_cost": str(cost)
            }

        cur_qty = int(float(items_map[sku].get("qty_on_hand", "0")))
        items_map[sku]["qty_on_hand"] = str(cur_qty + qty)
        items_map[sku]["unit_cost"] = str(cost)

    write_csv(ITEMS_CSV, items_map.values())

###################################################
def update_inventory_from_sales():
    items = read_csv(ITEMS_CSV)
    sales = read_csv(SALES_CSV)

    items_map = {item["sku"]: item for item in items}

    for s in sales:
        sku = s["sku"]
        qty = int(float(s.get("qty") or 0))

        if sku not in items_map:
            continue

        cur_qty = int(float(items_map[sku].get("qty_on_hand", 0)))
        items_map[sku]["qty_on_hand"] = str(max(cur_qty - qty, 0))

    write_csv(ITEMS_CSV, items_map.values())

#################################################
def refresh_inventory_tree(self):
    # Update values before refreshing display
    update_inventory_from_purchases()
    update_inventory_from_sales()
    tree = getattr(self, "inventory_tree", None)
    if not tree:
        return

################################################
def refresh_inventory_tree(self):
    update_inventory_from_purchases()
    update_inventory_from_sales()

    tree = getattr(self, "inventory_tree", None)
    if not tree:
        return

##############################################
# -------------------------
# GUI App
# -------------------------
class App:
    def __init__(self, master):
        self.root = master
        self.root.title("Inventory + Monthly Tax Reports (Income + Sales Tax)")
        # use ttkbootstrap style
        try:
            self.style = tb.Style("darkly")
        except Exception:
            self.style = None
        self.root.geometry("1100x700")
        self.settings = load_settings()
        self.last_generated = None

        # layout
        self.sidebar = ttk.Frame(self.root, width=240)
        self.sidebar.pack(side=LEFT, fill=Y)
        self.main_frame = ttk.Frame(self.root)
        self.main_frame.pack(side=LEFT, fill=BOTH, expand=1)

        self.build_sidebar()
        self.show_dashboard()

    def build_sidebar(self):
        ttk.Label(self.sidebar, text="Tax Dashboard", font=("Segoe UI", 16, "bold")).pack(padx=12, pady=(12,6))
        buttons = [
            ("Dashboard", self.show_dashboard),
            ("Inventory", self.show_inventory),
            ("Purchases", self.show_purchases),
            ("Sales", self.show_sales),
            ("Monthly Reports", self.show_monthly_reports),
            ("Tax Settings", self.show_tax_settings),
            ("Export Current Month", self.export_current_month_dialog)
        ]
        for t, cmd in buttons:
            try:
                tb.Button(self.sidebar, text=t, bootstyle="info-outline", width=28, command=cmd).pack(padx=12, pady=6)
            except Exception:
                ttk.Button(self.sidebar, text=t, width=28, command=cmd).pack(padx=12, pady=6)

    def clear_main(self):
        for w in list(self.main_frame.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass

    def add_stat(self, parent, title, value):
        f = ttk.Frame(parent, relief="ridge", padding=8)
        f.pack(side=LEFT, padx=8, pady=8, expand=1, fill=X)
        ttk.Label(f, text=title, font=("Segoe UI", 9)).pack(anchor="w")
        ttk.Label(f, text=value, font=("Segoe UI", 14, "bold")).pack(anchor="w")

    # Dashboard
    def show_dashboard(self):
        self.clear_main()
        ttk.Label(self.main_frame, text="Dashboard", font=("Segoe UI", 20, "bold")).pack(anchor="w", padx=12, pady=12)

        # Date pickers
        date_frame = ttk.Frame(self.main_frame)
        date_frame.pack(anchor="w", padx=12, pady=6)
        ttk.Label(date_frame, text="Start Date:").pack(side=LEFT, padx=5)
        self.start_date_picker = SafeDateEntry(date_frame)
        self.start_date_picker.pack(side=LEFT, padx=6)
        ttk.Label(date_frame, text="End Date:").pack(side=LEFT, padx=5)
        self.end_date_picker = SafeDateEntry(date_frame)
        self.end_date_picker.pack(side=LEFT, padx=6)
        try:
            tb.Button(date_frame, text="Apply Dates", bootstyle="primary", command=self.update_dashboard_with_dates).pack(side=LEFT, padx=10)
        except Exception:
            ttk.Button(date_frame, text="Apply Dates", command=self.update_dashboard_with_dates).pack(side=LEFT, padx=10)

        # Default month range
        now = date.today()
        year, month = now.year, now.month
        start = date(year, month, 1)
        last_day = calendar.monthrange(year, month)[1]
        end = date(year, month, last_day)
        s, e = start.isoformat(), end.isoformat()

        sales, cogs, profit = compute_sales_and_profit(s, e)

        purchases_total = D("0.00")
        for rec in read_csv(PURCHASES_CSV):
            rd = safe_parse_date_iso(rec.get("date",""))
            if rd and start <= rd <= end:
                purchases_total += D(rec.get("qty","0")) * D(rec.get("unit_cost","0"))

        frame = ttk.Frame(self.main_frame)
        frame.pack(fill=X, padx=12)
        self.add_stat(frame, "Month", f"{start.strftime('%B %Y')}")
        self.add_stat(frame, "Sales", f"${sales:,.2f}")
        self.add_stat(frame, "Purchases", f"${purchases_total:,.2f}")
        self.add_stat(frame, "COGS", f"${cogs:,.2f}")
        self.add_stat(frame, "Profit", f"${profit:,.2f}")

        # Charts
        chart_frame = ttk.LabelFrame(self.main_frame, text="Monthly Charts (Year)")
        chart_frame.pack(fill=BOTH, expand=True, padx=12, pady=12)
        top_controls = ttk.Frame(chart_frame); top_controls.pack(anchor="w", padx=8, pady=6)
        ttk.Label(top_controls, text="Year:").pack(side=LEFT)
        self.chart_year_entry = ttk.Entry(top_controls, width=6); self.chart_year_entry.pack(side=LEFT, padx=6)
        self.chart_year_entry.insert(0, str(year))
        try:
            tb.Button(top_controls, text="Refresh Charts", bootstyle="primary", command=self.refresh_charts).pack(side=LEFT, padx=6)
        except Exception:
            ttk.Button(top_controls, text="Refresh Charts", command=self.refresh_charts).pack(side=LEFT, padx=6)
        self.chart_container = ttk.Frame(chart_frame); self.chart_container.pack(fill=BOTH, expand=1)
        self.refresh_charts()

    def update_dashboard_with_dates(self):
        s = self.start_date_picker.get()
        e = self.end_date_picker.get()
        try:
            s_iso = to_iso_date(s)
            e_iso = to_iso_date(e)
        except Exception:
            messagebox.showerror("Invalid dates", "Please use YYYY-MM-DD or choose a valid date.")
            return
        sales, cogs, profit = compute_sales_and_profit(s_iso, e_iso)
        # recompute purchases
        start = safe_parse_date_iso(s_iso); end = safe_parse_date_iso(e_iso)
        purchases_total = D("0.00")
        for rec in read_csv(PURCHASES_CSV):
            rd = safe_parse_date_iso(rec.get("date",""))
            if rd and start <= rd <= end:
                purchases_total += D(rec.get("qty","0")) * D(rec.get("unit_cost","0"))
        # show in a simple dialog
        msg = f"Period: {s_iso} -> {e_iso}\nSales: ${sales:,.2f}\nCOGS: ${cogs:,.2f}\nProfit: ${profit:,.2f}\nPurchases: ${purchases_total:,.2f}"
        messagebox.showinfo("Date Range Summary", msg)

    def refresh_charts(self):
        for w in list(self.chart_container.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass
        try:
            year = int(self.chart_year_entry.get())
        except Exception:
            messagebox.showerror("Invalid Year", "Enter a valid year")
            return
        months = monthly_aggregation(year)
        xs = list(range(1, 13))
        sales_vals = [months[m]["sales"] for m in xs]
        cogs_vals = [months[m]["cogs"] for m in xs]
        profit_vals = [months[m]["profit"] for m in xs]
        tax_vals = []
        settings = load_settings()
        income_pct = D(settings.get("income_tax_pct","0")) / Decimal(100)
        for m in xs:
            income_tax = (months[m]["profit"] * income_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if months[m]["profit"] > 0 else D("0.00")
            tax_vals.append(income_tax)
        # three chart panels
        left = ttk.Frame(self.chart_container); left.pack(side=LEFT, fill=BOTH, expand=1, padx=6, pady=6)
        mid = ttk.Frame(self.chart_container); mid.pack(side=LEFT, fill=BOTH, expand=1, padx=6, pady=6)
        right = ttk.Frame(self.chart_container); right.pack(side=LEFT, fill=BOTH, expand=1, padx=6, pady=6)
        def make_chart(parent, title, y_vals):
            fig = Figure(figsize=(4,2.4), dpi=100)
            ax = fig.add_subplot(111)
            ax.plot(xs, [float(v) for v in y_vals], marker="o")
            ax.set_title(title)
            ax.set_xticks(xs)
            ax.set_xlabel("Month")
            ax.set_ylabel("USD")
            canvas_fig = FigureCanvasTkAgg(fig, master=parent)
            canvas_fig.draw()
            widget = canvas_fig.get_tk_widget(); widget.pack(fill=BOTH, expand=1)
        make_chart(left, f"Monthly Sales {year}", sales_vals)
        make_chart(mid, f"Monthly COGS {year}", cogs_vals)
        make_chart(right, f"Monthly Profit {year}", profit_vals)
        # tax chart below
        tax_frame = ttk.Frame(self.main_frame)
        tax_frame.pack(fill=X, padx=12, pady=(0,12))
        fig = Figure(figsize=(10,2), dpi=100)
        ax = fig.add_subplot(111)
        ax.bar(xs, [float(v) for v in tax_vals])
        ax.set_title("Estimated Income Tax by Month")
        ax.set_xticks(xs)
        ax.set_xlabel("Month")
        ax.set_ylabel("USD")
        canvas_fig = FigureCanvasTkAgg(fig, master=tax_frame)
        canvas_fig.draw()
        canvas_fig.get_tk_widget().pack(fill=BOTH, expand=1)

    # Inventory view
    def show_inventory(self):
        self.clear_main()
        ttk.Label(self.main_frame, text="Inventory", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=12, pady=12)
        toolbar = ttk.Frame(self.main_frame); toolbar.pack(fill=X, padx=12, pady=(0,8))
        try:
            tb.Button(toolbar, text="Add Item", bootstyle="success", command=self.dialog_add_item).pack(side=LEFT, padx=6)
            tb.Button(toolbar, text="Edit Selected", bootstyle="secondary", command=self.dialog_edit_selected_item).pack(side=LEFT, padx=6)
            tb.Button(toolbar, text="Delete Selected", bootstyle="danger", command=self.delete_selected_item).pack(side=LEFT, padx=6)
        except Exception:
            ttk.Button(toolbar, text="Add Item", command=self.dialog_add_item).pack(side=LEFT, padx=6)
            ttk.Button(toolbar, text="Edit Selected", command=self.dialog_edit_selected_item).pack(side=LEFT, padx=6)
            ttk.Button(toolbar, text="Delete Selected", command=self.delete_selected_item).pack(side=LEFT, padx=6)
        cols = ("sku","name","qty","unit_cost","value")
        tree = ttk.Treeview(self.main_frame, columns=cols, show="headings", height=18)
        for c in cols:
            tree.heading(c, text=c.title()); tree.column(c, width=120, anchor="center")
        tree.pack(fill=BOTH, expand=1, padx=12, pady=6)
        self.inventory_tree = tree
        self.refresh_inventory_tree()

    def refresh_inventory_tree(self):
        tree = getattr(self, "inventory_tree", None)
        if not tree:
            return
        # clear safely
        try:
            for i in list(tree.get_children()):
                tree.delete(i)
        except Exception:
            # if tree is invalid, bail out
            return
        for r in read_csv(ITEMS_CSV):
            try:
                qty = D(r.get("qty_on_hand","0"))
            except Exception:
                qty = D("0")
            uc = D(r.get("unit_cost","0"))
            val = qty * uc
            try:
                tree.insert("", "end", values=(r.get("sku",""), r.get("name",""), int(qty), f"{uc:,.2f}", f"{val:,.2f}"))
            except Exception:
                # in case int(qty) fails, fallback to string quantity
                tree.insert("", "end", values=(r.get("sku",""), r.get("name",""), r.get("qty_on_hand","0"), f"{uc:,.2f}", f"{val:,.2f}"))



####################################################################################
    def dialog_add_item(self):
        d = ItemDialog(self.root)
        self.root.wait_window(d.top)
        if d.result:
            sku, name, qty, unit_cost = d.result
            save_item({"sku": sku, "name": name, "qty_on_hand": str(qty), "unit_cost": str(D(unit_cost))})
            messagebox.showinfo("Saved", "Item saved.")
            self.refresh_inventory_tree()

    def dialog_edit_selected_item(self):
        sel = self.inventory_tree.selection()
        if not sel:
            messagebox.showwarning("Select","Select an item."); return
        values = self.inventory_tree.item(sel, "values"); sku = values[0]
        rec = get_item_by_sku(sku)
        if not rec:
            messagebox.showerror("Error", "Selected item not found in CSV.")
            return
        d = ItemDialog(self.root, initial=(rec.get("sku",""), rec.get("name",""), int(float(rec.get("qty_on_hand","0") or 0)), D(rec.get("unit_cost","0"))))
        self.root.wait_window(d.top)
        if d.result:
            sku, name, qty, unit_cost = d.result
            save_item({"sku": sku, "name": name, "qty_on_hand": str(qty), "unit_cost": str(D(unit_cost))})
            messagebox.showinfo("Saved","Item updated."); self.refresh_inventory_tree()

    def delete_selected_item(self):
        sel = self.inventory_tree.selection()
        if not sel:
            messagebox.showwarning("Select","Select an item."); return
        sku = self.inventory_tree.item(sel, "values")[0]
        if messagebox.askyesno("Confirm","Delete item?"):
            delete_item(sku); self.refresh_inventory_tree()

    # Purchases view
    def show_purchases(self):
        self.clear_main()
        ttk.Label(self.main_frame, text="Purchases", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=12, pady=12)
        try:
            tb.Button(self.main_frame, text="Add Purchase", bootstyle="primary", command=self.dialog_add_purchase).pack(anchor="w", padx=12, pady=6)
        except Exception:
            ttk.Button(self.main_frame, text="Add Purchase", command=self.dialog_add_purchase).pack(anchor="w", padx=12, pady=6)
        cols = ("id","date","sku","qty","unit_cost","total")
        tree = ttk.Treeview(self.main_frame, columns=cols, show="headings", height=20)
        for c in cols:
            tree.heading(c, text=c.title()); tree.column(c, width=110, anchor="center")
        tree.pack(fill=BOTH, expand=1, padx=12, pady=6)
        self.purchases_tree = tree; self.refresh_purchases_tree()

    def refresh_purchases_tree(self):
        tree = getattr(self, "purchases_tree", None)
        if not tree:
            return
        try:
            for i in list(tree.get_children()):
                tree.delete(i)
        except Exception:
            return
        for r in read_csv(PURCHASES_CSV):
            try:
                qty_val = int(float(r.get("qty","0") or 0))
            except Exception:
                qty_val = 0
            try:
                unit_cost_val = D(r.get("unit_cost","0"))
            except Exception:
                unit_cost_val = D("0.00")
            total = D(qty_val) * unit_cost_val
            tree.insert("", "end", values=(r.get("id",""), r.get("date",""), r.get("sku",""), qty_val, f"{unit_cost_val:,.2f}", f"{total:,.2f}"))

    def dialog_add_purchase(self):
        d = PurchaseSaleDialog(self.root, kind="Purchase")
        self.root.wait_window(d.top)

        if d.result:
            sku, qty, unit_cost, dt = d.result

            # Save to purchases.csv
            save_purchase({
                "date": dt,
                "sku": sku,
                "qty": qty,
                "unit_cost": str(unit_cost)
            })

            # 🔥 Update inventory instantly
            apply_purchase_to_inventory(sku, qty, unit_cost)

            messagebox.showinfo("Saved", "Purchase recorded and inventory updated.")
            self.refresh_inventory_tree()

    # Sales view
    def show_sales(self):
        self.clear_main()
        ttk.Label(self.main_frame, text="Sales", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=12, pady=12)
        try:
            tb.Button(self.main_frame, text="Add Sale", bootstyle="warning", command=self.dialog_add_sale).pack(anchor="w", padx=12, pady=6)
        except Exception:
            ttk.Button(self.main_frame, text="Add Sale", command=self.dialog_add_sale).pack(anchor="w", padx=12, pady=6)
        cols = ("id","date","sku","qty","unit_price","total")
        tree = ttk.Treeview(self.main_frame, columns=cols, show="headings", height=20)
        for c in cols:
            tree.heading(c, text=c.title()); tree.column(c, width=110, anchor="center")
        tree.pack(fill=BOTH, expand=1, padx=12, pady=6)
        self.sales_tree = tree; self.refresh_sales_tree()

    def refresh_sales_tree(self):
        tree = getattr(self, "sales_tree", None)
        if not tree:
            return
        try:
            for i in list(tree.get_children()):
                tree.delete(i)
        except Exception:
            return
        for r in read_csv(SALES_CSV):
            try:
                qty_val = int(float(r.get("qty","0") or 0))
            except Exception:
                qty_val = 0
            try:
                unit_price_val = D(r.get("unit_price","0"))
            except Exception:
                unit_price_val = D("0.00")
            total = D(qty_val) * unit_price_val
            tree.insert("", "end", values=(r.get("id",""), r.get("date",""), r.get("sku",""), qty_val, f"{unit_price_val:,.2f}", f"{total:,.2f}"))

    def dialog_add_sale(self):
        d = PurchaseSaleDialog(self.root, kind="Sale")
        self.root.wait_window(d.top)
        if d.result:
            sku, qty, unit_price, dt = d.result
            item = get_item_by_sku(sku)
            if item:
                try:
                    if int(float(item.get("qty_on_hand","0") or 0)) < int(qty):
                        if not messagebox.askyesno("Insufficient stock", f"Stock is {item.get('qty_on_hand','0')}; allow negative?"):
                            return
                except Exception:
                    pass
            add_sale(sku, qty, D(unit_price), dt)
            messagebox.showinfo("Saved","Sale recorded.")
            try:
                self.refresh_sales_tree()
            except Exception:
                pass
            try:
                self.refresh_inventory_tree()
            except Exception:
                pass

    # Monthly Reports view
    def show_monthly_reports(self):
        self.clear_main()
        ttk.Label(self.main_frame, text="Monthly Reports", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=12, pady=12)
        top = ttk.Frame(self.main_frame); top.pack(fill=X, padx=12, pady=6)
        ttk.Label(top, text="Year:").pack(side=LEFT)
        self.report_year_entry = ttk.Entry(top, width=6); self.report_year_entry.pack(side=LEFT, padx=6)
        self.report_year_entry.insert(0, str(date.today().year))
        ttk.Label(top, text="Month (1-12):").pack(side=LEFT, padx=(12,0))
        self.report_month_entry = ttk.Entry(top, width=4); self.report_month_entry.pack(side=LEFT, padx=6)
        self.report_month_entry.insert(0, str(date.today().month))
        try:
            tb.Button(top, text="Generate", bootstyle="primary", command=self.generate_month_report).pack(side=LEFT, padx=8)
            tb.Button(top, text="Export CSV", bootstyle="secondary", command=self.export_generated_month_csv).pack(side=LEFT, padx=8)
            tb.Button(top, text="Export PDF", bootstyle="secondary", command=self.export_generated_month_pdf).pack(side=LEFT, padx=8)
        except Exception:
            ttk.Button(top, text="Generate", command=self.generate_month_report).pack(side=LEFT, padx=8)
            ttk.Button(top, text="Export CSV", command=self.export_generated_month_csv).pack(side=LEFT, padx=8)
            ttk.Button(top, text="Export PDF", command=self.export_generated_month_pdf).pack(side=LEFT, padx=8)
        self.month_result_text = tk.Text(self.main_frame, height=15); self.month_result_text.pack(fill=X, padx=12, pady=12)
        self.month_chart_frame = ttk.Frame(self.main_frame); self.month_chart_frame.pack(fill=BOTH, expand=1, padx=12, pady=12)
        self.last_generated = None

    def generate_month_report(self):
        try:
            year = int(self.report_year_entry.get()); month = int(self.report_month_entry.get())
            assert 1 <= month <= 12
        except Exception:
            messagebox.showerror("Invalid", "Enter valid year and month (1-12)."); return
        start = date(year, month, 1)
        last_day = calendar.monthrange(year, month)[1]
        end = date(year, month, last_day)
        s, e = start.isoformat(), end.isoformat()
        sales, cogs, profit = compute_sales_and_profit(s, e)
        purchases_total = D("0.00")
        for rec in read_csv(PURCHASES_CSV):
            rd = safe_parse_date_iso(rec.get("date",""))
            if rd and start <= rd <= end:
                purchases_total += D(rec.get("qty","0")) * D(rec.get("unit_cost","0"))
        settings = load_settings()
        income_pct = D(settings.get("income_tax_pct","0")) / Decimal(100)
        sales_pct = D(settings.get("sales_tax_pct","0")) / Decimal(100)
        income_tax = (profit * income_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if profit > 0 else D("0.00")
        sales_tax_collected = (sales * sales_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        net_income_after_income_tax = (profit - income_tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        metrics = {"sales": sales, "purchases": purchases_total, "cogs": cogs, "profit": profit,
                   "income_tax": income_tax, "sales_tax_collected": sales_tax_collected,
                   "net_income_after_income_tax": net_income_after_income_tax}
        self.last_generated = (year, month, metrics, settings)
        # display
        lines = [
            f"Report: {start.strftime('%B %Y')}",
            f"Period: {s} -> {e}",
            f"Sales (Revenue): ${sales:,.2f}",
            f"Purchases: ${purchases_total:,.2f}",
            f"COGS (estimated): ${cogs:,.2f}",
            f"Profit: ${profit:,.2f}",
            "-"*40,
            f"Income Tax (%): {settings.get('income_tax_pct','')}%",
            f"Sales Tax (%): {settings.get('sales_tax_pct','')}%",
            f"Estimated Income Tax: ${income_tax:,.2f}",
            f"Sales Tax Collected: ${sales_tax_collected:,.2f}",
            f"Net Income After Income Tax: ${net_income_after_income_tax:,.2f}"
        ]
        self.month_result_text.delete("1.0", tk.END); self.month_result_text.insert(tk.END, "\n".join(lines))
        # chart
        for w in list(self.month_chart_frame.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass
        fig = Figure(figsize=(6,3), dpi=100)
        ax = fig.add_subplot(111)
        categories = ["Sales","COGS","Profit"]
        values = [float(sales), float(cogs), float(profit)]
        ax.bar(categories, values)
        ax.set_title(f"{start.strftime('%B %Y')} - Summary")
        ax.set_ylabel("USD")
        canvas_fig = FigureCanvasTkAgg(fig, master=self.month_chart_frame); canvas_fig.draw()
        canvas_fig.get_tk_widget().pack(fill=BOTH, expand=1)

    def export_generated_month_csv(self):
        if not self.last_generated:
            messagebox.showwarning("No report","Generate a report first."); return
        year, month, metrics, settings = self.last_generated
        fname = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV","*.csv")], initialfile=f"report_{year}_{month}.csv")
        if not fname: return
        export_monthly_report_csv(fname, year, month, metrics, settings)
        messagebox.showinfo("Exported", f"CSV exported to {fname}")

    def export_generated_month_pdf(self):
        if not self.last_generated:
            messagebox.showwarning("No report","Generate a report first."); return
        year, month, metrics, settings = self.last_generated
        fname = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF","*.pdf")], initialfile=f"report_{year}_{month}.pdf")
        if not fname: return
        export_monthly_report_pdf(fname, year, month, metrics, settings)
        messagebox.showinfo("Exported", f"PDF exported to {fname}")

    def show_tax_settings(self):
        self.clear_main()
        ttk.Label(self.main_frame, text="Tax Settings", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=12, pady=12)
        frm = ttk.Frame(self.main_frame); frm.pack(padx=12, pady=6, anchor="w")
        settings = load_settings()
        ttk.Label(frm, text="Income Tax % (flat on profit):").grid(row=0, column=0, padx=8, pady=6, sticky="w")
        income = ttk.Entry(frm); income.grid(row=0, column=1, padx=8, pady=6); income.insert(0, settings.get("income_tax_pct","0"))
        ttk.Label(frm, text="Sales Tax % (collected on sales):").grid(row=1, column=0, padx=8, pady=6, sticky="w")
        sales = ttk.Entry(frm); sales.grid(row=1, column=1, padx=8, pady=6); sales.insert(0, settings.get("sales_tax_pct","0"))
        def save():
            ns = {"income_tax_pct": income.get().strip() or "0", "sales_tax_pct": sales.get().strip() or "0"}
            save_settings(ns); messagebox.showinfo("Saved","Tax settings saved.")
        try:
            tb.Button(frm, text="Save Settings", bootstyle="success", command=save).grid(row=2, column=0, columnspan=2, pady=12)
        except Exception:
            ttk.Button(frm, text="Save Settings", command=save).grid(row=2, column=0, columnspan=2, pady=12)

    def export_current_month_dialog(self):
        now = date.today(); year, month = now.year, now.month
        start = date(year, month, 1); end = date(year, month, calendar.monthrange(year, month)[1])
        s, e = start.isoformat(), end.isoformat()
        sales, cogs, profit = compute_sales_and_profit(s, e)
        purchases_total = D("0.00")
        for rec in read_csv(PURCHASES_CSV):
            rd = safe_parse_date_iso(rec.get("date",""))
            if rd is None:
                continue
            if start <= rd <= end:
                purchases_total += D(rec.get("qty","0")) * D(rec.get("unit_cost","0"))
        settings = load_settings()
        metrics = {"sales": sales, "purchases": purchases_total, "cogs": cogs, "profit": profit}
        choice = messagebox.askquestion("Export", "Export current month as CSV? (Yes -> CSV, No -> PDF)")
        if choice == "yes":
            fname = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV","*.csv")], initialfile=f"report_{year}_{month}.csv")
            if fname:
                export_monthly_report_csv(fname, year, month, metrics, settings); messagebox.showinfo("Exported", f"CSV to {fname}")
        else:
            fname = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF","*.pdf")], initialfile=f"report_{year}_{month}.pdf")
            if fname:
                export_monthly_report_pdf(fname, year, month, metrics, settings); messagebox.showinfo("Exported", f"PDF to {fname}")

# -------------------------
# Dialogs
# -------------------------
class ItemDialog:
    def __init__(self, parent, initial=None):
        self.top = tk.Toplevel(parent); self.top.title("Item"); self.result = None
        ttk.Label(self.top, text="SKU:").grid(row=0, column=0, padx=8, pady=6)
        self.sku = ttk.Entry(self.top); self.sku.grid(row=0, column=1, padx=8, pady=6)
        ttk.Label(self.top, text="Name:").grid(row=1, column=0, padx=8, pady=6)
        self.name = ttk.Entry(self.top); self.name.grid(row=1, column=1, padx=8, pady=6)
        ttk.Label(self.top, text="Qty On Hand:").grid(row=2, column=0, padx=8, pady=6)
        self.qty = ttk.Entry(self.top); self.qty.grid(row=2, column=1, padx=8, pady=6)
        ttk.Label(self.top, text="Unit Cost:").grid(row=3, column=0, padx=8, pady=6)
        self.unit_cost = ttk.Entry(self.top); self.unit_cost.grid(row=3, column=1, padx=8, pady=6)
        if initial:
            s, n, q, uc = initial
            self.sku.insert(0, s); self.sku.config(state="disabled")
            self.name.insert(0, n); self.qty.insert(0, str(q)); self.unit_cost.insert(0, f"{uc:.2f}")
        try:
            tb.Button(self.top, text="Save", bootstyle="success", command=self.save).grid(row=4, column=0, columnspan=2, pady=10)
        except Exception:
            ttk.Button(self.top, text="Save", command=self.save).grid(row=4, column=0, columnspan=2, pady=10)

    def save(self):
        sku = self.sku.get().strip(); name = self.name.get().strip()
        try:
            qty = int(self.qty.get() or 0); unit_cost = D(self.unit_cost.get() or "0")
        except Exception:
            messagebox.showerror("Invalid", "Check quantity or unit cost"); return
        if not sku or not name: messagebox.showerror("Invalid","SKU and Name required"); return
        self.result = (sku, name, qty, unit_cost); self.top.destroy()

class PurchaseSaleDialog:
    def __init__(self, parent, kind="Purchase"):
        self.top = tk.Toplevel(parent); self.top.title(kind); self.result = None
        ttk.Label(self.top, text="Select SKU:").grid(row=0, column=0, padx=8, pady=6)
        self.sku_cb = ttk.Combobox(self.top, values=[r.get("sku","") for r in read_csv(ITEMS_CSV)])
        self.sku_cb.grid(row=0, column=1, padx=8, pady=6)
        ttk.Label(self.top, text="Qty:").grid(row=1, column=0, padx=8, pady=6)
        self.qty = ttk.Entry(self.top); self.qty.grid(row=1, column=1, padx=8, pady=6)
        if kind == "Purchase":
            ttk.Label(self.top, text="Unit Cost:").grid(row=2, column=0, padx=8, pady=6)
        else:
            ttk.Label(self.top, text="Unit Price:").grid(row=2, column=0, padx=8, pady=6)
        self.unit_price = ttk.Entry(self.top); self.unit_price.grid(row=2, column=1, padx=8, pady=6)
        ttk.Label(self.top, text="Date:").grid(row=3, column=0, padx=8, pady=6)
        # Use SafeDateEntry for reliable date selection
        self.date_entry_widget = SafeDateEntry(self.top)
        self.date_entry_widget.grid(row=3, column=1, padx=8, pady=6)
        # default today
        self.date_entry_widget.set_date(date.today().isoformat())
        try:
            tb.Button(self.top, text="Save", bootstyle="success", command=self.save).grid(row=4, column=0, columnspan=2, pady=8)
        except Exception:
            ttk.Button(self.top, text="Save", command=self.save).grid(row=4, column=0, columnspan=2, pady=8)

    def save(self):

        sku = self.sku_cb.get().strip()
        try:
            qty = int(self.qty.get())
            unit = D(self.unit_price.get())
        except Exception:
            messagebox.showerror("Invalid", "Check qty and unit price/cost"); return
        dt_raw = self.date_entry_widget.get().strip()
        try:
            dt_iso = to_iso_date(dt_raw)
        except Exception:
            dt_iso = date.today().isoformat()
        self.result = (sku, qty, unit, dt_iso); self.top.destroy()
########################################################################

#######################################################################3
# -------------------------
# Main
# -------------------------
def ensure_initial_files():
    # Ensure settings exist
    load_settings()

if __name__ == "__main__":
    ensure_initial_files()
    root = tb.Window(themename="darkly")
    app = App(root)
    root.mainloop()
