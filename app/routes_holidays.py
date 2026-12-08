"""
Holiday list for the signed-in employee's office (HCCB Holiday list – 2026).

  GET /api/holidays/me              holidays for the user's office (from Azure "Office")
  GET /api/holidays/me?office=Pune  holidays for an office the user picked instead
  GET /api/holidays/offices         every office in the list

The office comes from the user's Azure profile. Azure writes it like "Bangalore - FH"; the
"- FH" / "- NH" part is ignored, and the response lists both festival (FH) and national (NH)
holidays for that office.

Register in app/main.py:
    from .routes_holidays import router as holidays_router
    app.include_router(holidays_router)
Data: app/data/holidays-2026.json (replace the file when HR publishes a new list).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends

from .sessions import SessionState, require_session

router = APIRouter(prefix="/api/holidays", tags=["holidays"])
DATA = Path(__file__).resolve().parent / "data" / "holidays-2026.json"

# Common spellings people (or Azure) use for an office that the HR list names differently.
ALIASES = {
    "bengaluru": "bangalore", "bangalore head office": "bangalore support center",
    "bengaluru head office": "bangalore support center", "head office": "bangalore support center",
    "mysuru": "mysore depot", "mysore": "mysore depot", "belagavi": "belgaum", "hubballi": "hubli",
    "kalaburagi": "gulbarga depot", "davanagere": "devenegere", "mangaluru": "mangalore depot",
    "vadodara": "baroda", "visakhapatnam": "vizag sales office", "vizag": "vizag sales office",
    "thiruvananthapuram": "trivandrum depot", "kochi": "cochin sales office", "cochin": "cochin sales office",
    "kozhikode": "calicut depot", "puducherry": "pondicherry depot", "thanjavur": "tanjore",
    "tiruchirappalli": "trichy depot", "trichy": "trichy depot", "verna": "goa plant", "pirangut": "pune plant",
    "bhubaneswar": "bhubaneshwar",
}


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def _norm(s: str | None) -> str:
    s = re.sub(r"\s*-\s*(FH|NH)\s*$", "", (s or "").strip(), flags=re.I)
    return re.sub(r"[\s\-_,]+", " ", s).strip().lower()


def match_office(raw: str | None) -> str | None:
    """'Bangalore - FH' -> 'Bangalore'. Returns the office name as written in the HR list."""
    offices = _data()["offices"]
    by_norm = {_norm(k): k for k in offices}
    n = _norm(raw)
    if not n:
        return None
    n = ALIASES.get(n, n)
    if n in by_norm:
        return by_norm[n]
    first = n.split(" ")[0]  # "Bangalore FH office" -> "bangalore"
    first = ALIASES.get(first, first)
    if first in by_norm:
        return by_norm[first]
    starts = sorted((k for k in by_norm if k.startswith(n + " ") or k.startswith(first + " ")), key=len)
    return by_norm[starts[0]] if starts else None  # "Hyderabad" -> "Hyderabad Upcountry"


def user_office_raw(user) -> str | None:
    # Azure "Office" (officeLocation). Different installs saved it under different columns.
    for attr in ("work_location", "office_location", "office", "city"):
        v = getattr(user, attr, None)
        if v:
            return str(v)
    return None


@router.get("/offices")
def offices(_: SessionState = Depends(require_session)):
    return {"year": _data()["year"], "offices": list(_data()["offices"].keys())}


@router.get("/me")
def my_holidays(office: str | None = None, state: SessionState = Depends(require_session)):
    d = _data()
    raw = office or user_office_raw(state.user)
    name = match_office(raw)
    return {
        "year": d["year"],
        "azureOffice": user_office_raw(state.user),
        "office": name,
        "matched": bool(name),
        "picked": bool(office),
        "types": d["types"],
        "holidays": d["offices"].get(name, []) if name else [],
        "offices": list(d["offices"].keys()),
    }
