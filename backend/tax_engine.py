"""Approximate Federal + California tax withholding estimator with editable tax tables."""

import copy
from typing import Optional

DEFAULT_TAX_TABLE = {
    "fed_std_deduction": {"MFJ": 32200.0, "Single": 16100.0},
    "ca_std_deduction": {"MFJ": 11412.0, "Single": 5706.0},
    "addl_medicare_threshold": {"MFJ": 250000.0, "Single": 200000.0},
    "fed_brackets": {
        "MFJ": [
            {"cap": 24800.0, "rate": 10.0},
            {"cap": 100800.0, "rate": 12.0},
            {"cap": 211400.0, "rate": 22.0},
            {"cap": 403550.0, "rate": 24.0},
            {"cap": 512450.0, "rate": 32.0},
            {"cap": 768700.0, "rate": 35.0},
            {"cap": None, "rate": 37.0},
        ],
        "Single": [
            {"cap": 12400.0, "rate": 10.0},
            {"cap": 50400.0, "rate": 12.0},
            {"cap": 105700.0, "rate": 22.0},
            {"cap": 201775.0, "rate": 24.0},
            {"cap": 256225.0, "rate": 32.0},
            {"cap": 640600.0, "rate": 35.0},
            {"cap": None, "rate": 37.0},
        ],
    },
    "ca_brackets": {
        "MFJ": [
            {"cap": 21512.0, "rate": 1.0},
            {"cap": 51000.0, "rate": 2.0},
            {"cap": 80492.0, "rate": 4.0},
            {"cap": 111734.0, "rate": 6.0},
            {"cap": 141214.0, "rate": 8.0},
            {"cap": 721318.0, "rate": 9.3},
            {"cap": 865574.0, "rate": 10.3},
            {"cap": 1442628.0, "rate": 11.3},
            {"cap": None, "rate": 12.3},
        ],
        "Single": [
            {"cap": 10756.0, "rate": 1.0},
            {"cap": 25500.0, "rate": 2.0},
            {"cap": 40246.0, "rate": 4.0},
            {"cap": 55867.0, "rate": 6.0},
            {"cap": 70607.0, "rate": 8.0},
            {"cap": 360659.0, "rate": 9.3},
            {"cap": 432787.0, "rate": 10.3},
            {"cap": 721314.0, "rate": 11.3},
            {"cap": None, "rate": 12.3},
        ],
    },
}


def _normalize_brackets(rows: list, fallback: list) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        return copy.deepcopy(fallback)
    cleaned = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_cap = row.get("cap")
        cap = None if raw_cap in (None, "", "inf", "Infinity") else float(raw_cap)
        rate = float(row.get("rate") or 0.0)
        cleaned.append({"cap": cap, "rate": rate})
    if not cleaned:
        return copy.deepcopy(fallback)
    cleaned.sort(key=lambda r: (1 if r["cap"] is None else 0, r["cap"] or 0.0))
    if cleaned[-1]["cap"] is not None:
        cleaned[-1]["cap"] = None
    return cleaned


def normalize_tax_table(raw: Optional[dict]) -> dict:
    table = copy.deepcopy(DEFAULT_TAX_TABLE)
    if not isinstance(raw, dict):
        return table
    for key in ("fed_std_deduction", "ca_std_deduction", "addl_medicare_threshold"):
        if isinstance(raw.get(key), dict):
            for st in ("MFJ", "Single"):
                if st in raw[key] and raw[key][st] not in (None, ""):
                    table[key][st] = round(float(raw[key][st]), 2)
    for key in ("fed_brackets", "ca_brackets"):
        if isinstance(raw.get(key), dict):
            for st in ("MFJ", "Single"):
                if st in raw[key]:
                    table[key][st] = _normalize_brackets(raw[key][st], table[key][st])
    return table


