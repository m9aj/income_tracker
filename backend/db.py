import csv
import io
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from backend import tax_engine

DATA_DIR = Path("/app/data")
DB_PATH = (DATA_DIR / "income.db") if DATA_DIR.exists() else (Path(__file__).parent.parent / "income.db")

MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS pay_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tax_year INTEGER NOT NULL,
                person TEXT NOT NULL DEFAULT 'Self',
                pay_date TEXT NOT NULL DEFAULT '',
                label TEXT NOT NULL,
                is_bonus INTEGER NOT NULL DEFAULT 0,
                gross REAL NOT NULL DEFAULT 0,
                net REAL NOT NULL DEFAULT 0,
                deductions REAL NOT NULL DEFAULT 0,
                fed_tax REAL NOT NULL DEFAULT 0,
                state_tax REAL NOT NULL DEFAULT 0,
                fica_tax REAL NOT NULL DEFAULT 0,
                total_tax REAL NOT NULL DEFAULT 0,
                roth REAL NOT NULL DEFAULT 0,
                pretax_401k REAL NOT NULL DEFAULT 0,
                hsa_employee REAL NOT NULL DEFAULT 0,
                hsa_employer REAL NOT NULL DEFAULT 0,
                pretax_other REAL NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS other_income (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tax_year INTEGER NOT NULL,
                source TEXT NOT NULL,
                income_type TEXT NOT NULL DEFAULT 'Interest (1099-INT)',
                amount REAL NOT NULL DEFAULT 0,
                fed_tax_withheld REAL NOT NULL DEFAULT 0,
                state_tax_withheld REAL NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS year_meta (
                tax_year INTEGER PRIMARY KEY,
                filing_status TEXT NOT NULL DEFAULT 'MFJ',
                state_code TEXT NOT NULL DEFAULT 'CA',
                tax_refund REAL NOT NULL DEFAULT 0,
                remaining_paychecks_self INTEGER NOT NULL DEFAULT 0,
                remaining_paychecks_spouse INTEGER NOT NULL DEFAULT 0,
                finalized INTEGER NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tax_tables (
                tax_year INTEGER PRIMARY KEY,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pay_year ON pay_entries(tax_year);
            CREATE INDEX IF NOT EXISTS idx_other_year ON other_income(tax_year);
        """)
        ym_cols = {r[1] for r in conn.execute("PRAGMA table_info(year_meta)").fetchall()}
        if "fed_refund" not in ym_cols:
            conn.execute("ALTER TABLE year_meta ADD COLUMN fed_refund REAL NOT NULL DEFAULT 0")
        if "state_refund" not in ym_cols:
            conn.execute("ALTER TABLE year_meta ADD COLUMN state_refund REAL NOT NULL DEFAULT 0")
        conn.commit()


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _f(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    return round(float(val), 2)


def get_year_meta(tax_year: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM year_meta WHERE tax_year = ?", (tax_year,)).fetchone()
        if row:
            return dict(row)
    return {
        "tax_year": tax_year,
        "filing_status": "MFJ",
        "state_code": "CA",
        "tax_refund": 0.0,
        "fed_refund": 0.0,
        "state_refund": 0.0,
        "remaining_paychecks_self": 0,
        "remaining_paychecks_spouse": 0,
        "finalized": 0,
        "notes": "",
        "updated_at": "",
    }


def upsert_year_meta(tax_year: int, payload: dict) -> dict:
    cur = get_year_meta(tax_year)
    filing = payload.get("filing_status", cur["filing_status"])
    if filing not in ("MFJ", "Single"):
        filing = "MFJ"
    state_code = payload.get("state_code", cur["state_code"])
    if state_code not in ("CA", "NONE"):
        state_code = "CA"
    fed_refund = _f(payload.get("fed_refund", cur.get("fed_refund", 0.0)))
    state_refund = _f(payload.get("state_refund", cur.get("state_refund", 0.0)))
    if "fed_refund" in payload or "state_refund" in payload:
        tax_refund = round(fed_refund + state_refund, 2)
    else:
        tax_refund = _f(payload.get("tax_refund", cur["tax_refund"]))
    rem_self = max(0, int(payload.get("remaining_paychecks_self", cur["remaining_paychecks_self"]) or 0))
    rem_spouse = max(0, int(payload.get("remaining_paychecks_spouse", cur["remaining_paychecks_spouse"]) or 0))
    finalized = 1 if payload.get("finalized", cur["finalized"]) else 0
    notes = str(payload.get("notes", cur["notes"]) or "").strip()
    now = _now_iso()

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO year_meta (
                tax_year, filing_status, state_code, tax_refund, fed_refund, state_refund,
                remaining_paychecks_self, remaining_paychecks_spouse, finalized, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(tax_year) DO UPDATE SET
                filing_status = excluded.filing_status,
                state_code = excluded.state_code,
                tax_refund = excluded.tax_refund,
                fed_refund = excluded.fed_refund,
                state_refund = excluded.state_refund,
                remaining_paychecks_self = excluded.remaining_paychecks_self,
                remaining_paychecks_spouse = excluded.remaining_paychecks_spouse,
                finalized = excluded.finalized,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (tax_year, filing, state_code, tax_refund, fed_refund, state_refund, rem_self, rem_spouse, finalized, notes, now),
        )
        conn.commit()
    return get_year_meta(tax_year)


def list_entries(tax_year: Optional[int] = None) -> list[dict]:
    with get_conn() as conn:
        if tax_year is not None:
            rows = conn.execute(
                "SELECT * FROM pay_entries WHERE tax_year = ? ORDER BY pay_date ASC, id ASC",
                (tax_year,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM pay_entries ORDER BY tax_year DESC, pay_date ASC, id ASC").fetchall()
        return [dict(r) for r in rows]


def get_entry(entry_id: int) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM pay_entries WHERE id = ?", (entry_id,)).fetchone()
        return dict(row) if row else None


def _compute_tax_and_deductions(payload: dict) -> tuple[float, float]:
    fed = _f(payload.get("fed_tax"))
    state = _f(payload.get("state_tax"))
    fica = _f(payload.get("fica_tax"))
    total_tax = _f(payload.get("total_tax"))
    if total_tax == 0.0 and (fed or state or fica):
        total_tax = round(fed + state + fica, 2)

    deductions = _f(payload.get("deductions"))
    roth = _f(payload.get("roth"))
    k401 = _f(payload.get("pretax_401k"))
    hsa_emp = _f(payload.get("hsa_employee"))
    pre_other = _f(payload.get("pretax_other"))
    if deductions == 0.0 and (roth or k401 or hsa_emp or pre_other):
        deductions = round(roth + k401 + hsa_emp + pre_other, 2)
    return total_tax, deductions


def create_entry(payload: dict) -> dict:
    tax_year = int(payload["tax_year"])
    person = payload.get("person") if payload.get("person") in ("Self", "Spouse") else "Self"
    pay_date = str(payload.get("pay_date") or "").strip()
    label = str(payload.get("label") or "").strip() or pay_date or "Pay Stub"
    is_bonus = 1 if payload.get("is_bonus") else 0
    gross = _f(payload.get("gross"))
    net = _f(payload.get("net"))
    fed_tax = _f(payload.get("fed_tax"))
    state_tax = _f(payload.get("state_tax"))
    fica_tax = _f(payload.get("fica_tax"))
    roth = _f(payload.get("roth"))
    pretax_401k = _f(payload.get("pretax_401k"))
    hsa_employee = _f(payload.get("hsa_employee"))
    hsa_employer = _f(payload.get("hsa_employer"))
    pretax_other = _f(payload.get("pretax_other"))
    total_tax, deductions = _compute_tax_and_deductions(payload)
    notes = str(payload.get("notes") or "").strip()
    now = _now_iso()

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO pay_entries (
                tax_year, person, pay_date, label, is_bonus, gross, net, deductions,
                fed_tax, state_tax, fica_tax, total_tax, roth, pretax_401k,
                hsa_employee, hsa_employer, pretax_other, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tax_year, person, pay_date, label, is_bonus, gross, net, deductions,
                fed_tax, state_tax, fica_tax, total_tax, roth, pretax_401k,
                hsa_employee, hsa_employer, pretax_other, notes, now, now,
            ),
        )
        conn.commit()
        return get_entry(cur.lastrowid)


def update_entry(entry_id: int, payload: dict) -> Optional[dict]:
    ex = get_entry(entry_id)
    if not ex:
        return None
    merged = {**ex, **payload}
    person = merged.get("person") if merged.get("person") in ("Self", "Spouse") else "Self"
    pay_date = str(merged.get("pay_date") or "").strip()
    label = str(merged.get("label") or "").strip() or pay_date or "Pay Stub"
    is_bonus = 1 if merged.get("is_bonus") else 0
    total_tax, deductions = _compute_tax_and_deductions(merged)
    now = _now_iso()

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE pay_entries
            SET tax_year=?, person=?, pay_date=?, label=?, is_bonus=?, gross=?, net=?, deductions=?,
                fed_tax=?, state_tax=?, fica_tax=?, total_tax=?, roth=?, pretax_401k=?,
                hsa_employee=?, hsa_employer=?, pretax_other=?, notes=?, updated_at=?
            WHERE id=?
            """,
            (
                int(merged["tax_year"]), person, pay_date, label, is_bonus,
                _f(merged.get("gross")), _f(merged.get("net")), deductions,
                _f(merged.get("fed_tax")), _f(merged.get("state_tax")), _f(merged.get("fica_tax")),
                total_tax, _f(merged.get("roth")), _f(merged.get("pretax_401k")),
                _f(merged.get("hsa_employee")), _f(merged.get("hsa_employer")),
                _f(merged.get("pretax_other")), str(merged.get("notes") or "").strip(), now, entry_id,
            ),
        )
        conn.commit()
    return get_entry(entry_id)


def delete_entry(entry_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM pay_entries WHERE id = ?", (entry_id,))
        conn.commit()
        return cur.rowcount > 0


def list_other_income(tax_year: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM other_income WHERE tax_year = ? ORDER BY id DESC",
            (tax_year,),
        ).fetchall()
        return [dict(r) for r in rows]


def create_other_income(payload: dict) -> dict:
    tax_year = int(payload["tax_year"])
    source = str(payload.get("source") or "").strip()
    if not source:
        raise ValueError("Source name is required")
    inc_type = str(payload.get("income_type") or "Interest (1099-INT)").strip()
    amount = _f(payload.get("amount"))
    fed_wh = _f(payload.get("fed_tax_withheld"))
    st_wh = _f(payload.get("state_tax_withheld"))
    notes = str(payload.get("notes") or "").strip()
    now = _now_iso()

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO other_income (tax_year, source, income_type, amount, fed_tax_withheld, state_tax_withheld, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (tax_year, source, inc_type, amount, fed_wh, st_wh, notes, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM other_income WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def delete_other_income(oid: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM other_income WHERE id = ?", (oid,))
        conn.commit()
        return cur.rowcount > 0


def get_tax_table(tax_year: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT config_json, updated_at FROM tax_tables WHERE tax_year = ?", (tax_year,)).fetchone()
    if row:
        try:
            raw = json.loads(row["config_json"])
        except Exception:
            raw = None
        return {
            "tax_year": tax_year,
            "is_custom": True,
            "config": tax_engine.normalize_tax_table(raw),
            "updated_at": row["updated_at"],
        }
    return {
        "tax_year": tax_year,
        "is_custom": False,
        "config": tax_engine.normalize_tax_table(None),
        "updated_at": None,
    }


def upsert_tax_table(tax_year: int, config: dict) -> dict:
    normalized = tax_engine.normalize_tax_table(config)
    now = _now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO tax_tables (tax_year, config_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(tax_year) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at = excluded.updated_at
            """,
            (tax_year, json.dumps(normalized), now),
        )
        conn.commit()
    return get_tax_table(tax_year)


def delete_tax_table(tax_year: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM tax_tables WHERE tax_year = ?", (tax_year,))
        conn.commit()
        return cur.rowcount > 0


def get_yearly_summary(person: str = "Combined") -> dict:
    person = person if person in ("Combined", "Self", "Spouse") else "Combined"
    with get_conn() as conn:
        years_set = set()
        for r in conn.execute("SELECT DISTINCT tax_year FROM pay_entries").fetchall():
            years_set.add(r[0])
        for r in conn.execute("SELECT DISTINCT tax_year FROM year_meta").fetchall():
            years_set.add(r[0])
        for r in conn.execute("SELECT DISTINCT tax_year FROM other_income").fetchall():
            years_set.add(r[0])

    years_list = []
    for y in sorted(years_set):
        all_entries = list_entries(y)
        entries = all_entries if person == "Combined" else [e for e in all_entries if (e.get("person") or "Self") == person]
        others = list_other_income(y) if person == "Combined" else []
        meta = get_year_meta(y)

        if person != "Combined" and not entries:
            continue

        filing_status = meta.get("filing_status") if meta.get("filing_status") in ("MFJ", "Single") else "MFJ"
        refund_applies = (person == "Combined") or (person == "Self" and filing_status == "Single")

        gross = round(sum(e["gross"] for e in entries), 2)
        other_amt = round(sum(o["amount"] for o in others), 2)
        net_pay = round(sum(e["net"] for e in entries), 2)
        tax_refund = round(float(meta.get("tax_refund") or 0), 2) if refund_applies else 0.0
        fed_refund = round(float(meta.get("fed_refund") or 0), 2) if refund_applies else 0.0
        state_refund = round(float(meta.get("state_refund") or 0), 2) if refund_applies else 0.0
        final_net = round(net_pay + tax_refund, 2)
        fed_tax = round(sum(e["fed_tax"] for e in entries), 2)
        state_tax = round(sum(e["state_tax"] for e in entries), 2)
        fica_tax = round(sum(e["fica_tax"] for e in entries), 2)
        total_tax = round(sum(e["total_tax"] for e in entries), 2)
        total_deductions = round(sum(e["deductions"] for e in entries), 2)
        roth = round(sum(e["roth"] for e in entries), 2)
        pretax_401k = round(sum(e["pretax_401k"] for e in entries), 2)
        hsa_emp = round(sum(e["hsa_employee"] for e in entries), 2)
        hsa_work = round(sum(e["hsa_employer"] for e in entries), 2)
        hsa_total = round(hsa_emp + hsa_work, 2)
        earned_pct = round(((final_net + roth + pretax_401k + hsa_total) / gross) * 100, 2) if gross > 0 else 0.0

        reg_entries = [e for e in entries if not e["is_bonus"]]
        distinct_months = len({(e.get("pay_date") or "")[:7] for e in reg_entries if len(e.get("pay_date") or "") >= 7})
        if y == 2016 or (y == 2019 and person == "Spouse"):
            months = 6
        elif meta.get("finalized"):
            months = 12
        else:
            months = max(1, distinct_months)
        avg_monthly_net = round(sum(e["net"] for e in reg_entries) / months, 2) if reg_entries else 0.0
        avg_monthly_gross = round(sum(e["gross"] for e in reg_entries) / months, 2) if reg_entries else 0.0

        years_list.append({
            "tax_year": y,
            "person": person,
            "filing_status": filing_status,
            "refund_applies": refund_applies,
            "refund_notes": meta.get("notes") or "",
            "gross": gross,
            "other_income": other_amt,
            "net_pay": net_pay,
            "tax_refund": tax_refund,
            "fed_refund": fed_refund,
            "state_refund": state_refund,
            "final_net": final_net,
            "fed_tax": fed_tax,
            "state_tax": state_tax,
            "fica_tax": fica_tax,
            "total_tax": total_tax,
            "total_deductions": total_deductions,
            "roth": roth,
            "pretax_401k": pretax_401k,
            "hsa_total": hsa_total,
            "earned_pct": earned_pct,
            "avg_monthly_net": avg_monthly_net,
            "avg_monthly_gross": avg_monthly_gross,
            "finalized": bool(meta.get("finalized")),
            "entry_count": len(entries),
        })

    grand = {
        "gross": round(sum(y["gross"] for y in years_list), 2),
        "net_pay": round(sum(y["net_pay"] for y in years_list), 2),
        "tax_refund": round(sum(y["tax_refund"] for y in years_list), 2),
        "final_net": round(sum(y["final_net"] for y in years_list), 2),
        "total_tax": round(sum(y["total_tax"] for y in years_list), 2),
        "roth": round(sum(y["roth"] for y in years_list), 2),
        "pretax_401k": round(sum(y["pretax_401k"] for y in years_list), 2),
        "hsa_total": round(sum(y["hsa_total"] for y in years_list), 2),
    }
    grand["avg_earned_pct"] = round(
        ((grand["final_net"] + grand["roth"] + grand["pretax_401k"] + grand["hsa_total"]) / grand["gross"]) * 100, 2
    ) if grand["gross"] > 0 else 0.0

    return {"person": person, "years": years_list, "grand_totals": grand}


def _parse_money(s: str) -> float:
    if not s:
        return 0.0
    clean = re.sub(r"[^0-9.\-]", "", str(s))
    if not clean or clean in ("-", "."):
        return 0.0
    return round(float(clean), 2)


def import_sound_pay_ods(ods_bytes: bytes) -> dict:
    ns = {
        "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
        "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
        "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    }
    with zipfile.ZipFile(io.BytesIO(ods_bytes)) as z:
        root = ET.fromstring(z.read("content.xml"))

    imported_years = []
    for table in root.findall(".//table:table", ns):
        sheet_name = table.attrib.get(f"{{{ns['table']}}}name", "").strip()
        if not sheet_name.isdigit():
            continue
        year = int(sheet_name)

        raw_rows = []
        for row in table.findall(".//table:table-row", ns):
            vals = []
            for cell in row.findall(".//table:table-cell", ns):
                rep = int(cell.get(f"{{{ns['table']}}}number-columns-repeated", "1"))
                tn = cell.find(".//text:p", ns)
                v = "".join(tn.itertext()).strip() if tn is not None else ""
                if not v:
                    v = cell.get(f"{{{ns['office']}}}value", "")
                if rep > 50 and v == "":
                    continue
                vals.extend([v] * rep)
            while vals and vals[-1] == "":
                vals.pop()
            if vals:
                raw_rows.append(vals)

        # Clear existing entries for this historical year so re-import is idempotent
        with get_conn() as conn:
            conn.execute("DELETE FROM pay_entries WHERE tax_year = ?", (year,))
            conn.commit()

        tax_refund = 0.0
        for r in raw_rows:
            r = r + [""] * (12 - len(r))
            label = r[1].strip()
            low = label.lower()
            if low in ("", "2019", "pay month", "total", "year summary"):
                continue
            if low == "tax refund":
                tax_refund = _parse_money(r[3])
                continue

            gross = _parse_money(r[2])
            net = _parse_money(r[3])
            deductions = _parse_money(r[5])
            total_tax = _parse_money(r[6])
            roth = _parse_money(r[8])
            k401 = _parse_money(r[9])
            hsa_emp = _parse_money(r[10])
            hsa_work = _parse_money(r[11])

            if gross == 0 and net == 0 and total_tax == 0 and deductions == 0:
                continue

            is_bonus = 1 if low == "bonus" else 0
            if low in MONTH_MAP:
                pay_date = f"{year}-{MONTH_MAP[low]:02d}-01"
            elif is_bonus:
                pay_date = f"{year}-12-31"
            else:
                pay_date = f"{year}-01-01"

            create_entry({
                "tax_year": year,
                "person": "Self",
                "pay_date": pay_date,
                "label": label,
                "is_bonus": is_bonus,
                "gross": gross,
                "net": net,
                "deductions": deductions,
                "total_tax": total_tax,
                "roth": roth,
                "pretax_401k": k401,
                "hsa_employee": hsa_emp,
                "hsa_employer": hsa_work,
            })

        upsert_year_meta(year, {
            "tax_refund": tax_refund,
            "finalized": 1,
            "remaining_paychecks_self": 0,
            "remaining_paychecks_spouse": 0,
        })
        imported_years.append(year)

    return {"imported_years": sorted(imported_years)}


def export_csv_string() -> str:
    entries = list_entries()
    buf = io.StringIO()
    fields = [
        "tax_year", "person", "pay_date", "label", "is_bonus", "gross", "net",
        "deductions", "fed_tax", "state_tax", "fica_tax", "total_tax",
        "roth", "pretax_401k", "hsa_employee", "hsa_employer", "pretax_other", "notes",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    for e in entries:
        writer.writerow({k: e.get(k, "") for k in fields})
    return buf.getvalue()
