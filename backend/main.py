from datetime import datetime
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend import db, tax_engine

app = FastAPI(title="Income & Tax Withholding Tracker")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    db.init_db()


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/years")
def get_years(person: str = Query("Combined")):
    cur_year = datetime.now().year
    summary = db.get_yearly_summary(person=person)
    all_summary = summary if person == "Combined" else db.get_yearly_summary("Combined")
    available = sorted({y["tax_year"] for y in all_summary["years"]} | {cur_year}, reverse=True)
    summary["available_years"] = available
    summary["current_year"] = cur_year
    return summary


@app.get("/api/year/{tax_year}")
def get_year_detail(tax_year: int):
    cur_year = datetime.now().year
    entries = db.list_entries(tax_year)
    others = db.list_other_income(tax_year)
    meta = db.get_year_meta(tax_year)
    if tax_year >= cur_year:
        tax_table = db.get_tax_table(tax_year)
        estimate = tax_engine.estimate_year_tax(entries, others, meta, tax_table["config"])
    else:
        tax_table = None
        estimate = None
    all_summary = db.get_yearly_summary("Combined")
    yr_summary = next((y for y in all_summary["years"] if y["tax_year"] == tax_year), None)
    return {
        "tax_year": tax_year,
        "current_year": cur_year,
        "entries": entries,
        "other_income": others,
        "meta": meta,
        "tax_estimate": estimate,
        "tax_table": tax_table,
        "year_summary": yr_summary,
    }


@app.put("/api/year/{tax_year}/meta")
def update_year_meta(tax_year: int, payload: dict = Body(...)):
    return db.upsert_year_meta(tax_year, payload)


@app.get("/api/tax-tables/{tax_year}")
def get_tax_table(tax_year: int):
    return db.get_tax_table(tax_year)


@app.put("/api/tax-tables/{tax_year}")
def update_tax_table(tax_year: int, payload: dict = Body(...)):
    try:
        config = payload.get("config") if isinstance(payload, dict) and "config" in payload else payload
        return db.upsert_tax_table(tax_year, config)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid tax table: {e}")


@app.delete("/api/tax-tables/{tax_year}")
def reset_tax_table(tax_year: int):
    db.delete_tax_table(tax_year)
    return db.get_tax_table(tax_year)


@app.post("/api/entries")
def create_entry(payload: dict = Body(...)):
    try:
        return db.create_entry(payload)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/entries/{entry_id}")
def update_entry(entry_id: int, payload: dict = Body(...)):
    updated = db.update_entry(entry_id, payload)
    if not updated:
        raise HTTPException(status_code=404, detail="Entry not found")
    return updated


@app.delete("/api/entries/{entry_id}")
def delete_entry(entry_id: int):
    if not db.delete_entry(entry_id):
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"success": True}


@app.post("/api/other-income")
def create_other_income(payload: dict = Body(...)):
    try:
        return db.create_other_income(payload)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/other-income/{oid}")
def delete_other_income(oid: int):
    if not db.delete_other_income(oid):
        raise HTTPException(status_code=404, detail="Other income entry not found")
    return {"success": True}


@app.post("/api/import/ods")
async def import_ods(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        return db.import_sound_pay_ods(raw)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to import ODS: {e}")


@app.get("/api/export/csv")
def export_csv():
    return Response(
        content=db.export_csv_string(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=income-tracker-export.csv"},
    )


@app.get("/api/export/json")
def export_json():
    return JSONResponse(
        content={"entries": db.list_entries(), "years": db.get_yearly_summary()["years"]},
        headers={"Content-Disposition": "attachment; filename=income-tracker-export.json"},
    )


FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="static")