def calc_progressive_tax(taxable: float, brackets: list[dict]) -> float:
    if taxable <= 0:
        return 0.0
    tax = 0.0
    prev = 0.0
    for row in brackets:
        cap = float("inf") if row.get("cap") is None else float(row["cap"])
        rate = float(row.get("rate") or 0.0) / 100.0
        if taxable <= prev:
            break
        amt = min(taxable, cap) - prev
        tax += amt * rate
        prev = cap
    return round(tax, 2)


def _summarize_person(entries: list[dict], remaining_checks: int) -> dict:
    reg = [e for e in entries if not e.get("is_bonus")]
    bonus = [e for e in entries if e.get("is_bonus")]

    ytd_gross = sum(float(e.get("gross") or 0) for e in entries)
    ytd_pretax = sum(
        float(e.get("pretax_401k") or 0)
        + float(e.get("hsa_employee") or 0)
        + float(e.get("pretax_other") or 0)
        for e in entries
    )
    ytd_fed = sum(float(e.get("fed_tax") or 0) for e in entries)
    ytd_state = sum(float(e.get("state_tax") or 0) for e in entries)
    ytd_medicare_wages = max(
        0.0,
        ytd_gross - sum(float(e.get("hsa_employee") or 0) + float(e.get("pretax_other") or 0) for e in entries),
    )

    n_reg = len(reg)
    if n_reg > 0 and remaining_checks > 0:
        avg_reg_gross = sum(float(e.get("gross") or 0) for e in reg) / n_reg
        avg_reg_pretax = sum(
            float(e.get("pretax_401k") or 0)
            + float(e.get("hsa_employee") or 0)
            + float(e.get("pretax_other") or 0)
            for e in reg
        ) / n_reg
        avg_reg_fed = sum(float(e.get("fed_tax") or 0) for e in reg) / n_reg
        avg_reg_state = sum(float(e.get("state_tax") or 0) for e in reg) / n_reg
        avg_reg_med_wages = max(
            0.0,
            avg_reg_gross - sum(float(e.get("hsa_employee") or 0) + float(e.get("pretax_other") or 0) for e in reg) / n_reg,
        )
    else:
        avg_reg_gross = avg_reg_pretax = avg_reg_fed = avg_reg_state = avg_reg_med_wages = 0.0

    proj_gross = ytd_gross + avg_reg_gross * remaining_checks
    proj_pretax = ytd_pretax + avg_reg_pretax * remaining_checks
    proj_fed = ytd_fed + avg_reg_fed * remaining_checks
    proj_state = ytd_state + avg_reg_state * remaining_checks
    proj_med_wages = ytd_medicare_wages + avg_reg_med_wages * remaining_checks

    return {
        "ytd_gross": round(ytd_gross, 2),
        "ytd_pretax": round(ytd_pretax, 2),
        "ytd_fed": round(ytd_fed, 2),
        "ytd_state": round(ytd_state, 2),
        "proj_gross": round(proj_gross, 2),
        "proj_pretax": round(proj_pretax, 2),
        "proj_fed": round(proj_fed, 2),
        "proj_state": round(proj_state, 2),
        "proj_med_wages": round(proj_med_wages, 2),
        "regular_count": n_reg,
        "bonus_count": len(bonus),
    }


def estimate_year_tax(
    entries: list[dict],
    other_incomes: list[dict],
    meta: dict,
    tax_table: Optional[dict] = None,
) -> dict:
    table = normalize_tax_table(tax_table)
    filing = meta.get("filing_status") if meta.get("filing_status") in ("MFJ", "Single") else "MFJ"
    state_code = meta.get("state_code") or "CA"
    rem_self = max(0, int(meta.get("remaining_paychecks_self") or 0))
    rem_spouse = max(0, int(meta.get("remaining_paychecks_spouse") or 0))

    self_entries = [e for e in entries if (e.get("person") or "Self") == "Self"]
    spouse_entries = [e for e in entries if e.get("person") == "Spouse"]

    s_self = _summarize_person(self_entries, rem_self)
    s_spouse = _summarize_person(spouse_entries, rem_spouse)

    interest_income = round(sum(float(o.get("amount") or 0) for o in other_incomes), 2)
    interest_fed_withheld = round(sum(float(o.get("fed_tax_withheld") or 0) for o in other_incomes), 2)
    interest_state_withheld = round(sum(float(o.get("state_tax_withheld") or 0) for o in other_incomes), 2)

    proj_w2_gross = round(s_self["proj_gross"] + s_spouse["proj_gross"], 2)
    proj_pretax = round(s_self["proj_pretax"] + s_spouse["proj_pretax"], 2)
    proj_agi = round(max(0.0, proj_w2_gross - proj_pretax + interest_income), 2)

    fed_std = table["fed_std_deduction"][filing]
    fed_taxable = round(max(0.0, proj_agi - fed_std), 2)
    est_fed_tax = calc_progressive_tax(fed_taxable, table["fed_brackets"][filing])

    proj_med_wages = s_self["proj_med_wages"] + s_spouse["proj_med_wages"]
    addl_med_thresh = table["addl_medicare_threshold"][filing]
    est_addl_medicare = round(max(0.0, proj_med_wages - addl_med_thresh) * 0.009, 2)

    total_fed_liability = round(est_fed_tax + est_addl_medicare, 2)
    proj_fed_withheld = round(s_self["proj_fed"] + s_spouse["proj_fed"] + interest_fed_withheld, 2)

    if state_code == "CA":
        ca_std = table["ca_std_deduction"][filing]
        ca_hsa_addback = sum(float(e.get("hsa_employee") or 0) for e in entries)
        ca_agi = round(proj_agi + ca_hsa_addback, 2)
        ca_taxable = round(max(0.0, ca_agi - ca_std), 2)
        est_state_tax = calc_progressive_tax(ca_taxable, table["ca_brackets"][filing])
        if ca_taxable > 1_000_000:
            est_state_tax = round(est_state_tax + (ca_taxable - 1_000_000) * 0.01, 2)
    else:
        ca_std = 0.0
        ca_taxable = 0.0
        est_state_tax = 0.0

    proj_state_withheld = round(s_self["proj_state"] + s_spouse["proj_state"] + interest_state_withheld, 2)

    total_est_tax = round(total_fed_liability + est_state_tax, 2)
    total_proj_withheld = round(proj_fed_withheld + proj_state_withheld, 2)
    net_difference = round(total_proj_withheld - total_est_tax, 2)

    total_rem_checks = rem_self + rem_spouse
    extra_per_check = round(abs(net_difference) / total_rem_checks, 2) if (net_difference < 0 and total_rem_checks > 0) else 0.0

    return {
        "filing_status": filing,
        "state_code": state_code,
        "self": s_self,
        "spouse": s_spouse,
        "interest_income": interest_income,
        "proj_w2_gross": proj_w2_gross,
        "proj_pretax": proj_pretax,
        "proj_agi": proj_agi,
        "fed_std_deduction": fed_std,
        "fed_taxable": fed_taxable,
        "est_fed_tax": est_fed_tax,
        "est_addl_medicare": est_addl_medicare,
        "total_fed_liability": total_fed_liability,
        "proj_fed_withheld": proj_fed_withheld,
        "fed_diff": round(proj_fed_withheld - total_fed_liability, 2),
        "ca_std_deduction": ca_std,
        "ca_taxable": ca_taxable,
        "est_state_tax": est_state_tax,
        "proj_state_withheld": proj_state_withheld,
        "state_diff": round(proj_state_withheld - est_state_tax, 2),
        "total_est_tax": total_est_tax,
        "total_proj_withheld": total_proj_withheld,
        "net_difference": net_difference,
        "status": "on_track" if net_difference >= 0 else "underwithheld",
        "total_remaining_checks": total_rem_checks,
        "extra_per_paycheck": extra_per_check,
    }
