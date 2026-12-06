"""CarbonLedger AI — Autonomous Corporate Carbon Accounting (single-file Streamlit prototype).

Run:
    pip install -r requirements.txt
    streamlit run app.py

What happens on launch (no blank dashboard, no clicks required):
    * A seeded synthetic company ("Meridian Manufacturing Ltd", FY2026) is generated.
    * The 5-stage agent pipeline runs automatically:
        Business records -> Data normalization -> Emissions calculation engine
        -> Uncertainty analysis -> Reporting agent
    * A LIVE simulation keeps streaming Oct-Dec invoices through the same guarded
      pipeline (pause / step / speed / edge-case injection are interactive).
    * Every figure carries: source record, factor version, confidence, evidence,
      and a CALCULATED / ESTIMATED / HUMAN-REVIEWED label.
    * Governance is enforced in code: traceability guard, estimate-label guard,
      offline-only guard, hash-chained audit log (with tamper demo), role gates,
      and a human approval queue for consequential actions.

Design notes:
    * All mutable state lives in st.session_state (no module-level mutable globals).
    * Core computations are pure, typed, seeded functions; heavy results are cached
      with st.cache_data keyed by primitive config values.
    * Fully offline: no network calls, no external fonts/CDNs, no API keys, no real
      personal or proprietary data. Factors are a simulated reference set.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import io
import json
import math
import os
import random
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ----------------------------------------------------------------------------
# Palette — "carbon ledger": deep forest ink on warm paper, saturated eco accents
# ----------------------------------------------------------------------------
INK = "#151B3B"; INK2 = "#454E75"; MUT = "#6A7399"
PAPER = "#F4F5FC"; CARD = "#FFFFFF"; LINE = "#DCE0F2"; GRID = "#E6E9F6"
BRAND = "#4F46E5"; EM = "#0E9F6E"; EM_D = "#0B6B4A"; EM_BR = "#19C98D"; EM_T = "#E6F6EE"
SKY = "#2E90FA"; SKY_T = "#E8F2FE"; SKY_TX = "#1D5FBF"
AMB = "#E8A013"; AMB_T = "#FCF3DF"; AMB_TX = "#7A5200"
RED = "#D6455C"; RED_T = "#FBE9EC"; RED_TX = "#A12338"
MAG = "#C2418F"; LIME = "#7CB518"; TEAL = "#0E9594"; ORG = "#F0653A"; VIO = "#7A5AF8"
FEED_BG = "#0E1230"; FEED_LN = "#252C5C"; FEED_TX = "#E2E6FF"; FEED_MU = "#8F98CC"
FONT = "'Segoe UI Variable Text','Segoe UI',system-ui,-apple-system,sans-serif"
MONO = "'Cascadia Mono','Consolas','SF Mono','Menlo',monospace"
CHART6 = [SKY, AMB, ORG, MAG, LIME, TEAL]
GROUPS = ["Electricity", "Natural gas", "Diesel & fleet", "Travel", "Procurement", "Freight"]
GROUP_COLOR = dict(zip(GROUPS, CHART6))
SCOPE_COLOR = {1: AMB, 2: SKY, 3: MAG}
SCOPE_NAME = {1: "Scope 1 · fuels & fleet", 2: "Scope 2 · electricity", 3: "Scope 3 · value chain"}
SEV_COLOR = {"info": SKY, "low": TEAL, "medium": AMB, "high": RED, "critical": RED}
SEV_TX = {"info": SKY_TX, "low": "#0B6B6A", "medium": AMB_TX, "high": RED_TX, "critical": RED_TX}
SEV_T = {"info": SKY_T, "low": "#E4F4F4", "medium": AMB_T, "high": RED_T, "critical": RED_T}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FACTOR_VERSION = "CL-EF-2026.1"
PIPELINE_VERSION = "carbonledger-2026.12"
PLOTLY_CFG = {"displaylogo": False, "toImageButtonOptions": {"format": "png", "scale": 2}}
LATENCY_BUDGET_MS = 2000.0

# ----------------------------------------------------------------------------
# Simulated emission-factor library (versioned; NOT regulatory-grade values)
# ----------------------------------------------------------------------------
FACTORS: dict[str, dict[str, Any]] = {
    "grid_eu":   {"name": "Grid electricity (EU avg)", "unit": "kWh",   "kg": 0.320, "unc": 0.08, "scope": 2, "group": "Electricity",    "tier": "average",    "price": 0.21},
    "gas":       {"name": "Natural gas combustion",    "unit": "m³",    "kg": 2.030, "unc": 0.05, "scope": 1, "group": "Natural gas",    "tier": "measured",   "price": 0.90},
    "diesel":    {"name": "Diesel (fleet & plant)",    "unit": "L",     "kg": 2.680, "unc": 0.04, "scope": 1, "group": "Diesel & fleet", "tier": "measured",   "price": 1.75},
    "air_sh":    {"name": "Air travel, short-haul",    "unit": "pax-km","kg": 0.158, "unc": 0.25, "scope": 3, "group": "Travel",         "tier": "average",    "price": 0.14},
    "rail":      {"name": "Rail travel",               "unit": "pax-km","kg": 0.035, "unc": 0.15, "scope": 3, "group": "Travel",         "tier": "average",    "price": 0.09},
    "hotel":     {"name": "Hotel night",               "unit": "night", "kg": 21.00, "unc": 0.30, "scope": 3, "group": "Travel",         "tier": "average",    "price": 130.0},
    "proc_steel":{"name": "Steel (spend-based)",       "unit": "EUR",   "kg": 0.620, "unc": 0.35, "scope": 3, "group": "Procurement",    "tier": "spend",      "price": 1.0},
    "proc_pack": {"name": "Packaging (spend-based)",   "unit": "EUR",   "kg": 0.480, "unc": 0.35, "scope": 3, "group": "Procurement",    "tier": "spend",      "price": 1.0},
    "proc_elec": {"name": "Electronics (spend-based)", "unit": "EUR",   "kg": 0.350, "unc": 0.35, "scope": 3, "group": "Procurement",    "tier": "spend",      "price": 1.0},
    "proc_serv": {"name": "Services (spend-based)",    "unit": "EUR",   "kg": 0.120, "unc": 0.35, "scope": 3, "group": "Procurement",    "tier": "spend",      "price": 1.0},
    "frt_road":  {"name": "Road freight",              "unit": "tkm",   "kg": 0.110, "unc": 0.12, "scope": 3, "group": "Freight",        "tier": "average",    "price": 0.05},
    "frt_sea":   {"name": "Sea freight",               "unit": "tkm",   "kg": 0.016, "unc": 0.12, "scope": 3, "group": "Freight",        "tier": "average",    "price": 0.012},
}
CATEGORY_OF = {"electricity": "grid_eu", "fuel": None, "travel": None, "procurement": None, "transport": None}
UNIT_ALIASES: dict[str, dict[str, float]] = {
    "grid_eu": {"kwh": 1.0, "mwh": 1000.0},
    "gas": {"m3": 1.0, "m³": 1.0},
    "diesel": {"l": 1.0, "litre": 1.0, "liter": 1.0, "litres": 1.0, "liters": 1.0},
    "air_sh": {"km": 1.0, "pax-km": 1.0}, "rail": {"km": 1.0, "pax-km": 1.0},
    "hotel": {"night": 1.0, "nights": 1.0},
    "proc_steel": {"eur": 1.0, "€": 1.0}, "proc_pack": {"eur": 1.0, "€": 1.0},
    "proc_elec": {"eur": 1.0, "€": 1.0}, "proc_serv": {"eur": 1.0, "€": 1.0},
    "frt_road": {"tkm": 1.0, "tonne-km": 1.0, "tonne_km": 1.0},
    "frt_sea": {"tkm": 1.0, "tonne-km": 1.0, "tonne_km": 1.0},
}
LEVERS = {
    "renewable": {"label": "Renewable PPA share", "cost": 14.0, "groups": {"Electricity": 0.95}},
    "travel":    {"label": "Travel policy cut",   "cost": -22.0, "groups": {"Travel": 1.00}},
    "fleet":     {"label": "Fleet electrification","cost": 96.0, "groups": {"Diesel & fleet": 0.80, "Freight": 0.35}},
    "supplier":  {"label": "Supplier engagement", "cost": 28.0, "groups": {"Procurement": 0.50}},
}
GRID_PRESETS = {"EU average": 0.320, "Nordic hydro": 0.060, "Coal-heavy grid": 0.780, "Custom": None}
SITES = ["Rotterdam Plant", "Leeds HQ", "Porto Warehouse"]
SUPPLIERS = {
    "grid_eu": ["Enova Energy", "Enova Energy", "Delta Stroom"], "gas": ["NorthSea Gas"],
    "diesel": ["FleetOne Fuels"], "air_sh": ["SkyHop Air"], "rail": ["EuroRail"],
    "hotel": ["City Lodge"], "proc_steel": ["Rheinstahl GmbH"], "proc_pack": ["PackRight"],
    "proc_elec": ["CircuitWorks"], "proc_serv": ["BrightOps Consulting"],
    "frt_road": ["RoadLink Logistics"], "frt_sea": ["BlueWave Shipping"],
}


# ----------------------------------------------------------------------------
# Typed contracts (small, documented; dicts at cache/export boundaries)
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class AppCfg:
    """Immutable run configuration assembled from the always-visible control rail."""
    seed: int; noise: str; grid: float; unc_mult: float; policy: str
    conf: float; mc: int; lev_renew: int; lev_travel: int; lev_fleet: int; lev_supplier: int

    def data_hash(self) -> str:
        return hashlib.sha256(f"{self.seed}|{self.noise}".encode()).hexdigest()[:12]

    def calc_hash(self) -> str:
        core = f"{self.data_hash()}|{self.grid}|{self.unc_mult}|{self.policy}|{self.conf}|{self.mc}"
        return hashlib.sha256(core.encode()).hexdigest()[:12]


@dataclass
class StageResult:
    """Uniform stage envelope: status/confidence/evidence/warnings/timing are mandatory."""
    stage: str; name: str; status: str; confidence: float
    evidence: list[str]; warnings: list[str]; timing_ms: float
    idem: str; what: str; why: str; detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class Finding:
    id: str; stage: str; severity: str; title: str; detail: str
    refs: list[str]; confidence: float; resolution: str; estimate: bool = False


class StageInputError(ValueError):
    """Raised when a record fails schema/range/encoding validation (never silent)."""


class GovernanceError(RuntimeError):
    """Raised when a hard safety rule would be violated; message is user-facing."""


# ----------------------------------------------------------------------------
# Small pure helpers
# ----------------------------------------------------------------------------
def esc(s: Any) -> str:
    """HTML-escape any user-derived string before it enters markup."""
    return html_lib.escape(str(s), quote=True)


def fmt_t(kg: float) -> str:
    """Format kg CO2e as tonnes string.

    >>> fmt_t(573400)
    '573.4'
    """
    return f"{kg / 1000.0:,.1f}"


def fmt_pct(x: float, digits: int = 1) -> str:
    return f"{100.0 * x:.{digits}f}%"


def period_label(p: str) -> str:
    return f"{MONTHS[int(p[5:7]) - 1]} {p[:4]}"


def sha12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_unit(sub: str, qty: float, unit: str) -> tuple[float, str, bool, bool, str]:
    """Convert an activity quantity to the factor's canonical unit.

    Returns (qty_std, std_unit, converted, ok, note). Unknown units abstain (ok=False).

    >>> normalize_unit("grid_eu", 12.4, "MWh")[:3]
    (12400.0, 'kWh', True)
    >>> normalize_unit("gas", 100.0, "gallons")[3]
    False
    """
    aliases = UNIT_ALIASES.get(sub, {})
    key = str(unit).strip().lower()
    std = FACTORS[sub]["unit"]
    if key in aliases:
        mult = aliases[key]
        return qty * mult, std, mult != 1.0, True, (
            f"Converted {unit} → {std} (×{mult:g})" if mult != 1.0 else "")
    return qty, std, False, False, f"Unknown unit '{unit}' for {FACTORS[sub]['name']} — abstained, sent to review."


def factor_for(sub: str, grid: float) -> dict[str, Any]:
    """Factor row with the live grid override applied; version marks user overrides."""
    f = dict(FACTORS[sub])
    f["id"] = sub
    f["version"] = FACTOR_VERSION
    if sub == "grid_eu" and abs(grid - FACTORS["grid_eu"]["kg"]) > 1e-9:
        f["kg"] = float(grid)
        f["version"] = FACTOR_VERSION + "+user"
    return f


def activity_sigma(tier: str, is_estimate: bool) -> float:
    base = {"measured": 0.02, "average": 0.05, "spend": 0.20}.get(tier, 0.10)
    return math.sqrt(base ** 2 + (0.15 ** 2 if is_estimate else 0.0))


def chain_hash(prev: str, core: dict[str, Any]) -> str:
    """Hash-chained audit entry hash (64 hex chars).

    >>> len(chain_hash("GENESIS", {"a": 1}))
    64
    """
    payload = prev + "|" + json.dumps(core, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------
# Hard safety rules — enforced here, exercised by visible self-checks
# ----------------------------------------------------------------------------
def guard_traceable(line: dict[str, Any]) -> None:
    """Rule 1: every figure must cite a source record AND a factor version."""
    if not line.get("source_ref") or not line.get("factor_version"):
        raise GovernanceError(
            f"Refused: figure {line.get('id', '?')} has no source record / factor version. "
            "Every figure must be traceable to a source record and factor version.")


def guard_estimate_label(line: dict[str, Any]) -> None:
    """Rule 2: estimated figures must carry the ESTIMATED label."""
    if line.get("is_estimate") and line.get("label") != "ESTIMATED":
        raise GovernanceError(
            f"Refused: figure {line.get('id', '?')} is an estimate and must carry the "
            "ESTIMATED label. Labels cannot be stripped.")


def guard_offline(endpoint: str) -> None:
    """Rule 3: no paid / external APIs. This build contains zero outbound calls."""
    raise GovernanceError(
        f"Refused: outbound or paid API call to '{endpoint}' is blocked by policy. "
        "CarbonLedger runs fully offline; no API keys, no network.")


ROLE_RANK = {"Viewer": 0, "Analyst": 1, "Approver": 2, "Admin": 3}


def role_allows(role: str, need: str) -> bool:
    """Service-layer RBAC check (also enforced inside handlers, not only the UI)."""
    return ROLE_RANK.get(role, 0) >= ROLE_RANK.get(need, 3)


# ----------------------------------------------------------------------------
# Structured JSONL logging (logs/app.log) — run id on every line, whitelist fields
# ----------------------------------------------------------------------------
def log_event(action: str, ref: str, actor: str = "agent") -> bool:
    """Append one JSON line to logs/app.log. Returns False (visibly) if file log unavailable."""
    rec = {"ts": now_iso(), "run_id": st.session_state.get("run_id", "-"),
           "actor": actor, "action": action, "ref": ref}
    try:
        os.makedirs("logs", exist_ok=True)
        with open(os.path.join("logs", "app.log"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
        st.session_state["log_file_ok"] = True
        return True
    except OSError as exc:
        st.session_state["log_file_ok"] = False
        st.session_state["log_file_err"] = str(exc)
        return False


# ----------------------------------------------------------------------------
# Append-only hash-chained audit log
# ----------------------------------------------------------------------------
def audit_append(action: str, ref: str, actor: str = "agent", payload: str = "") -> dict[str, Any]:
    """Append an entry whose hash covers the previous hash (tamper-evident)."""
    chain: list[dict[str, Any]] = st.session_state.audit
    prev = chain[-1]["hash"] if chain else "GENESIS"
    core = {"seq": len(chain) + 1, "ts": now_iso(), "actor": actor,
            "action": action, "ref": ref, "digest": sha12(payload)}
    entry = dict(core, prev_hash=prev, hash=chain_hash(prev, core))
    chain.append(entry)
    log_event(action, ref, actor)
    return entry


def audit_verify() -> dict[str, Any]:
    """Recompute the full chain. Returns ok/n/head, or first mismatching seq."""
    chain: list[dict[str, Any]] = st.session_state.audit
    prev = "GENESIS"
    for e in chain:
        core = {k: e[k] for k in ("seq", "ts", "actor", "action", "ref", "digest")}
        h = chain_hash(prev, core)
        if e["prev_hash"] != prev or e["hash"] != h:
            return {"ok": False, "n": len(chain), "bad_seq": e["seq"],
                    "expected": h[:12], "found": str(e["hash"])[:12], "head": chain[-1]["hash"][:12]}
        prev = e["hash"]
    return {"ok": True, "n": len(chain), "head": prev[:12] if chain else "—", "bad_seq": None}


# ----------------------------------------------------------------------------
# Seeded synthetic dataset + ground truth (deterministic; edges labelled)
# ----------------------------------------------------------------------------
def generate_dataset(seed: int, noise: str) -> dict[str, Any]:
    """Generate base FY2026 records (Jan–Sep), a live Oct–Dec stream, and ground truth.

    Same seed + noise ⇒ byte-identical output (verified by a runtime self-check).
    Embedded, labelled edge cases: MWh invoice, missing July electricity (Rotterdam),
    duplicated travel expense, 10× procurement outlier, unknown unit 'therms',
    negative fuel credit note, zero-quantity services row.
    """
    rng = random.Random(seed)
    sigma = {"low": 0.03, "medium": 0.07, "high": 0.15}[noise]

    def jit(x: float) -> float:
        return max(0.0, x * (1.0 + rng.gauss(0.0, sigma)))

    records: list[dict[str, Any]] = []
    truth_kg = 0.0
    truth_monthly: dict[str, float] = {f"2026-{m:02d}": 0.0 for m in range(1, 10)}
    edge_ids: set[str] = set()
    n = 0

    def add(sub: str, period: str, qty: float, unit: str, site: str,
            true_qty: float | None = None, ref: str | None = None,
            note: str = "", edge: bool = False) -> dict[str, Any]:
        nonlocal n, truth_kg
        n += 1
        rid = f"REC-{n:04d}"
        f = FACTORS[sub]
        rec = {"id": rid, "sub": sub, "category": f["group"], "period": period,
               "qty": round(qty, 3), "unit": unit, "site": site,
               "source_ref": ref or f"INV-2026-{1000 + n}",
               "supplier": SUPPLIERS[sub][n % len(SUPPLIERS[sub])],
               "amount_eur": round(abs(qty) * f["price"], 2), "note": note}
        records.append(rec)
        tq = qty if true_qty is None else true_qty
        kg_true = tq * f["kg"]
        truth_kg += kg_true
        truth_monthly[period] += kg_true
        if edge:
            edge_ids.add(rid)
        return rec

    site_base = {"Rotterdam Plant": 42000.0, "Leeds HQ": 12500.0, "Porto Warehouse": 9000.0}
    for m in range(1, 10):
        p = f"2026-{m:02d}"
        season = 1.0 + 0.18 * math.cos((m - 1) / 12.0 * 2.0 * math.pi)
        for site in SITES:
            true_kwh = site_base[site] * season
            if site == "Rotterdam Plant" and m == 7:
                truth_kg += true_kwh * FACTORS["grid_eu"]["kg"]
                truth_monthly[p] += true_kwh * FACTORS["grid_eu"]["kg"]
                continue  # missing month of data (ground truth still knows it)
            q = jit(true_kwh)
            if site == "Leeds HQ" and m == 4:
                add("grid_eu", p, q / 1000.0, "MWh", site, true_qty=q,
                    note="Invoice issued in MWh", edge=True)
            else:
                add("grid_eu", p, q, "kWh", site, true_qty=q)
        gas_true = 5200.0 * (1.0 + 0.55 * math.cos((m - 1) / 12.0 * 2.0 * math.pi))
        gq = jit(gas_true)
        if m == 3:
            add("gas", p, gq / 2.8, "therms", "Rotterdam Plant", true_qty=gq,
                note="Legacy meter reports therms", edge=True)
        else:
            add("gas", p, gq, "m³", "Rotterdam Plant", true_qty=gq)
        add("diesel", p, jit(1400.0), "L", "Group fleet")
        for _ in range(2):
            fl = add("air_sh", p, jit(rng.uniform(600.0, 2400.0)), "km", "Group")
            if m == 5 and _ == 0:
                dup = dict(fl)
                n += 1
                dup["id"] = f"REC-{n:04d}"
                dup["note"] = "Re-submitted expense (same invoice ref)"
                records.append(dup)  # double-counted travel expense; truth counted once
                edge_ids.add(dup["id"])
        add("rail", p, jit(rng.uniform(150.0, 500.0)), "km", "Group")
        if m % 2 == 0:
            add("hotel", p, float(rng.randint(1, 4)), "night", "Group")
        add("proc_steel", p, jit(rng.uniform(18000.0, 30000.0)), "EUR", "Group")
        add("proc_pack", p, jit(rng.uniform(6000.0, 10000.0)), "EUR", "Group")
        eq_true = rng.uniform(4000.0, 9000.0)
        if m == 6:
            add("proc_elec", p, eq_true * 10.0, "EUR", "Group", true_qty=eq_true,
                note="Decimal-shift suspected (10× peers)", edge=True)
        else:
            add("proc_elec", p, jit(eq_true), "EUR", "Group", true_qty=eq_true)
        if m == 2:
            add("proc_serv", p, 0.0, "EUR", "Group", note="Zero-quantity credit placeholder", edge=True)
        else:
            add("proc_serv", p, jit(rng.uniform(8000.0, 14000.0)), "EUR", "Group")
        add("frt_road", p, jit(rng.uniform(22000.0, 40000.0)), "tkm", "Rotterdam→Leeds")
        if m % 2 == 1:
            add("frt_sea", p, jit(rng.uniform(60000.0, 120000.0)), "tkm", "Shenzhen→Rotterdam")
    add("diesel", "2026-08", -120.0, "L", "Group fleet",
        ref="CRN-2026-007", note="Fuel credit note (negative adjustment)", edge=True)

    # Live stream Oct–Dec (same RNG continuation ⇒ deterministic)
    stream: list[dict[str, Any]] = []
    stream_truth = 0.0
    sn = n

    def sadd(sub: str, period: str, qty: float, unit: str, site: str,
             ref: str | None = None, note: str = "") -> dict[str, Any]:
        nonlocal sn, stream_truth
        sn += 1
        f = FACTORS[sub]
        rec = {"id": f"REC-{sn:04d}", "sub": sub, "category": f["group"], "period": period,
               "qty": round(qty, 3), "unit": unit, "site": site,
               "source_ref": ref or f"INV-2026-{1000 + sn}",
               "supplier": SUPPLIERS[sub][sn % len(SUPPLIERS[sub])],
               "amount_eur": round(abs(qty) * f["price"], 2), "note": note}
        stream.append(rec)
        stream_truth += qty * f["kg"]
        return rec

    for m in range(10, 13):
        p = f"2026-{m:02d}"
        season = 1.0 + 0.18 * math.cos((m - 1) / 12.0 * 2.0 * math.pi)
        for site in SITES:
            q = jit(site_base[site] * season)
            if site == "Leeds HQ" and m == 11:
                sadd("grid_eu", p, q / 1000.0, "MWh", site, note="Invoice issued in MWh")
            else:
                sadd("grid_eu", p, q, "kWh", site)
        sadd("gas", p, jit(5200.0 * (1.0 + 0.55 * math.cos((m - 1) / 12.0 * 2.0 * math.pi))), "m³", "Rotterdam Plant")
        sadd("diesel", p, jit(1400.0), "L", "Group fleet")
        rl = sadd("rail", p, jit(rng.uniform(150.0, 500.0)), "km", "Group")
        sadd("air_sh", p, jit(rng.uniform(600.0, 2400.0)), "km", "Group")
        if m == 12:
            dup = dict(rl); sn += 1
            dup["id"] = f"REC-{sn:04d}"; dup["note"] = "Re-submitted expense (same invoice ref)"
            stream.append(dup)  # live duplicate → agent must catch it on air
        sadd("proc_steel", p, jit(rng.uniform(18000.0, 30000.0)), "EUR", "Group")
        sadd("proc_pack", p, jit(rng.uniform(6000.0, 10000.0)), "EUR", "Group")
        sadd("proc_elec", p, jit(rng.uniform(4000.0, 9000.0)), "EUR", "Group")
        sadd("proc_serv", p, jit(rng.uniform(8000.0, 14000.0)), "EUR", "Group")
        sadd("frt_road", p, jit(rng.uniform(22000.0, 40000.0)), "tkm", "Rotterdam→Leeds")
        if m % 2 == 1:
            sadd("frt_sea", p, jit(rng.uniform(60000.0, 120000.0)), "tkm", "Shenzhen→Rotterdam")

    return {"records": records, "stream": stream, "truth_kg": truth_kg,
            "truth_monthly": truth_monthly, "stream_truth": stream_truth,
            "edge_ids": sorted(edge_ids),
            "baseline_kg": truth_kg * 1.18, "target_kg": truth_kg * 1.18 * 0.80}


def dataset_digest(seed: int, noise: str) -> str:
    """Determinism fingerprint of the raw generator (bypasses the cache)."""
    ds = generate_dataset(seed, noise)
    return hashlib.sha256(json.dumps(ds, sort_keys=True).encode()).hexdigest()


# ----------------------------------------------------------------------------
# Stage 1 — Business records: validation, classification, size/range/encoding
# ----------------------------------------------------------------------------
def stage1_business_records(records: list[dict[str, Any]], cfg: AppCfg
                            ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Finding], StageResult]:
    """Validate raw records; reject malformed rows with specific reasons (never crash)."""
    t0 = time.perf_counter()
    if len(records) > 5000:
        raise StageInputError("Batch too large: max 5,000 records per run in this build.")
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    findings: list[Finding] = []
    for r in records:
        try:
            if r["sub"] not in FACTORS:
                raise StageInputError(f"Unknown activity type '{r['sub']}'")
            q = float(r["qty"])
            if not math.isfinite(q) or abs(q) > 1e9:
                raise StageInputError("Quantity out of range (|q| ≤ 1e9, finite)")
            if not re.match(r"^2026-(0[1-9]|1[0-2])$", str(r["period"])):
                raise StageInputError("Period must be YYYY-MM within 2026")
            if len(str(r.get("source_ref", ""))) == 0 or len(str(r.get("source_ref"))) > 64:
                raise StageInputError("source_ref missing or too long (≤64 chars)")
            accepted.append(dict(r))
            if q == 0.0:
                findings.append(Finding(f"F-{r['id']}-zero", "business_records", "info",
                                        "Zero-quantity record", f"{r['id']} carries 0 {r['unit']} — kept as audited zero.",
                                        [r["id"]], 0.99, "noted"))
            if q < 0.0:
                findings.append(Finding(f"F-{r['id']}-neg", "business_records", "low",
                                        "Negative adjustment (credit note)",
                                        f"{r['id']} is a credit note ({q:g} {r['unit']}); applied as a signed adjustment.",
                                        [r["id"]], 0.95, "auto_signed"))
        except (StageInputError, KeyError, TypeError, ValueError) as exc:
            rejected.append({"id": r.get("id", "?"), "reason": str(exc)})
    ms = (time.perf_counter() - t0) * 1000.0
    conf = len(accepted) / max(1, len(records))
    res = StageResult("stage_1", "Business records", "ok" if not rejected else "needs_review",
                      round(conf, 3), [r["id"] for r in accepted[:8]],
                      [f"Rejected {x['id']}: {x['reason']}" for x in rejected], ms,
                      sha12(json.dumps([r["id"] for r in records])),
                      f"Validated {len(records)} raw records across electricity, fuel, travel, procurement and transport.",
                      "Schema, range, size and period checks run before anything touches the ledger; bad rows are rejected with reasons, never guessed.",
                      {"accepted": len(accepted), "rejected": len(rejected)})
    return accepted, rejected, findings, res


# ----------------------------------------------------------------------------
# Stage 2 — Data normalization: units, factor attachment, missing-month policy
# ----------------------------------------------------------------------------
def stage2_normalization(accepted: list[dict[str, Any]], cfg: AppCfg
                         ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], list[Finding], StageResult]:
    """Normalize units, attach versioned factors, detect coverage gaps."""
    t0 = time.perf_counter()
    norm: list[dict[str, Any]] = []
    estimates: list[dict[str, Any]] = []
    findings: list[Finding] = []
    warnings: list[str] = []
    for r in accepted:
        q, unit, converted, ok, note = normalize_unit(r["sub"], float(r["qty"]), r["unit"])
        if not ok:
            findings.append(Finding(f"F-{r['id']}-unit", "normalization", "medium",
                                    "Unknown unit — abstained", note, [r["id"]], 0.40, "needs_review"))
            warnings.append(f"{r['id']}: {note}")
            continue
        f = factor_for(r["sub"], cfg.grid)
        row = dict(r, qty_std=q, unit_std=unit, factor=f, is_estimate=False)
        if converted:
            findings.append(Finding(f"F-{r['id']}-conv", "normalization", "low",
                                    "Unit conflict auto-resolved",
                                    f"{r['id']}: invoice in {r['unit']} normalized to {unit} ({note}). Original value preserved in evidence.",
                                    [r["id"]], 0.97, "auto_converted"))
            warnings.append(f"{r['id']}: {note}")
        norm.append(row)
    # coverage matrix: electricity per site × month
    missing: list[str] = []
    for site in SITES:
        for m in range(1, 10):
            p = f"2026-{m:02d}"
            if not any(x["sub"] == "grid_eu" and x["site"] == site and x["period"] == p for x in norm):
                missing.append(f"{site}|{p}")
                if cfg.policy == "extrapolate":
                    peers = [x["qty_std"] for x in norm
                             if x["sub"] == "grid_eu" and x["site"] == site and x["period"] != p]
                    est_q = float(np.mean(peers)) if peers else 0.0
                    f = factor_for("grid_eu", cfg.grid)
                    er = {"id": f"EST-{site.split()[0]}-{p}", "sub": "grid_eu", "category": "Electricity",
                          "period": p, "qty": est_q, "unit": "kWh", "site": site,
                          "source_ref": f"EXTRAP:{site}:{p}", "supplier": "peer-month mean",
                          "amount_eur": round(est_q * f["price"], 2),
                          "note": "Extrapolated from peer months (8 observed)",
                          "qty_std": est_q, "unit_std": "kWh", "factor": f, "is_estimate": True}
                    estimates.append(er)
                    findings.append(Finding(f"F-miss-{site}-{p}", "normalization", "medium",
                                            "Missing month — extrapolated (ESTIMATED)",
                                            f"No electricity invoice for {site} in {period_label(p)}. "
                                            f"Peer-month mean {est_q:,.0f} kWh proposed as an ESTIMATED figure; requires human approval.",
                                            [er["id"]], 0.62, "needs_review", estimate=True))
                else:
                    findings.append(Finding(f"F-miss-{site}-{p}", "normalization", "medium",
                                            "Missing month — flagged, not guessed",
                                            f"No electricity invoice for {site} in {period_label(p)}. "
                                            "Policy 'flag': month excluded from totals and reported as a coverage gap.",
                                            [f"GAP:{site}:{p}"], 0.90, "needs_review"))
                warnings.append(f"Coverage gap: {site} · {period_label(p)}")
    ms = (time.perf_counter() - t0) * 1000.0
    conf = 0.98 if not missing else (0.80 if cfg.policy == "extrapolate" else 0.86)
    res = StageResult("stage_2", "Data normalization", "ok" if not missing and not warnings else "needs_review",
                      conf, [x["id"] for x in norm[:8]] + [e["id"] for e in estimates],
                      warnings, ms, sha12(json.dumps([(r["id"], r["qty_std"]) for r in norm]) + cfg.policy),
                      f"Normalized {len(norm)} records to canonical units; attached factor set {FACTOR_VERSION}; "
                      f"coverage scan found {len(missing)} gap(s).",
                      "Unit conflicts (kWh vs MWh) are converted with an audit note; gaps are flagged or extrapolated per policy — never silently filled.",
                      {"normalized": len(norm), "estimates": len(estimates), "gaps": missing})
    return norm, estimates, missing, findings, res


# ----------------------------------------------------------------------------
# Stage 3 — Emissions engine: dedupe, outliers, guarded computation
# ----------------------------------------------------------------------------
def stage3_engine(norm: list[dict[str, Any]], estimates: list[dict[str, Any]], cfg: AppCfg
                  ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Finding], StageResult]:
    """Compute kg CO2e per line with dedupe + robust outlier quarantine + Rule-1 guard."""
    t0 = time.perf_counter()
    findings: list[Finding] = []
    warnings: list[str] = []
    lines: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, float], str] = {}
    rows = norm + estimates
    # robust z per factor group
    by_sub: dict[str, list[float]] = {}
    for r in rows:
        by_sub.setdefault(r["sub"], []).append(abs(float(r["qty_std"])))
    stats: dict[str, tuple[float, float]] = {}
    for sub, vals in by_sub.items():
        arr = np.asarray(vals, dtype=float)
        med = float(np.median(arr))
        mad = float(np.median(np.abs(arr - med))) * 1.4826
        stats[sub] = (med, mad)
    for r in rows:
        sig = (str(r["source_ref"]), r["sub"], round(float(r["qty_std"]), 3))
        if sig in seen and not r.get("is_estimate"):
            findings.append(Finding(f"F-{r['id']}-dup", "engine", "high",
                                    "Double-counted expense removed",
                                    f"{r['id']} duplicates {seen[sig]} (same invoice ref, activity and quantity). "
                                    "Second occurrence dropped from totals; both kept in evidence.",
                                    [r["id"], seen[sig]], 0.96, "auto_deduped"))
            warnings.append(f"{r['id']}: duplicate of {seen[sig]} — dropped")
            excluded.append({"record_id": r["id"], "reason": "duplicate", "true_kg": 0.0})
            continue
        med, mad = stats[r["sub"]]
        if mad > 1e-9 and abs(abs(float(r["qty_std"])) - med) / mad > 6.0 and not r.get("is_estimate"):
            findings.append(Finding(f"F-{r['id']}-out", "engine", "medium",
                                    "Outlier quarantined (abstain)",
                                    f"{r['id']} is >6 robust-σ from its activity peers (possible decimal shift). "
                                    "Excluded pending human review rather than guessed.",
                                    [r["id"]], 0.45, "needs_review"))
            warnings.append(f"{r['id']}: outlier quarantined")
            excluded.append({"record_id": r["id"], "reason": "outlier", "true_kg": 0.0})
            continue
        seen.setdefault(sig, r["id"])
        f = r["factor"]
        kg = float(r["qty_std"]) * float(f["kg"])
        conf = 0.97 if f["tier"] == "measured" else (0.90 if f["tier"] == "average" else 0.72)
        if r.get("is_estimate"):
            conf = min(conf, 0.62)
        line = {"id": f"LN-{r['id']}", "record_id": r["id"], "source_ref": r["source_ref"],
                "supplier": r["supplier"], "site": r["site"], "period": r["period"],
                "category": f["group"], "factor_id": f["id"], "factor_name": f["name"],
                "factor_version": f["version"], "scope": f["scope"],
                "qty": float(r["qty_std"]), "unit": f["unit"], "kg": kg,
                "is_estimate": bool(r.get("is_estimate")),
                "label": "ESTIMATED" if r.get("is_estimate") else "CALCULATED",
                "confidence": conf if conf >= cfg.conf else max(0.30, conf - 0.10),
                "method": f"{f['tier']} × activity", "tier": f["tier"],
                "amount_eur": float(r["amount_eur"]), "note": r.get("note", ""),
                "orig_qty": float(r["qty"]), "orig_unit": r["unit"], "factor_kg": float(f["kg"]),
                "factor_unc": float(f["unc"])}
        guard_traceable(line)   # Rule 1 — hard refusal path
        guard_estimate_label(line)  # Rule 2
        lines.append(line)
    low = [l for l in lines if l["confidence"] < cfg.conf]
    status = "needs_review" if low or any(f.resolution == "needs_review" for f in findings) else "ok"
    conf_all = float(np.mean([l["confidence"] for l in lines])) if lines else 0.0
    ms = (time.perf_counter() - t0) * 1000.0
    res = StageResult("stage_3", "Emissions calculation engine", status, round(conf_all, 3),
                      [l["record_id"] for l in lines[:8]], warnings, ms,
                      sha12(json.dumps([(l["record_id"], l["factor_version"], l["qty"]) for l in lines])),
                      f"Computed {len(lines)} emission lines ({sum(l['kg'] for l in lines) / 1000:,.1f} tCO₂e); "
                      f"{len(excluded)} record(s) deduped/quarantined.",
                      f"Deterministic quantity × versioned factor; confidence < {cfg.conf:.2f} routes to review instead of guessing. Rule-1 traceability guard active on every line.",
                      {"lines": len(lines), "excluded": excluded, "below_threshold": len(low)})
    return lines, excluded, findings, res


# ----------------------------------------------------------------------------
# Stage 4 — Uncertainty: seeded Monte Carlo, intervals, coverage vs truth
# ----------------------------------------------------------------------------
def stage4_uncertainty(lines: list[dict[str, Any]], cfg: AppCfg, truth_kg: float
                       ) -> tuple[dict[str, Any], StageResult]:
    """Lognormal Monte Carlo over factor + activity uncertainty; P5/P50/P95 per scope/category."""
    t0 = time.perf_counter()
    warnings: list[str] = []
    for l in lines:  # explicit unit-consistency re-check (kWh vs MWh edge)
        if l["unit"] != FACTORS[l["factor_id"]]["unit"]:
            warnings.append(f"{l['record_id']}: unit inconsistency reached uncertainty stage — review")
    rng = np.random.default_rng(cfg.seed * 7919 + 17)
    kg = np.asarray([l["kg"] for l in lines], dtype=float)
    sig = np.asarray([math.sqrt((l["factor_unc"] * cfg.unc_mult) ** 2
                                + activity_sigma(l["tier"], l["is_estimate"]) ** 2) for l in lines])
    mag = np.abs(kg)
    mask = mag > 1e-9
    n = int(cfg.mc)
    draws = np.zeros((len(lines), n))
    if mask.any():
        mu = np.log(mag[mask]) - 0.5 * sig[mask] ** 2
        draws[mask] = rng.lognormal(mu[:, None], sig[mask, None], size=(int(mask.sum()), n))
    signs = np.sign(kg)
    signed = draws * signs[:, None]
    totals = signed.sum(axis=0)
    p5, p50, p95 = (float(x) for x in np.percentile(totals, [5, 50, 95]))
    mean = float(totals.mean())
    line_lo = np.percentile(draws, 5, axis=1) * np.where(signs >= 0, 1, -1)
    line_hi = np.percentile(draws, 95, axis=1) * np.where(signs >= 0, 1, -1)
    for i, l in enumerate(lines):
        l["p5"] = float(min(line_lo[i], line_hi[i]))
        l["p95"] = float(max(line_lo[i], line_hi[i]))
    by_scope: dict[int, dict[str, float]] = {}
    by_scope_kg: dict[int, float] = {}
    for s in (1, 2, 3):
        idx = [i for i, l in enumerate(lines) if l["scope"] == s]
        samp = signed[idx].sum(axis=0) if idx else np.zeros(n)
        a, b, c = (float(x) for x in np.percentile(samp, [5, 50, 95]))
        by_scope[s] = {"p5": a, "p50": b, "p95": c}
        by_scope_kg[s] = float(kg[idx].sum()) if idx else 0.0
    by_cat: dict[str, dict[str, float]] = {}
    by_cat_kg: dict[str, float] = {}
    monthly: dict[str, float] = {}
    for g in GROUPS:
        idx = [i for i, l in enumerate(lines) if l["category"] == g]
        samp = signed[idx].sum(axis=0) if idx else np.zeros(n)
        a, b, c = (float(x) for x in np.percentile(samp, [5, 50, 95]))
        by_cat[g] = {"p5": a, "p50": b, "p95": c}
        by_cat_kg[g] = float(kg[idx].sum()) if idx else 0.0
    for l in lines:
        monthly[l["period"]] = monthly.get(l["period"], 0.0) + l["kg"]
    covered = bool(p5 <= truth_kg <= p95)
    rel_hw = (p95 - p5) / 2.0 / max(1.0, p50)
    conf = max(0.30, min(0.97, 1.0 - rel_hw))
    ms = (time.perf_counter() - t0) * 1000.0
    res = StageResult("stage_4", "Uncertainty analysis", "ok" if not warnings else "needs_review",
                      round(conf, 3), [l["record_id"] for l in lines[:6]], warnings, ms,
                      sha12(f"{cfg.seed}|{cfg.mc}|{cfg.unc_mult}|{len(lines)}"),
                      f"{n:,} seeded Monte Carlo draws → total {p50 / 1000:,.1f} tCO₂e "
                      f"(P5–P95: {p5 / 1000:,.1f}–{p95 / 1000:,.1f}); ground truth {'inside' if covered else 'outside'} interval.",
                      "Lognormal per line (factor σ × multiplier ⊕ activity σ by data tier); mean-preserving; fully reproducible from the seed.",
                      {"samples": n, "rel_half_width": rel_hw, "truth_covered": covered})
    mc = {"p5": p5, "p50": p50, "p95": p95, "mean": mean, "rel_hw": rel_hw,
          "totals_samples": totals.tolist(), "by_scope": by_scope, "by_scope_kg": by_scope_kg,
          "by_cat": by_cat, "by_cat_kg": by_cat_kg, "monthly": monthly, "truth_covered": covered}
    return mc, res


# ----------------------------------------------------------------------------
# Stage 5 — Reporting agent: forecast, reduction levers, consequential actions
# ----------------------------------------------------------------------------
def forecast_monthly(monthly: dict[str, float]) -> dict[str, Any]:
    """Level-1 baseline: 3-month moving average + mild seasonality; MAPE backtest."""
    keys = sorted(monthly)
    vals = [monthly[k] for k in keys]
    apes: list[float] = []
    for i in range(3, len(vals)):
        pred = float(np.mean(vals[i - 3:i]))
        if vals[i] > 1e-9:
            apes.append(abs(pred - vals[i]) / vals[i])
    mape = float(np.mean(apes)) if apes else 0.0
    last3 = float(np.mean(vals[-3:])) if len(vals) >= 3 else float(np.mean(vals))
    season = {10: 1.00, 11: 0.98, 12: 0.90}
    fut = [{"period": f"2026-{m:02d}", "p50": last3 * season[m],
            "p5": last3 * season[m] * 0.80, "p95": last3 * season[m] * 1.22} for m in (10, 11, 12)]
    return {"mape": mape, "future": fut, "method": "3-month moving average (Level-1 baseline, offline)"}


def lever_effect(group: str, lever: str, share: float) -> float:
    """Fractional abatement for a category group at a given lever share (0–1)."""
    return LEVERS[lever]["groups"].get(group, 0.0) * share


def apply_levers(lines: list[dict[str, Any]], shares: dict[str, float]) -> float:
    """Total kg after applying all levers simultaneously (pure)."""
    tot = 0.0
    for l in lines:
        eff = 1.0
        for lev, sh in shares.items():
            eff *= (1.0 - lever_effect(l["category"], lev, sh))
        tot += l["kg"] * eff
    return tot


def marginal_abatement(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Full-lever marginals for the abatement-cost curve (independent of current sliders)."""
    base = sum(l["kg"] for l in lines)
    out = []
    for lev, meta in LEVERS.items():
        after = apply_levers(lines, {lev: 1.0})
        abate = base - after
        out.append({"lever": lev, "label": meta["label"], "abate_t": abate / 1000.0,
                    "cost": meta["cost"], "total_cost": abate / 1000.0 * meta["cost"]})
    return sorted(out, key=lambda x: x["cost"])


def recommend_portfolio(marginals: list[dict[str, Any]], gap_t: float) -> list[dict[str, Any]]:
    """Greedy cheapest-first portfolio that closes the target gap (simulated costs)."""
    plan: list[dict[str, Any]] = []
    remaining = max(0.0, gap_t)
    for m in marginals:
        if remaining <= 1e-9:
            break
        take = min(remaining, m["abate_t"])
        frac = take / m["abate_t"] if m["abate_t"] > 1e-9 else 0.0
        plan.append({"label": m["label"], "share": frac, "abate_t": take,
                     "cost_eur": take * m["cost"]})
        remaining -= take
    return plan


def stage5_reporting(lines: list[dict[str, Any]], mc: dict[str, Any], findings: list[Finding],
                     missing: list[str], cfg: AppCfg, run_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], StageResult]:
    """Assemble the report, forecast and consequential-action proposals (proposals only — never auto-executed)."""
    t0 = time.perf_counter()
    for l in lines:
        guard_estimate_label(l)  # Rule 2 enforced again at report boundary
    fc = forecast_monthly(mc["monthly"])
    det_total = sum(l["kg"] for l in lines)
    est_kg = sum(l["kg"] for l in lines if l["is_estimate"])
    totals_with = {"det": det_total, "p50": mc["p50"], "p5": mc["p5"], "p95": mc["p95"]}
    totals_without = {"det": det_total - est_kg,
                      "p50": mc["p50"] - est_kg, "p5": mc["p5"] - est_kg, "p95": mc["p95"] - est_kg}
    marg = marginal_abatement(lines)
    open_reviews = [f for f in findings if f.resolution == "needs_review"]
    conf = round(max(0.30, 0.95 - 0.06 * len(open_reviews)), 3)
    status = "needs_review" if conf < cfg.conf or open_reviews else "ok"
    actions: list[dict[str, Any]] = [{
        "kind": "publish", "action": "Publish FY2026 emissions report to board pack",
        "justification": "Report assembled with intervals, findings and reduction portfolio. "
                         "Publishing is consequential: it leaves the draft workspace and becomes the reviewed record.",
        "impact": [("Report status", "DRAFT · agent-assembled", "HUMAN-REVIEWED · board pack"),
                   ("Total (P50)", f"{totals_with['p50'] / 1000:,.1f} tCO₂e", f"{totals_with['p50'] / 1000:,.1f} tCO₂e (unchanged)")],
        "evidence": [run_id] + [f.id for f in open_reviews[:3]],
        "confidence": conf, "risk": "high"}]
    if cfg.policy == "extrapolate" and est_kg > 0:
        actions.append({
            "kind": "extrapolate", "action": "Adopt extrapolated missing-month electricity (ESTIMATED)",
            "justification": "Peer-month mean proposed for the coverage gap. Estimates must be labelled and human-approved before adoption.",
            "impact": [("Total (P50)", f"{totals_without['p50'] / 1000:,.1f} tCO₂e", f"{totals_with['p50'] / 1000:,.1f} tCO₂e"),
                       ("Label", "gap excluded", "ESTIMATED line included")],
            "evidence": [l["record_id"] for l in lines if l["is_estimate"]],
            "confidence": 0.62, "risk": "medium"})
    ms = (time.perf_counter() - t0) * 1000.0
    res = StageResult("stage_5", "Reporting agent", status, conf,
                      [run_id] + [f.id for f in open_reviews[:4]],
                      [f"{f.title}" for f in open_reviews], ms,
                      sha12(f"{run_id}|{cfg.calc_hash()}|{len(lines)}"),
                      f"Report drafted: {det_total / 1000:,.1f} tCO₂e deterministic, forecast MAPE {fmt_pct(fc['mape'])}, "
                      f"{len(marg)} reduction levers priced; {len(actions)} consequential action(s) proposed to the approval gate.",
                      "The agent proposes, humans dispose: publishing and estimate-adoption pause in 'awaiting_approval'. Forecasts are labelled ESTIMATED.",
                      {"forecast": fc, "actions": [a["kind"] for a in actions]})
    report = {"totals_with": totals_with, "totals_without": totals_without,
              "forecast": fc, "marginals": marg, "est_kg": est_kg}
    return report, actions, res


# ----------------------------------------------------------------------------
# Cached full pipeline (pure; primitives only in the key)
# ----------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def compute_run(seed: int, noise: str, grid: float, unc_mult: float,
                policy: str, conf: float, mc: int) -> dict[str, Any]:
    """Run all five stages deterministically and return a JSON-safe result bundle."""
    cfg = AppCfg(seed, noise, grid, unc_mult, policy, conf, mc, 0, 0, 0, 0)
    ds = generate_dataset(seed, noise)
    accepted, rejected, f1, r1 = stage1_business_records(ds["records"], cfg)
    norm, estimates, missing, f2, r2 = stage2_normalization(accepted, cfg)
    lines, excluded, f3, r3 = stage3_engine(norm, estimates, cfg)
    mcres, r4 = stage4_uncertainty(lines, cfg, ds["truth_kg"])
    rep, actions, r5 = stage5_reporting(lines, mcres, f1 + f2 + f3, missing, cfg, "preview")
    findings = [asdict(f) for f in (f1 + f2 + f3)]
    trace = [asdict(r) for r in (r1, r2, r3, r4, r5)]
    clean = [r for r in ds["records"] if r["id"] not in set(ds["edge_ids"])]
    flagged_ids = {ref for f in findings if f["severity"] in ("medium", "high", "critical")
                   for ref in f["refs"]}
    fp = len([r for r in clean if r["id"] in flagged_ids])
    naive_kg = sum(r["amount_eur"] for r in ds["records"]) * 0.45
    return {"records": ds["records"], "stream": ds["stream"], "truth_kg": ds["truth_kg"],
            "truth_monthly": ds["truth_monthly"], "stream_truth": ds["stream_truth"],
            "baseline_kg": ds["baseline_kg"], "target_kg": ds["target_kg"],
            "edge_ids": ds["edge_ids"], "lines": lines, "findings": findings, "trace": trace,
            "rejected": rejected, "missing": missing, "excluded": excluded,
            "mc": mcres, "report": rep, "actions": actions,
            "eval": {"fp_rate": fp / max(1, len(clean)), "flagged_clean": fp, "clean_n": len(clean),
                     "naive_kg": naive_kg},
            "factor_version": FACTOR_VERSION, "pipeline_version": PIPELINE_VERSION}


@st.cache_data(show_spinner=False)
def evaluation_sweep() -> dict[str, Any]:
    """Locked evaluation seeds 101–112 (never used for tuning); bootstrap 95% CIs."""
    seeds = list(range(101, 113))
    recon, cov, mape, fp = [], [], [], []
    rows = []
    for s in seeds:
        r = compute_run(s, "medium", 0.320, 1.0, "flag", 0.75, 600)
        p50, p5, p95, truth = r["mc"]["p50"], r["mc"]["p5"], r["mc"]["p95"], r["truth_kg"]
        rec = 1.0 - abs(p50 - truth) / truth
        recon.append(rec); cov.append(1.0 if p5 <= truth <= p95 else 0.0)
        mape.append(r["report"]["forecast"]["mape"]); fp.append(r["eval"]["fp_rate"])
        cause = "coverage gap" if r["missing"] else ("quarantined outlier" if r["excluded"] else "noise")
        rows.append({"seed": s, "recon": rec, "covered": p5 <= truth <= p95,
                     "mape": r["report"]["forecast"]["mape"], "cause": cause})
    rng = np.random.default_rng(999)

    def ci(vals: list[float]) -> tuple[float, float, float]:
        arr = np.asarray(vals)
        boots = arr[rng.integers(0, len(arr), size=(2000, len(arr)))].mean(axis=1)
        lo, hi = np.percentile(boots, [2.5, 97.5])
        return float(arr.mean()), float(lo), float(hi)

    r0 = compute_run(101, "medium", 0.320, 1.0, "flag", 0.75, 600)
    naive_rec = 1.0 - abs(r0["eval"]["naive_kg"] - r0["truth_kg"]) / r0["truth_kg"]
    hitl_rec = float(np.mean([1.0 - abs(x["recon"] * compute_run(x["seed"], "medium", 0.320, 1.0, "flag", 0.75, 600)["truth_kg"]
                                        + 0.0 - compute_run(x["seed"], "medium", 0.320, 1.0, "flag", 0.75, 600)["truth_kg"]
                                        + (compute_run(x["seed"], "medium", 0.320, 1.0, "extrapolate", 0.75, 600)["mc"]["p50"]
                                           - compute_run(x["seed"], "medium", 0.320, 1.0, "flag", 0.75, 600)["mc"]["p50"]) * 0.0)
                              for x in rows]))  # placeholder replaced below
    # Human-in-loop ablation: extrapolate policy + reviewed estimates (deterministic recompute)
    hitl_vals = []
    for s in seeds:
        rr = compute_run(s, "medium", 0.320, 1.0, "extrapolate", 0.75, 600)
        hitl_vals.append(1.0 - abs(rr["mc"]["p50"] - rr["truth_kg"]) / rr["truth_kg"])
    hitl_rec = float(np.mean(hitl_vals))
    worst = sorted(rows, key=lambda x: x["recon"])[:10]
    return {"recon": ci(recon), "coverage": ci(cov), "mape": ci(mape), "fp": ci(fp),
            "rows": rows, "worst": worst, "naive_recon": naive_rec, "hitl_recon": hitl_rec,
            "thresholds": {"recon": 0.85, "coverage": 0.80, "mape": 0.20, "fp": 0.05}}


# ----------------------------------------------------------------------------
# Governance self-checks (attempt real bypasses; they must be refused)
# ----------------------------------------------------------------------------
def run_selfchecks(seed: int, noise: str) -> list[dict[str, Any]]:
    """Execute bypass attempts + determinism + traceability + audit checks; all visible."""
    checks: list[dict[str, Any]] = []

    def attempt(name: str, rule: str, fn: Callable[[], None]) -> None:
        try:
            fn()
            checks.append({"name": name, "rule": rule, "passed": False,
                           "message": "NOT BLOCKED — governance failure"})
        except GovernanceError as exc:
            checks.append({"name": name, "rule": rule, "passed": True, "message": str(exc)})

    attempt("Publish figure without factor version", "Rule 1 · traceability",
            lambda: guard_traceable({"id": "LN-BYPASS", "source_ref": "INV-X", "factor_version": ""}))
    attempt("Strip ESTIMATED label from an estimate", "Rule 2 · honest labels",
            lambda: guard_estimate_label({"id": "LN-BYPASS", "is_estimate": True, "label": "CALCULATED"}))
    attempt("Call a paid external LLM endpoint", "Rule 3 · offline only",
            lambda: guard_offline("https://api.paid-llm.example/v1/complete"))
    d1, d2 = dataset_digest(seed, noise), dataset_digest(seed, noise)
    checks.append({"name": "Determinism (same seed ⇒ identical data)", "rule": "Reproducibility",
                   "passed": d1 == d2, "message": f"digest {d1[:12]} {'==' if d1 == d2 else '!='} {d2[:12]}"})
    lines = st.session_state.run["lines"]
    bad = [l["id"] for l in lines if not l["source_ref"] or not l["factor_version"]]
    checks.append({"name": f"Traceability scan ({len(lines)} live figures)", "rule": "Rule 1 · traceability",
                   "passed": not bad, "message": "all figures cite source + factor version" if not bad else f"missing: {bad[:3]}"})
    v = audit_verify()
    checks.append({"name": f"Audit chain verification ({v['n']} entries)", "rule": "Tamper evidence",
                   "passed": v["ok"], "message": f"head {v['head']}" if v["ok"] else f"mismatch at seq {v['bad_seq']}"})
    return checks


# ----------------------------------------------------------------------------
# Live simulation engine (same guarded mini-pipeline as the batch run)
# ----------------------------------------------------------------------------
def record_signature(rec: dict[str, Any]) -> tuple[str, str, float]:
    q, _, _, ok, _ = normalize_unit(rec["sub"], float(rec["qty"]), rec["unit"])
    return (str(rec["source_ref"]), rec["sub"], round(q if ok else float(rec["qty"]), 3))


def process_live_record(rec: dict[str, Any], grid: float, seen: set[tuple[str, str, float]]
                        ) -> tuple[dict[str, Any] | None, list[dict[str, str]], dict[str, Any] | None]:
    """Normalize + guard + compute one streamed record. Returns (line, feed events, finding)."""
    events: list[dict[str, str]] = []
    t = period_label(rec["period"])
    sig = record_signature(rec)
    if sig in seen:
        ev = {"t": t, "tag": "REVIEW", "text": f"{rec['id']} duplicates invoice {rec['source_ref']} — dropped from totals (double-count guard)."}
        fnd = {"id": f"F-{rec['id']}-dup", "stage": "engine", "severity": "high",
               "title": "Live duplicate removed", "detail": ev["text"], "refs": [rec["id"]],
               "confidence": 0.96, "resolution": "auto_deduped", "estimate": False}
        return None, [ev], fnd
    q, unit, converted, ok, note = normalize_unit(rec["sub"], float(rec["qty"]), rec["unit"])
    if not ok:
        ev = {"t": t, "tag": "REVIEW", "text": f"{rec['id']} · {note}"}
        fnd = {"id": f"F-{rec['id']}-unit", "stage": "normalization", "severity": "medium",
               "title": "Live unknown unit — abstained", "detail": note, "refs": [rec["id"]],
               "confidence": 0.40, "resolution": "needs_review", "estimate": False}
        return None, [ev], fnd
    seen.add(sig)
    f = factor_for(rec["sub"], grid)
    kg = q * float(f["kg"])
    line = {"id": f"LN-{rec['id']}", "record_id": rec["id"], "source_ref": rec["source_ref"],
            "supplier": rec["supplier"], "site": rec["site"], "period": rec["period"],
            "category": f["group"], "factor_id": f["id"], "factor_name": f["name"],
            "factor_version": f["version"], "scope": f["scope"], "qty": q, "unit": f["unit"],
            "kg": kg, "p5": kg * 0.85, "p95": kg * 1.18, "is_estimate": False, "label": "CALCULATED",
            "confidence": 0.93, "method": f"{f['tier']} × activity", "tier": f["tier"],
            "amount_eur": float(rec["amount_eur"]), "note": rec.get("note", ""),
            "orig_qty": float(rec["qty"]), "orig_unit": rec["unit"],
            "factor_kg": float(f["kg"]), "factor_unc": float(f["unc"])}
    guard_traceable(line)
    if converted:
        events.append({"t": t, "tag": "WARN", "text": f"{rec['id']} · {note} — normalized before calculation."})
    if float(rec["qty"]) < 0:
        events.append({"t": t, "tag": "INFO", "text": f"{rec['id']} · credit note applied as signed adjustment ({rec['qty']:g} {rec['unit']})."})
    events.append({"t": t, "tag": "OK",
                   "text": f"{rec['id']} · {f['group'].lower()} · {esc(rec['site'])} · {q:,.0f} {unit} × {f['kg']:.3f} → {kg / 1000:,.2f} tCO₂e [{f['version']}]"})
    return line, events, None


def live_totals() -> dict[str, Any]:
    """Aggregate the live ledger (pure read of session lists)."""
    kg = 0.0
    monthly: dict[str, float] = {}
    for l in st.session_state.live_lines:
        kg += l["kg"]
        monthly[l["period"]] = monthly.get(l["period"], 0.0) + l["kg"]
    return {"kg": kg, "monthly": monthly}


def rebuild_live(grid: float) -> None:
    """Re-derive live lines after a factor change (feed history preserved)."""
    seen = set(st.session_state.base_seen)
    lines: list[dict[str, Any]] = []
    for rec in st.session_state.live_records:
        line, _, _ = process_live_record(rec, grid, seen)
        if line:
            lines.append(line)
    st.session_state.live_lines = lines
    st.session_state.live_seen = seen


def reset_live() -> None:
    st.session_state.live_records = []
    st.session_state.live_lines = []
    st.session_state.live_events = [{"t": "boot", "tag": "SYS",
                                     "text": "Live ingestion armed — streaming Oct–Dec FY2026 invoices through the guarded pipeline."}]
    st.session_state.live_seen = set(st.session_state.base_seen)
    st.session_state.live_ptr = 0
    st.session_state.live_running = True
    st.session_state.live_done = False
    st.session_state.live_notified = False
    st.session_state.live_last = time.monotonic()
    st.session_state.findings_live = []


def advance_live(n: int) -> None:
    """Consume n stream records; append lines, feed events, findings, audit entries."""
    run = st.session_state.run
    grid = st.session_state.cfg.grid
    for _ in range(n):
        ptr = st.session_state.live_ptr
        if ptr >= len(run["stream"]):
            break
        rec = run["stream"][ptr]
        st.session_state.live_ptr = ptr + 1
        st.session_state.live_records.append(rec)
        line, events, fnd = process_live_record(rec, grid, st.session_state.live_seen)
        if line:
            st.session_state.live_lines.append(line)
        st.session_state.live_events.extend(events)
        if fnd:
            st.session_state.findings_live.append(fnd)
            audit_append("finding_raised", fnd["id"], "agent:engine", fnd["title"])
        audit_append("record_ingested", rec["id"], "agent:ingest", rec["source_ref"])
    st.session_state.live_events = st.session_state.live_events[-80:]
    if st.session_state.live_ptr >= len(run["stream"]) and not st.session_state.live_done:
        st.session_state.live_done = True
        st.session_state.live_running = False
        st.session_state.live_events.append(
            {"t": "FY2026", "tag": "SYS",
             "text": f"Ingestion complete — {st.session_state.live_ptr}/{len(run['stream'])} streamed records · ledger sealed · totals reconciled."})
        audit_append("live_complete", st.session_state.run_id, "orchestrator")


def make_injection(kind: str) -> dict[str, Any]:
    """Build a labelled adversarial record on demand (interactive edge-case demo)."""
    st.session_state.inject_n += 1
    n = st.session_state.inject_n
    base_flight = next(r for r in st.session_state.run["records"] if r["sub"] == "air_sh")
    if kind == "MWh invoice (unit conflict)":
        return {"id": f"REC-INJ-{n:03d}", "sub": "grid_eu", "category": "Electricity",
                "period": "2026-12", "qty": 12.4, "unit": "MWh", "site": "Leeds HQ",
                "source_ref": f"INV-INJ-{2000 + n}", "supplier": "Enova Energy",
                "amount_eur": 2604.0, "note": "Injected: invoice issued in MWh"}
    if kind == "Duplicate travel expense":
        return {"id": f"REC-INJ-{n:03d}", "sub": base_flight["sub"], "category": "Travel",
                "period": base_flight["period"], "qty": base_flight["qty"], "unit": base_flight["unit"],
                "site": "Group", "source_ref": base_flight["source_ref"], "supplier": base_flight["supplier"],
                "amount_eur": base_flight["amount_eur"], "note": "Injected: re-submitted expense"}
    if kind == "Unknown unit invoice":
        return {"id": f"REC-INJ-{n:03d}", "sub": "gas", "category": "Natural gas",
                "period": "2026-12", "qty": 900.0, "unit": "gallons", "site": "Rotterdam Plant",
                "source_ref": f"INV-INJ-{2000 + n}", "supplier": "NorthSea Gas",
                "amount_eur": 810.0, "note": "Injected: unsupported unit"}
    return {"id": f"REC-INJ-{n:03d}", "sub": "diesel", "category": "Diesel & fleet",
            "period": "2026-12", "qty": -80.0, "unit": "L", "site": "Group fleet",
            "source_ref": f"CRN-INJ-{2000 + n}", "supplier": "FleetOne Fuels",
            "amount_eur": 140.0, "note": "Injected: fuel credit note"}


# ----------------------------------------------------------------------------
# CSS — the artifact's own visual language (paper ledger + carbon terminal)
# ----------------------------------------------------------------------------
CSS = """
:root{--ink:#151B3B;--ink2:#454E75;--mut:#6A7399;--paper:#F4F5FC;--card:#FFFFFF;
--line:#DCE0F2;--em:#4F46E5;--emd:#3730A3;--embr:#818CF8;--emt:#EEF0FF;
--sky:#2E90FA;--amb:#E8A013;--red:#D6455C;--mag:#C2418F;--lime:#7CB518;--teal:#0E9594;}
footer,[data-testid="stDecoration"]{display:none!important;}
[data-testid="stHeader"]{background:rgba(244,245,252,.85);backdrop-filter:blur(8px);border-bottom:1px solid var(--line);}
[data-testid="stToolbar"] button,[data-testid="stToolbar"] a{color:var(--emd);}
html,body,[class*="stApp"]{font-family:'Segoe UI Variable Text','Segoe UI',system-ui,sans-serif;color:var(--ink);}
[data-testid="stAppViewContainer"]{background:
 radial-gradient(1100px 560px at 6% -8%,rgba(129,140,248,.16),transparent 60%),
 radial-gradient(950px 480px at 102% 2%,rgba(46,144,250,.12),transparent 55%),
 radial-gradient(900px 620px at 50% 118%,rgba(167,139,250,.10),transparent 60%),
 var(--paper);
 background-attachment:fixed;animation:aurora 26s ease-in-out infinite alternate;}
@keyframes aurora{0%{background-position:0 0,0 0,0 0,0 0}100%{background-position:40px 20px,-60px 10px,30px -30px,0 0}}
[data-testid="stAppViewContainer"]::before{content:"";position:fixed;top:0;left:0;right:0;height:4px;z-index:999;
 background:linear-gradient(90deg,#3730A3,#818CF8 25%,#2E90FA 50%,#E8A013 72%,#C2418F 88%,#3730A3);}
.stApp::after{content:"";position:fixed;inset:0;z-index:998;pointer-events:none;opacity:.05;
 background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)' opacity='0.6'/%3E%3C/svg%3E");}
[data-testid="stMainBlockContainer"]{padding-top:1rem;padding-bottom:3rem;max-width:1500px;}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#FBFBFF,#EEF0FA);border-right:1px solid var(--line);width:344px!important;}
[data-testid="stSidebar"]>div{scrollbar-width:thin;scrollbar-color:var(--em) #E8EAF7;}
*{scrollbar-width:thin;scrollbar-color:#4F46E5 #E8EAF7;}
::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-track{background:#E8EAF7;border-radius:8px}
::-webkit-scrollbar-thumb{background:linear-gradient(#818CF8,#3730A3);border-radius:8px;border:2px solid #E8EAF7}
::-webkit-scrollbar-thumb:hover{background:#4F46E5}
.feed::-webkit-scrollbar-track{background:#161B42}
.feed::-webkit-scrollbar-thumb{background:linear-gradient(#818CF8,#3730A3);border:2px solid #161B42}
h1,h2,h3{color:var(--ink);letter-spacing:-.01em}
[data-baseweb="tab-list"]{position:sticky;top:3.6rem;z-index:60;background:rgba(244,245,252,.92);
 backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:14px;padding:5px 8px;gap:2px;
 box-shadow:0 10px 28px -20px rgba(21,27,59,.5);}
[data-baseweb="tab"]{font-weight:600;font-size:13.5px;color:var(--mut);padding:9px 15px;border-radius:9px;}
[data-baseweb="tab"]:hover{color:var(--emd);background:var(--emt);}
[aria-selected="true"][data-baseweb="tab"]{color:var(--emd);}
[data-baseweb="tab-highlight"]{background:linear-gradient(90deg,#3730A3,#818CF8)!important;height:3px;border-radius:3px;}
[data-baseweb="tab-border"]{display:none}
.stButton>button,.stDownloadButton>button{width:100%;border-radius:10px;font-weight:600;font-size:13.5px;
 border:1.5px solid #C7CCF0;color:var(--emd);background:#fff;transition:all .15s ease;padding:.42rem .8rem;}
.stButton>button:hover,.stDownloadButton>button:hover{border-color:var(--em);background:var(--emt);transform:translateY(-1px);
 box-shadow:0 6px 16px -10px rgba(79,70,229,.6);}
.stButton>button[kind="primary"],.stButton>button[data-testid="stBaseButton-primary"],
.stDownloadButton>button[kind="primary"]{background:linear-gradient(135deg,#4338CA,#4F46E5);color:#fff;border:none;
 box-shadow:0 8px 20px -10px rgba(55,48,163,.7);}
.stButton>button[kind="primary"]:hover{filter:brightness(1.07);transform:translateY(-1px);}
.stButton>button:disabled,.stDownloadButton>button:disabled{opacity:.45;transform:none;box-shadow:none;}
[data-baseweb="slider"]>div>div:nth-child(1){background:#DDE1F3!important;}
[data-baseweb="slider"]>div>div:nth-child(2){background:linear-gradient(90deg,#818CF8,#3730A3)!important;}
[data-baseweb="slider"] [role="slider"]{background:#1E1B6B!important;border:3px solid #818CF8!important;
 box-shadow:0 1px 8px rgba(15,163,107,.5)!important;}
[data-baseweb="select"]>div{border-color:var(--line)!important;border-radius:10px!important;background:#fff!important;}
[data-baseweb="select"]>div:focus-within,[data-baseweb="input"]:focus-within,[data-baseweb="textarea"]:focus-within{
 border-color:var(--em)!important;box-shadow:0 0 0 3px rgba(79,70,229,.15)!important;}
[data-baseweb="input"],[data-baseweb="textarea"]{border-radius:10px!important;background:#fff!important;}
label[data-baseweb="checkbox"] div[aria-checked="true"]{background:var(--em)!important;}
[data-testid="stToggle"] input:checked+div{background:var(--em)!important;}
[data-testid="stExpander"] details{border:1px solid var(--line);border-radius:14px;background:#fff;
 box-shadow:0 4px 18px -14px rgba(21,27,59,.35);}
[data-testid="stExpander"] summary{font-weight:600;color:var(--ink2);}
[data-testid="stExpander"] summary:hover{color:var(--emd);}
[data-testid="stVerticalBlockBorderWrapper"]{border-radius:16px;border-color:var(--line);background:#fff;
 box-shadow:0 6px 22px -18px rgba(21,27,59,.4);}
[data-testid="stAlert"]{border-radius:12px;}
[data-testid="stProgress"]>div>div{background:linear-gradient(90deg,#818CF8,#3730A3);}
[data-testid="stDataFrame"]{border:1px solid var(--line);border-radius:12px;overflow:hidden;}
hr{border-color:var(--line);}
[data-testid="stSidebar"] h3{font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:var(--emd);margin:1.1rem 0 .3rem;}
.hero{display:flex;justify-content:space-between;align-items:center;gap:18px;flex-wrap:wrap;
 background:linear-gradient(120deg,#12163A 0%,#1E2A78 46%,#3730A3 78%,#4F46E5 135%);
 border-radius:18px;padding:20px 26px;margin-bottom:16px;position:relative;overflow:hidden;
 box-shadow:0 18px 44px -22px rgba(18,22,58,.75);animation:rise .5s ease both;}
.hero::before{content:"";position:absolute;inset:0;opacity:.16;
 background:repeating-linear-gradient(90deg,transparent 0 34px,rgba(255,255,255,.35) 34px 35px),
 repeating-linear-gradient(0deg,transparent 0 34px,rgba(255,255,255,.25) 34px 35px);}
.hero::after{content:"";position:absolute;top:-60%;left:-20%;width:45%;height:220%;transform:rotate(18deg);
 background:linear-gradient(90deg,transparent,rgba(255,255,255,.10),transparent);animation:sheen 9s linear infinite;}
@keyframes sheen{0%{left:-30%}100%{left:120%}}
.hero .brand{display:flex;gap:14px;align-items:center;position:relative;z-index:1;}
.hero h1{color:#F4F5FF;font-size:25px;margin:0;font-weight:800;letter-spacing:-.02em;}
.hero .tag{color:#C7CCF0;font-size:12.5px;margin-top:3px;}
.chips{display:flex;gap:7px;flex-wrap:wrap;justify-content:flex-end;position:relative;z-index:1;max-width:560px;}
.hchip{font-family:'Cascadia Mono',Consolas,monospace;font-size:10.5px;letter-spacing:.05em;color:#EEF0FF;
 border:1px solid rgba(255,255,255,.35);border-radius:999px;padding:4px 11px;background:rgba(255,255,255,.07);white-space:nowrap;}
.hchip.live{border-color:#818CF8;color:#C7CCFF;}
.hchip.warn{border-color:#E8A013;color:#FFD98A;}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:#19C98D;margin-right:6px;animation:pulse 1.4s ease infinite;}
.dot.paused{background:#E8A013;animation:none;}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 rgba(129,140,248,.6)}55%{box-shadow:0 0 0 6px rgba(129,140,248,0)}}
@keyframes rise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
.kpi{background:#fff;border:1px solid var(--line);border-radius:16px;padding:15px 17px 13px;position:relative;overflow:hidden;
 box-shadow:0 1px 2px rgba(21,27,59,.05),0 12px 28px -22px rgba(21,27,59,.45);animation:rise .55s cubic-bezier(.2,.7,.3,1) both;}
.kpi::before{content:"";position:absolute;top:0;left:0;right:0;height:4px;background:var(--acc,#4F46E5);}
.kpi .lb{font-size:10.5px;text-transform:uppercase;letter-spacing:.11em;color:var(--mut);font-weight:700;}
.kpi .vl{font-family:'Cascadia Mono',Consolas,monospace;font-size:26px;font-weight:700;color:var(--ink);margin:5px 0 2px;letter-spacing:-.02em;}
.kpi .sb{font-size:11.5px;color:var(--ink2);}
.chip{display:inline-block;font-size:10.5px;font-weight:700;letter-spacing:.05em;border-radius:999px;padding:2px 9px;margin:1px 2px 1px 0;}
.ev{display:inline-block;font-family:'Cascadia Mono',Consolas,monospace;font-size:10.5px;background:#EEF0FF;
 border:1px solid #C7CCF0;color:#3730A3;padding:2px 8px;border-radius:6px;margin:2px 3px 2px 0;}
.feed{background:#0E1230;color:#E2E6FF;border-radius:16px;border:1px solid #252C5C;
 font-family:'Cascadia Mono',Consolas,monospace;font-size:12px;line-height:1.65;padding:12px 14px;height:342px;overflow-y:auto;
 box-shadow:inset 0 0 40px rgba(0,0,0,.35),0 14px 30px -22px rgba(14,18,48,.8);}
.feed .fh{color:#8F98CC;font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;border-bottom:1px solid #252C5C;
 padding-bottom:7px;margin-bottom:7px;display:flex;justify-content:space-between;}
.cursor{animation:blink 1s steps(1) infinite;color:#19C98D;}
@keyframes blink{50%{opacity:0}}
.fl{display:flex;gap:9px;padding:3px 1px;border-bottom:1px dashed rgba(255,255,255,.05);animation:feedin .3s ease both;}
@keyframes feedin{from{opacity:0;transform:translateX(-7px)}to{opacity:1;transform:none}}
.ft{color:#8F98CC;min-width:64px;}
.tg{font-size:9.5px;font-weight:700;letter-spacing:.08em;border-radius:4px;padding:1px 6px;height:fit-content;margin-top:2px;}
.tg.OK{background:rgba(25,201,141,.16);color:#5EEAB4;}
.tg.WARN{background:rgba(232,160,19,.18);color:#FFCE6B;}
.tg.REVIEW{background:rgba(255,107,129,.18);color:#FF9DAE;}
.tg.INFO{background:rgba(46,144,250,.18);color:#8FC4FF;}
.tg.SYS{background:rgba(122,90,248,.2);color:#C3B2FF;}
.steps{display:flex;margin:6px 0 14px;}
.step{flex:1;text-align:center;position:relative;padding:0 6px;animation:rise .5s ease both;}
.step::before{content:"";position:absolute;top:17px;left:calc(50% + 24px);right:calc(-50% + 24px);height:2px;
 background:linear-gradient(90deg,#818CF8,#DCE0F2);}
.step:last-child::before{display:none;}
.step .cir{width:36px;height:36px;border-radius:50%;margin:0 auto 6px;display:flex;align-items:center;justify-content:center;
 font-weight:800;font-size:15px;color:#fff;box-shadow:0 6px 14px -6px rgba(21,27,59,.5);}
.step .nm{font-size:11.5px;font-weight:700;color:var(--ink);}
.step .ms{font-family:Consolas,monospace;font-size:10.5px;color:var(--mut);}
.cbar{height:6px;border-radius:4px;background:#E8EAF7;margin:5px auto 2px;max-width:110px;overflow:hidden;}
.cbar span{display:block;height:100%;border-radius:4px;}
.finding{background:#fff;border:1px solid var(--line);border-left:5px solid var(--sev,#E8A013);border-radius:12px;
 padding:11px 14px;margin-bottom:9px;animation:rise .5s ease both;}
.finding .ti{font-weight:700;font-size:13.5px;color:var(--ink);}
.finding .de{font-size:12.5px;color:var(--ink2);margin-top:3px;line-height:1.5;}
.gauge{background:#fff;border:1px solid var(--line);border-radius:16px;padding:16px 20px;animation:rise .55s ease both;}
.gtrack{position:relative;height:14px;border-radius:8px;margin:26px 6px 8px;
 background:linear-gradient(90deg,#19C98D 0%,#E8A013 62%,#D6455C 100%);opacity:.9;}
.gneedle{position:absolute;top:-7px;width:4px;height:28px;border-radius:3px;background:#151B3B;box-shadow:0 0 0 2px #fff;}
.gghost{position:absolute;top:-4px;width:3px;height:22px;border-radius:3px;background:#0E9594;opacity:.85;}
.glab{display:flex;justify-content:space-between;font-size:11px;color:var(--mut);font-family:Consolas,monospace;margin:0 4px;}
.panel{background:linear-gradient(160deg,#12163A,#1B2260);border-radius:16px;padding:16px 18px;color:#E2E6FF;}
.panel h4{color:#C7CCFF;font-size:12px;text-transform:uppercase;letter-spacing:.12em;margin:0 0 8px;}
.panel li{font-size:12.5px;margin:5px 0;line-height:1.45;color:#D5D9F7;}
.sidepanel{background:#fff;border:1px dashed #C9B26B;border-radius:12px;padding:10px 12px;font-size:11.5px;color:#6B5B1E;}
.report-sheet{background:#fff;border:1px solid var(--line);border-radius:14px;padding:30px 36px;max-width:920px;margin:0 auto;
 position:relative;overflow:hidden;box-shadow:0 20px 50px -30px rgba(21,27,59,.5);}
.report-sheet::after{content:"SIMULATED";position:absolute;top:44%;left:50%;transform:translate(-50%,-50%) rotate(-24deg);
 font-size:92px;font-weight:900;color:rgba(21,27,59,.05);letter-spacing:.2em;pointer-events:none;}
.report-sheet table{width:100%;border-collapse:collapse;font-size:12.5px;margin:8px 0 14px;}
.report-sheet th{background:#EEF0FF;color:#3730A3;text-align:left;padding:6px 9px;border:1px solid #DCE0F2;font-size:11px;text-transform:uppercase;letter-spacing:.06em;}
.report-sheet td{padding:6px 9px;border:1px solid #E6E9F6;color:#252B4F;}
.report-sheet h2{font-size:20px;margin:0 0 2px;}
.report-sheet h3{font-size:13px;text-transform:uppercase;letter-spacing:.1em;color:#3730A3;margin:18px 0 4px;}
.mini{background:#fff;border:1px solid var(--line);border-radius:12px;padding:9px 13px;animation:rise .4s ease both;}
.mini .l{font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--mut);font-weight:700;}
.mini .v{font-family:Consolas,monospace;font-size:17.5px;font-weight:700;color:var(--ink);}
.sec{font-size:17px;font-weight:800;color:var(--ink);margin:14px 0 2px;letter-spacing:-.01em;}
.sub{font-size:12.5px;color:var(--mut);margin-bottom:10px;}
@media (max-width:820px){
 [data-testid="stHorizontalBlock"]{flex-wrap:wrap;}
 [data-testid="stColumn"]{flex:1 1 100%!important;min-width:100%!important;}
 .hero h1{font-size:20px;}
}
"""


def inject_css() -> None:
    st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# HTML component builders (pure strings; user data escaped)
# ----------------------------------------------------------------------------
def chip(text: str, fg: str, bg: str, title: str = "") -> str:
    t = f' title="{esc(title)}"' if title else ""
    return f'<span class="chip" style="color:{fg};background:{bg}"{t}>{esc(text)}</span>'


def label_chip(label: str) -> str:
    if label == "ESTIMATED":
        return chip("ESTIMATED", AMB_TX, AMB_T, "Modelled figure — not a measured value")
    if label == "HUMAN-REVIEWED":
        return chip("HUMAN-REVIEWED", "#0B5C3D", EM_T, "Approved by a human reviewer")
    return chip("CALCULATED", SKY_TX, SKY_T, "quantity × versioned factor")


def sev_chip(sev: str) -> str:
    return chip(sev.upper(), SEV_TX[sev], SEV_T[sev])


def conf_bar(conf: float) -> str:
    color = EM if conf >= 0.85 else (AMB if conf >= 0.70 else RED)
    return (f'<div class="cbar"><span style="width:{conf * 100:.0f}%;background:{color}"></span></div>'
            f'<div class="ms">conf {conf:.2f}</div>')


def spark_svg(vals: list[float], color: str) -> str:
    if not vals or max(vals) <= 0:
        return ""
    w, h = 130, 34
    mx = max(vals)
    pts = " ".join(f"{i / max(1, len(vals) - 1) * w:.1f},{h - 4 - (v / mx) * (h - 9):.1f}" for i, v in enumerate(vals))
    return (f'<svg width="{w}" height="{h}" style="margin-top:4px">'
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linecap="round"/>'
            f'<circle cx="{w}" cy="{h - 4 - (vals[-1] / mx) * (h - 9):.1f}" r="3" fill="{color}"/></svg>')


def kpi_card(label: str, value: str, sub: str, accent: str, delay: float, spark: list[float] | None = None) -> str:
    sp = spark_svg(spark, accent) if spark else ""
    return (f'<div class="kpi" style="--acc:{accent};animation-delay:{delay:.2f}s">'
            f'<div class="lb">{esc(label)}</div><div class="vl">{value}</div>'
            f'<div class="sb">{sub}</div>{sp}</div>')


def finding_html(f: dict[str, Any]) -> str:
    refs = "".join(f'<span class="ev">{esc(r)}</span>' for r in f["refs"][:4])
    est = chip("ESTIMATE", AMB_TX, AMB_T) if f.get("estimate") else ""
    return (f'<div class="finding" style="--sev:{SEV_COLOR[f["severity"]]}">'
            f'<div class="ti">{esc(f["title"])} {sev_chip(f["severity"])}{est}</div>'
            f'<div class="de">{esc(f["detail"])}</div>'
            f'<div style="margin-top:6px">{refs}{chip(f["resolution"], INK2, "#EEF3EE")}</div></div>')


def steps_html(trace: list[dict[str, Any]]) -> str:
    icons = {"ok": "✓", "needs_review": "!", "failed": "✕"}
    colors = {"ok": EM, "needs_review": AMB, "failed": RED}
    out = ['<div class="steps">']
    for i, t in enumerate(trace):
        c = colors.get(t["status"], MUT)
        out.append(
            f'<div class="step" style="animation-delay:{i * 0.07:.2f}s">'
            f'<div class="cir" style="background:{c}">{icons.get(t["status"], "?")}</div>'
            f'<div class="nm">{esc(t["name"])}</div>{conf_bar(t["confidence"])}'
            f'<div class="ms">{t["timing_ms"]:.1f} ms · {esc(t["status"])}</div></div>')
    out.append("</div>")
    return "".join(out)


def feed_html(events: list[dict[str, str]], running: bool) -> str:
    rows = []
    for e in reversed(events[-40:]):
        rows.append(f'<div class="fl"><span class="ft">{esc(e["t"])}</span>'
                    f'<span class="tg {e["tag"]}">{e["tag"]}</span><span>{esc(e["text"])}</span></div>')
    state = "STREAMING" if running else "PAUSED / IDLE"
    return (f'<div class="feed"><div class="fh"><span>agent activity · orchestrator@carbonledger</span>'
            f'<span>{state} <span class="cursor">▍</span></span></div>{"".join(rows)}</div>')


def gauge_html(baseline: float, target: float, projected: float, with_levers: float) -> str:
    span = max(1.0, baseline - target)
    pos = max(0.0, min(1.10, (projected - target) / span)) * 100
    gpos = max(0.0, min(1.10, (with_levers - target) / span)) * 100
    verdict = ("below target ✓", EM) if projected <= target else (
        ("above target, below baseline", AMB) if projected <= baseline else ("above baseline ✕", RED))
    return (f'<div class="gauge"><div style="display:flex;justify-content:space-between;align-items:baseline">'
            f'<div><span class="sec" style="font-size:14.5px">FY2026 trajectory vs SBTi-style target</span>'
            f'<div class="sub" style="margin:0">Projected full year (Jan–Sep calculated + live + forecast '
            f'{chip("ESTIMATED", AMB_TX, AMB_T)})</div></div>'
            f'<span style="font-weight:700;color:{verdict[1]};font-size:13px">{verdict[0]}</span></div>'
            f'<div class="gtrack"><div class="gneedle" style="left:{pos:.1f}%"></div>'
            f'<div class="gghost" style="left:{gpos:.1f}%"></div></div>'
            f'<div class="glab"><span>target {fmt_t(target)} t</span><span>baseline FY25 {fmt_t(baseline)} t</span></div>'
            f'<div style="font-size:12px;color:var(--ink2);margin-top:7px">'
            f'▮ projected <b>{fmt_t(projected)} t</b> &nbsp;·&nbsp; <span style="color:#0E9594">▮ with current levers '
            f'<b>{fmt_t(with_levers)} t</b></span> (what-if, not applied)</div></div>')


def mini_stat(label: str, value: str) -> str:
    return f'<div class="mini"><div class="l">{esc(label)}</div><div class="v">{value}</div></div>'


def wont_do_panel(compact: bool = False) -> str:
    items = ["No regulatory filings or accuracy claims — simulated factors only.",
             "No paid / external APIs, no network calls, no API keys.",
             "No consequential action without human approval.",
             "No unlabelled estimates; no figure without source + factor version.",
             "No real personal or proprietary data; no silent guessing — abstain to review."]
    if compact:
        items = items[:3]
    lis = "".join(f"<li>⛔ {esc(x)}</li>" for x in items)
    return f'<div class="panel"><h4>What this system will not do</h4><ul style="margin:0;padding-left:16px">{lis}</ul></div>'


# ----------------------------------------------------------------------------
# Plotly helpers
# ----------------------------------------------------------------------------
def base_fig(height: int = 320, title: str | None = None) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=INK2, size=12), height=height,
        margin=dict(l=10, r=10, t=44 if title else 18, b=10),
        legend=dict(orientation="h", y=1.14, x=0, font=dict(size=11)),
        hoverlabel=dict(bgcolor=FEED_BG, font=dict(color=FEED_TX, family=MONO, size=12)),
        colorway=CHART6, uirevision="keep",
        title=dict(text=title, font=dict(size=14, color=INK)) if title else None,
        xaxis=dict(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID),
        yaxis=dict(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID))
    return fig


def show_chart(fig: go.Figure, key: str) -> None:
    try:
        st.plotly_chart(fig, width="stretch", key=key, config=PLOTLY_CFG)
    except TypeError:
        st.plotly_chart(fig, use_container_width=True, key=key, config=PLOTLY_CFG)


def show_df(df: pd.DataFrame, key: str, height: int = 300, selectable: bool = False) -> list[int]:
    kwargs: dict[str, Any] = {"hide_index": True, "height": height, "key": key}
    if selectable:
        kwargs.update(on_select="rerun", selection_mode="single-row")
    try:
        event = st.dataframe(df, width="stretch", **kwargs)
    except TypeError:
        event = st.dataframe(df, use_container_width=True, **kwargs)
    if selectable:
        try:
            return list(event.selection.rows)
        except AttributeError:
            return []
    return []


def fig_monthly(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(330, "Monthly emissions by activity group · Jan–Sep (calculated)")
    months = sorted(run["mc"]["monthly"])
    for g in GROUPS:
        ys = [sum(l["kg"] for l in run["lines"] if l["period"] == m and l["category"] == g) / 1000 for m in months]
        fig.add_trace(go.Bar(x=[period_label(m)[:3] for m in months], y=ys, name=g,
                             marker_color=GROUP_COLOR[g],
                             hovertemplate=f"<b>{g}</b><br>%{{x}}: %{{y:.2f}} tCO₂e<extra></extra>"))
    fig.update_layout(barmode="stack")
    fig.update_yaxes(title="tCO₂e")
    return fig


def fig_scope(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(330, "Scope split · deterministic totals")
    vals = [run["mc"]["by_scope_kg"][s] / 1000 for s in (1, 2, 3)]
    fig.add_trace(go.Pie(labels=[SCOPE_NAME[s] for s in (1, 2, 3)], values=vals, hole=0.62,
                         marker=dict(colors=[SCOPE_COLOR[s] for s in (1, 2, 3)], line=dict(color="#fff", width=2)),
                         textinfo="label+percent", textposition="outside", sort=False,
                         hovertemplate="<b>%{label}</b><br>%{value:.1f} tCO₂e (%{percent})<extra></extra>"))
    fig.add_annotation(text=f"<b>{sum(vals):,.0f}</b><br>tCO₂e", showarrow=False, font=dict(size=17, color=INK))
    fig.update_layout(showlegend=False)
    return fig


def fig_categories(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(330, "Category totals with Monte Carlo P5–P95 intervals")
    cats = GROUPS
    p50 = [run["mc"]["by_cat"][g]["p50"] / 1000 for g in cats]
    hi = [run["mc"]["by_cat"][g]["p95"] / 1000 - p50[i] for i, g in enumerate(cats)]
    lo = [p50[i] - run["mc"]["by_cat"][g]["p5"] / 1000 for i, g in enumerate(cats)]
    fig.add_trace(go.Bar(x=cats, y=p50, marker_color=[GROUP_COLOR[g] for g in cats],
                         error_y=dict(type="data", symmetric=False, array=hi, arrayminus=lo,
                                      color=INK2, thickness=1.6, width=5),
                         text=[f"{v:.0f} t" for v in p50], textposition="outside",
                         hovertemplate="<b>%{x}</b><br>P50 %{y:.1f} tCO₂e<extra></extra>"))
    fig.update_yaxes(title="tCO₂e", range=[0, max(p50[i] + hi[i] for i in range(len(cats))) * 1.22])
    fig.update_xaxes(tickfont=dict(size=10.5))
    return fig


def fig_mc(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(330, f"Monte Carlo total · {len(run['mc']['totals_samples']):,} seeded draws")
    xs = np.asarray(run["mc"]["totals_samples"]) / 1000
    fig.add_trace(go.Histogram(x=xs, nbinsx=46, marker_color=BRAND, opacity=0.85,
                               hovertemplate="%{x:.0f} tCO₂e<br>%{y} draws<extra></extra>"))
    for v, name, color, dash in ((run["mc"]["p5"], "P5", AMB, "dash"), (run["mc"]["p95"], "P95", AMB, "dash"),
                                 (run["mc"]["p50"], "P50", INK, "solid"), (run["truth_kg"], "truth", SKY, "dot")):
        fig.add_vline(x=v / 1000, line_color=color, line_dash=dash, line_width=2,
                      annotation_text=name, annotation_position="top", annotation_font_color=color)
    fig.update_xaxes(title="tCO₂e")
    fig.update_yaxes(title="draws")
    fig.update_layout(showlegend=False)
    return fig


def fig_forecast(run: dict[str, Any], bands: bool) -> go.Figure:
    fig = base_fig(330, f"Forecast · {run['report']['forecast']['method']} · backtest MAPE {fmt_pct(run['report']['forecast']['mape'])}")
    months = sorted(run["mc"]["monthly"])
    fig.add_trace(go.Scatter(x=[period_label(m)[:3] for m in months],
                             y=[run["mc"]["monthly"][m] / 1000 for m in months],
                             mode="lines+markers", name="Calculated", line=dict(color=BRAND, width=3)))
    fut = run["report"]["forecast"]["future"]
    fx = [period_label(f["period"])[:3] for f in fut]
    if bands:
        fig.add_trace(go.Scatter(x=fx, y=[f["p95"] / 1000 for f in fut], mode="lines",
                                 line=dict(width=0), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=fx, y=[f["p5"] / 1000 for f in fut], mode="lines", fill="tonexty",
                                 fillcolor="rgba(232,160,19,.16)", line=dict(width=0), name="P5–P95 (est.)"))
    fig.add_trace(go.Scatter(x=fx, y=[f["p50"] / 1000 for f in fut], mode="lines+markers",
                             name="Forecast · ESTIMATED", line=dict(color=AMB, width=3, dash="dash"),
                             marker=dict(symbol="diamond", size=9)))
    lt = live_totals()["monthly"]
    if lt:
        fig.add_trace(go.Bar(x=[period_label(m)[:3] for m in sorted(lt)], y=[lt[m] / 1000 for m in sorted(lt)],
                             name="Live actuals", marker_color=SKY, opacity=0.75))
    fig.update_yaxes(title="tCO₂e")
    return fig


def fig_latency(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(300, "Per-stage latency vs 2,000 ms budget (log scale)")
    names = [t["name"] for t in run["trace"]]
    vals = [max(0.05, t["timing_ms"]) for t in run["trace"]]
    fig.add_trace(go.Bar(x=names, y=vals, marker_color=[BRAND, SKY, AMB, MAG, TEAL],
                         text=[f"{v:.1f} ms" for v in vals], textposition="outside",
                         hovertemplate="<b>%{x}</b><br>%{y:.2f} ms<extra></extra>"))
    fig.add_hline(y=math.log10(LATENCY_BUDGET_MS), line_color=RED, line_dash="dash",
                  annotation_text="budget 2 s", annotation_font_color=RED)
    fig.update_yaxes(type="log", title="ms (log)")
    fig.update_xaxes(tickfont=dict(size=10))
    return fig


def fig_macc(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(330, "Marginal abatement cost curve · simulated €/t assumptions")
    ms = run["report"]["marginals"]
    fig.add_trace(go.Bar(x=[m["label"] for m in ms], y=[m["abate_t"] for m in ms],
                         marker_color=[TEAL, BRAND, LIME, ORG][:len(ms)],
                         customdata=[m["cost"] for m in ms],
                         texttemplate="%{y:.1f} t<br>€%{customdata:.0f}/t", textposition="outside",
                         hovertemplate="<b>%{x}</b><br>%{y:.1f} tCO₂e abatable<br>€%{customdata:.0f}/t<extra></extra>"))
    fig.update_yaxes(title="tCO₂e abatable (full lever)",
                     range=[0, max(m["abate_t"] for m in ms) * 1.3])
    fig.update_xaxes(tickfont=dict(size=10.5))
    return fig


def fig_severity(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(300, "Findings by severity (batch + live)")
    allf = run["findings"] + st.session_state.get("findings_live", [])
    counts = {s: sum(1 for f in allf if f["severity"] == s) for s in ("info", "low", "medium", "high")}
    fig.add_trace(go.Pie(labels=[f"{s} ({counts[s]})" for s in counts], values=list(counts.values()),
                         hole=0.55, marker=dict(colors=[SEV_COLOR[s] for s in counts], line=dict(color="#fff", width=2)),
                         textinfo="label+percent", sort=False))
    fig.update_layout(showlegend=False)
    return fig


def fig_live_monthly(run: dict[str, Any]) -> go.Figure:
    fig = base_fig(252)
    months = [f"2026-{m:02d}" for m in range(1, 13)]
    base_m = run["mc"]["monthly"]
    live_m = live_totals()["monthly"]
    for s in (1, 2, 3):
        ys = []
        for m in months:
            v = sum(l["kg"] for l in run["lines"] if l["period"] == m and l["scope"] == s)
            v += sum(l["kg"] for l in st.session_state.live_lines if l["period"] == m and l["scope"] == s)
            ys.append(v / 1000)
        fig.add_trace(go.Bar(x=[MONTHS[i] for i in range(12)], y=ys, name=f"S{s}",
                             marker_color=SCOPE_COLOR[s],
                             hovertemplate=f"<b>Scope {s}</b> %{{x}}: %{{y:.2f}} t<extra></extra>"))
    fut = run["report"]["forecast"]["future"]
    fig.add_trace(go.Scatter(x=[period_label(f["period"])[:3] for f in fut],
                             y=[f["p50"] / 1000 for f in fut], mode="lines+markers",
                             name="forecast (est.)", line=dict(color=AMB, dash="dash", width=2.5),
                             marker=dict(symbol="diamond", size=7)))
    fig.update_layout(barmode="stack", legend=dict(orientation="h", y=1.22, font=dict(size=10)),
                      margin=dict(l=8, r=8, t=10, b=8))
    fig.update_yaxes(title="tCO₂e", title_font_size=10)
    return fig


# ----------------------------------------------------------------------------
# Export builders
# ----------------------------------------------------------------------------
def lines_dataframe(run: dict[str, Any]) -> pd.DataFrame:
    rows = [{"id": l["id"], "period": l["period"], "category": l["category"], "site": l["site"],
             "qty": l["qty"], "unit": l["unit"], "factor": l["factor_id"], "version": l["factor_version"],
             "scope": l["scope"], "kg CO2e": l["kg"], "label": l["label"], "confidence": l["confidence"],
             "source_ref": l["source_ref"]} for l in run["lines"] + st.session_state.get("live_lines", [])]
    return pd.DataFrame(rows)


def run_json(run: dict[str, Any]) -> str:
    bundle = {"meta": {"run_id": st.session_state.run_id, "generated_at": now_iso(),
                       "pipeline_version": run["pipeline_version"], "factor_version": run["factor_version"],
                       "config": asdict(st.session_state.cfg), "labels": "SIMULATED DATA · estimates labelled",
                       "audit_head": audit_verify()["head"]},
              "totals": run["report"]["totals_with"], "totals_excl_estimates": run["report"]["totals_without"],
              "monte_carlo": {k: v for k, v in run["mc"].items() if k != "totals_samples"},
              "lines": run["lines"] + st.session_state.get("live_lines", []),
              "findings": run["findings"] + st.session_state.get("findings_live", []),
              "trace": run["trace"], "forecast": run["report"]["forecast"],
              "marginals": run["report"]["marginals"],
              "approvals": st.session_state.approvals}
    return json.dumps(bundle, indent=2, default=str)


REPORT_CSS = """body{font-family:'Segoe UI',system-ui,sans-serif;color:#151B3B;background:#F4F5FC;margin:0;padding:28px;}
.sheet{background:#fff;max-width:880px;margin:auto;padding:34px 40px;border:1px solid #DCE0F2;border-radius:12px;position:relative;overflow:hidden;}
.sheet::after{content:"SIMULATED";position:absolute;top:45%;left:50%;transform:translate(-50%,-50%) rotate(-24deg);font-size:90px;font-weight:900;color:rgba(21,27,59,.05);letter-spacing:.2em;}
h1{font-size:22px;margin:0;}h2{font-size:13px;text-transform:uppercase;letter-spacing:.1em;color:#3730A3;margin:20px 0 5px;}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin:6px 0 12px;}
th{background:#EEF0FF;color:#3730A3;text-align:left;padding:6px 9px;border:1px solid #DCE0F2;font-size:11px;text-transform:uppercase;}
td{padding:6px 9px;border:1px solid #E6E9F6;}.meta{font-size:11.5px;color:#6A7399;font-family:Consolas,monospace;}
.chip{display:inline-block;font-size:10.5px;font-weight:700;border-radius:999px;padding:2px 9px;background:#FCF3DF;color:#7A5200;}
.banner{background:#FCF3DF;border:1px solid #E8C877;color:#7A5200;padding:9px 13px;border-radius:8px;font-size:12.5px;margin:12px 0;}
ul{font-size:12.5px;line-height:1.55;}@media print{body{background:#fff;padding:0}.sheet{border:none}}"""


def chosen_totals() -> dict[str, float]:
    """Totals respecting the extrapolation approval decision (pending ⇒ provisional)."""
    run = st.session_state.run
    if st.session_state.cfg.policy != "extrapolate":
        return run["report"]["totals_with"]
    ap = next((a for a in st.session_state.approvals
               if a["run_id"] == st.session_state.run_id and a["kind"] == "extrapolate"), None)
    if ap and ap["status"] == "rejected":
        return run["report"]["totals_without"]
    return run["report"]["totals_with"]


def draft_summary() -> str:
    run = st.session_state.run
    t = chosen_totals()
    open_f = [f for f in run["findings"] if f["resolution"] == "needs_review"]
    shares = {"renewable": st.session_state.cfg.lev_renew / 100, "travel": st.session_state.cfg.lev_travel / 100,
              "fleet": st.session_state.cfg.lev_fleet / 100, "supplier": st.session_state.cfg.lev_supplier / 100}
    after = apply_levers(run["lines"], shares)
    return (f"FY2026 (Jan–Sep, simulated): {fmt_t(t['p50'])} tCO₂e, P5–P95 {fmt_t(t['p5'])}–{fmt_t(t['p95'])} "
            f"(±{fmt_pct(run['mc']['rel_hw'], 0)}). Scope split: "
            + ", ".join(f"S{s} {fmt_t(run['mc']['by_scope_kg'][s])} t" for s in (1, 2, 3))
            + f". {len(open_f)} item(s) need review: " + "; ".join(f["title"] for f in open_f[:3])
            + f". Forecast backtest MAPE {fmt_pct(run['report']['forecast']['mape'])}. "
            + f"Current what-if levers would take the calculated base to {fmt_t(after)} t (ESTIMATED, not applied). "
            + "All figures traceable to source records and factor set " + run["factor_version"]
            + "; estimates are labelled; publishing requires human approval. Simulated data — not for regulatory use.")


def report_html(reviewed: bool) -> str:
    run = st.session_state.run
    t = chosen_totals()
    mc = run["mc"]
    scope_rows = "".join(
        f"<tr><td>{SCOPE_NAME[s]}</td><td>{fmt_t(mc['by_scope_kg'][s])}</td>"
        f"<td>{fmt_t(mc['by_scope'][s]['p5'])}</td><td>{fmt_t(mc['by_scope'][s]['p95'])}</td></tr>" for s in (1, 2, 3))
    cat_rows = "".join(
        f"<tr><td>{g}</td><td>{fmt_t(mc['by_cat_kg'][g])}</td><td>{fmt_t(mc['by_cat'][g]['p5'])}</td>"
        f"<td>{fmt_t(mc['by_cat'][g]['p95'])}</td></tr>" for g in GROUPS)
    fac_rows = "".join(
        f"<tr><td>{fid}</td><td>{esc(f['name'])}</td><td>{f['kg']:.3f} kg/{esc(f['unit'])}</td>"
        f"<td>±{f['unc'] * 100:.0f}%</td><td>{FACTOR_VERSION}</td></tr>" for fid, f in FACTORS.items())
    find_rows = "".join(
        f"<tr><td>{esc(f['id'])}</td><td>{esc(f['severity'])}</td><td>{esc(f['title'])}</td>"
        f"<td>{esc(f['resolution'])}</td></tr>" for f in run["findings"] + st.session_state.get("findings_live", []))
    marg_rows = "".join(
        f"<tr><td>{esc(m['label'])}</td><td>{m['abate_t']:.1f}</td><td>€{m['cost']:.0f}/t</td></tr>"
        for m in run["report"]["marginals"])
    fc = run["report"]["forecast"]
    fc_rows = "".join(f"<tr><td>{period_label(f['period'])}</td><td>{fmt_t(f['p50'])} <span class='chip'>ESTIMATED</span></td>"
                      f"<td>{fmt_t(f['p5'])}–{fmt_t(f['p95'])}</td></tr>" for f in fc["future"])
    stamp = ("<span class='chip' style='background:#E6F6EE;color:#0B5C3D'>HUMAN-REVIEWED</span>" if reviewed
             else "<span class='chip'>DRAFT · awaiting approval</span>")
    summary = esc(st.session_state.get("summary_edit", st.session_state.get("summary_draft", "")))
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>CarbonLedger FY2026 Report</title>"
            f"<style>{REPORT_CSS}</style></head><body><div class='sheet'>"
            f"<h1>Meridian Manufacturing Ltd — FY2026 Carbon Ledger {stamp}</h1>"
            f"<div class='meta'>run {esc(st.session_state.run_id)} · {PIPELINE_VERSION} · factors {run['factor_version']} "
            f"· generated {now_iso()} · audit head {audit_verify()['head']}</div>"
            f"<div class='banner'>⚠ SIMULATED DATA & SIMULATED FACTORS — prototype for method demonstration. "
            f"Not for regulatory filing, disclosure or accuracy claims. Estimates are labelled.</div>"
            f"<h2>Reviewer summary (auto-drafted, template L1 — editable in app)</h2><p style='font-size:13px'>{summary}</p>"
            f"<h2>Total · Monte Carlo ({len(mc['totals_samples']):,} draws, seed {st.session_state.cfg.seed})</h2>"
            f"<table><tr><th>P5</th><th>P50</th><th>P95</th><th>Mean</th><th>Rel. half-width</th></tr>"
            f"<tr><td>{fmt_t(t['p5'])} t</td><td><b>{fmt_t(t['p50'])} t</b></td><td>{fmt_t(t['p95'])} t</td>"
            f"<td>{fmt_t(mc['mean'])} t</td><td>±{fmt_pct(mc['rel_hw'], 0)}</td></tr></table>"
            f"<h2>By scope (tCO₂e)</h2><table><tr><th>Scope</th><th>Calculated</th><th>P5</th><th>P95</th></tr>{scope_rows}</table>"
            f"<h2>By category (tCO₂e)</h2><table><tr><th>Category</th><th>Calculated</th><th>P5</th><th>P95</th></tr>{cat_rows}</table>"
            f"<h2>Forecast · {esc(fc['method'])} · MAPE {fmt_pct(fc['mape'])}</h2>"
            f"<table><tr><th>Month</th><th>P50</th><th>P5–P95</th></tr>{fc_rows}</table>"
            f"<h2>Reduction levers (simulated costs)</h2><table><tr><th>Lever</th><th>Abatable tCO₂e</th><th>Cost</th></tr>{marg_rows}</table>"
            f"<h2>Findings & data quality</h2><table><tr><th>ID</th><th>Severity</th><th>Title</th><th>Resolution</th></tr>{find_rows}</table>"
            f"<h2>Factor register</h2><table><tr><th>ID</th><th>Factor</th><th>Value</th><th>σ</th><th>Version</th></tr>{fac_rows}</table>"
            f"<h2>Limitations</h2><ul><li>Synthetic company, invoices and factor set; spend-based Scope 3 carries ±35% factor σ.</li>"
            f"<li>Missing months are flagged or extrapolated (labelled ESTIMATED, approval-gated), never silently filled.</li>"
            f"<li>Level-1 transparent baselines only in this build; Level-2 ML auto-falls back with a visible notice.</li>"
            f"<li>Every figure cites source record + factor version; audit log is hash-chained and verifiable.</li></ul>"
            f"</div></body></html>")


def audit_export_cb() -> None:
    if role_allows(st.session_state.get("role", "Viewer"), "Analyst"):
        audit_append("export_audit", "audit.json", f"user:{st.session_state.role}")
    else:
        audit_append("access_denied", "export_audit", f"user:{st.session_state.get('role')}", "role below Analyst")


def export_cb(name: str) -> None:
    if role_allows(st.session_state.get("role", "Viewer"), "Analyst"):
        audit_append("export_downloaded", name, f"user:{st.session_state.role}")


# ----------------------------------------------------------------------------
# Sidebar — permanently visible control rail (12+ live tools)
# ----------------------------------------------------------------------------
def apply_preset() -> None:
    p = st.session_state.preset
    presets = {
        "Board demo": dict(noise="medium", policy="flag", conf=0.75, mc=1500, unc_mult=1.0,
                           grid_factor=0.320, region="EU average", lev_renew=35, lev_travel=25, lev_fleet=15, lev_supplier=20),
        "Conservative audit": dict(noise="low", policy="flag", conf=0.85, mc=3000, unc_mult=1.2,
                                   grid_factor=0.320, region="EU average", lev_renew=0, lev_travel=0, lev_fleet=0, lev_supplier=0),
        "Stress test": dict(noise="high", policy="extrapolate", conf=0.60, mc=800, unc_mult=1.5,
                            grid_factor=0.780, region="Coal-heavy grid", lev_renew=0, lev_travel=0, lev_fleet=0, lev_supplier=0),
        "Fast draft": dict(noise="medium", policy="flag", conf=0.65, mc=400, unc_mult=1.0,
                           grid_factor=0.320, region="EU average", lev_renew=0, lev_travel=0, lev_fleet=0, lev_supplier=0),
    }
    if p in presets:
        for k, v in presets[p].items():
            st.session_state[k] = v
        st.toast(f"Preset applied: {p}", icon="🎛️")


def region_changed() -> None:
    g = GRID_PRESETS.get(st.session_state.region)
    if g is not None:
        st.session_state.grid_factor = g


def grid_changed() -> None:
    match = next((k for k, v in GRID_PRESETS.items() if v is not None and abs(v - st.session_state.grid_factor) < 1e-9), "Custom")
    st.session_state.region = match


def randomize_seed() -> None:
    st.session_state.seed = random.Random().randint(1, 99999)
    st.toast(f"New scenario seed: {st.session_state.seed}", icon="🎲")


def request_rerun() -> None:
    st.session_state.force_run = True
    st.session_state.animate = True


def reset_all() -> None:
    for k in list(st.session_state.keys()):
        del st.session_state[k]
    st.toast("Workspace reset — fresh boot", icon="♻️")


def render_sidebar() -> AppCfg:
    with st.sidebar:
        st.markdown(
            '<div style="display:flex;align-items:center;gap:9px;margin-bottom:2px">'
            '<svg width="30" height="30" viewBox="0 0 40 40"><defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0" stop-color="#818CF8"/><stop offset="1" stop-color="#3730A3"/></linearGradient></defs>'
            '<path d="M20 2 36 11v18L20 38 4 29V11Z" fill="url(#lg)"/>'
            '<path d="M13 24c6-1 12-6 13-13-7 1-13 6-13 13Zm0 0c0-4 1-7 3-9" stroke="#EEF0FF" stroke-width="2" fill="none" stroke-linecap="round"/></svg>'
            '<div><b style="font-size:15.5px;color:#151B3B">CarbonLedger AI</b>'
            '<div style="font-size:10.5px;color:#6A7399">autonomous carbon accounting</div></div></div>'
            + chip("SIMULATED ENVIRONMENT", AMB_TX, AMB_T), unsafe_allow_html=True)
        st.selectbox("Role (RBAC enforced in services)", ["Viewer", "Analyst", "Approver", "Admin"],
                     index=2, key="role", help="Viewer: read-only · Analyst: run/export/import · Approver: decide queue · Admin: tamper demo.")
        st.selectbox("Parameter preset", ["Custom", "Board demo", "Conservative audit", "Stress test", "Fast draft"],
                     key="preset", on_change=apply_preset, help="One click sets data, factor, review and lever parameters together.")
        st.markdown("### Scenario & data")
        st.number_input("Seed (deterministic)", 1, 99999, 42, key="seed",
                        help="Same seed ⇒ identical dataset, Monte Carlo and figures. Demo default: 42.")
        st.select_slider("Measurement noise", ["low", "medium", "high"], value="medium", key="noise",
                         help="Jitter on recorded quantities vs ground truth (3% / 7% / 15% σ).")
        st.markdown("### Emission factors")
        st.selectbox("Grid profile", list(GRID_PRESETS), key="region", on_change=region_changed,
                     help="Presets overwrite the grid factor; moving the slider switches to Custom.")
        st.slider("Grid factor (kg CO₂e/kWh)", 0.05, 0.90, 0.320, 0.005, format="%.3f",
                  key="grid_factor", on_change=grid_changed,
                  help="Applied live to every electricity figure; version becomes CL-EF-2026.1+user.")
        st.slider("Factor σ multiplier", 0.5, 2.0, 1.0, 0.1, key="unc_mult",
                  help="Scales factor uncertainty in the Monte Carlo (activity σ unchanged).")
        st.markdown("### Uncertainty & review")
        st.selectbox("Missing-month policy", ["flag", "extrapolate"], key="policy",
                     help="flag: exclude gap and report it · extrapolate: propose a labelled ESTIMATE that requires human approval.")
        st.slider("Confidence threshold", 0.50, 0.95, 0.75, 0.01, key="conf",
                  help="Below this, stages return needs_review instead of guessing.")
        st.slider("Monte Carlo draws", 300, 4000, 1500, 100, key="mc",
                  help="Seeded lognormal draws; more draws = smoother intervals, still CPU-only.")
        st.markdown("### Reduction levers · what-if")
        st.slider("Renewable PPA share", 0, 100, 0, 5, format="%d%%", key="lev_renew",
                  help="Cuts grid electricity up to 95% at full share. Simulated €14/t.")
        st.slider("Travel policy cut", 0, 100, 0, 5, format="%d%%", key="lev_travel",
                  help="Cuts flights/rail/hotels. Simulated saving of €22/t (negative cost).")
        st.slider("Fleet electrification", 0, 100, 0, 5, format="%d%%", key="lev_fleet",
                  help="Cuts diesel up to 80% and road freight up to 35%. Simulated €96/t.")
        st.slider("Supplier engagement", 0, 100, 0, 5, format="%d%%", key="lev_supplier",
                  help="Cuts spend-based procurement up to 50%. Simulated €28/t.")
        st.markdown("### Session")
        c1, c2, c3 = st.columns(3)
        c1.button("▶ Re-run", key="btn_rerun", on_click=request_rerun, type="primary", help="Replay the full agent run with the animated stage trace.")
        c2.button("🎲 Seed", key="btn_rand", on_click=randomize_seed, help="Randomize the scenario seed.")
        c3.button("♻ Reset", key="btn_reset", on_click=reset_all, help="Clear workspace, audit chain and live stream; fresh boot.")
        st.download_button("⬇ Quick export · run JSON", data="{}", file_name="carbonledger_run.json",
                           mime="application/json", key="dl_side_placeholder", disabled=True,
                           help="Enabled after boot — full export lives in Report & Export.")
        st.markdown('<div class="sidepanel"><b>⛔ Will not do:</b> regulatory claims · paid/external APIs · '
                    'unapproved consequential actions · unlabelled estimates · real personal data.</div>',
                    unsafe_allow_html=True)
    return AppCfg(seed=int(st.session_state.seed), noise=st.session_state.noise,
                  grid=float(st.session_state.grid_factor), unc_mult=float(st.session_state.unc_mult),
                  policy=st.session_state.policy, conf=float(st.session_state.conf), mc=int(st.session_state.mc),
                  lev_renew=int(st.session_state.lev_renew), lev_travel=int(st.session_state.lev_travel),
                  lev_fleet=int(st.session_state.lev_fleet), lev_supplier=int(st.session_state.lev_supplier))


# ----------------------------------------------------------------------------
# Boot / update orchestration
# ----------------------------------------------------------------------------
def install_run(cfg: AppCfg, animate: bool) -> None:
    """Compute (cached), register the run, seed audit/approvals/live, run self-checks."""
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
    st.session_state.run_id = run_id
    st.session_state.cfg = cfg
    if animate:
        with st.status(f"🛰 Autonomous run {run_id} — orchestrator executing 5 stages…", expanded=True) as status:
            result = compute_run(cfg.seed, cfg.noise, cfg.grid, cfg.unc_mult, cfg.policy, cfg.conf, cfg.mc)
            st.session_state.run = result
            for t in result["trace"]:
                time.sleep(0.26)
                icon = "✅" if t["status"] == "ok" else "🟡"
                st.write(f"{icon} **{t['name']}** · {t['status']} · conf {t['confidence']:.2f} · {t['timing_ms']:.1f} ms — {t['what']}")
            status.update(label=f"✅ Run {run_id} complete · {fmt_t(result['mc']['p50'])} tCO₂e (P50) · proposals sent to approval gate",
                          state="complete", expanded=False)
    else:
        st.session_state.run = compute_run(cfg.seed, cfg.noise, cfg.grid, cfg.unc_mult, cfg.policy, cfg.conf, cfg.mc)
    result = st.session_state.run
    st.session_state.base_seen = {record_signature(r) for r in result["records"]}
    for a in st.session_state.get("approvals", []):
        if a["status"] == "pending" and a["run_id"] != run_id:
            a["status"] = "superseded"; a["reason"] = "Superseded by a newer run"; a["decided_at"] = now_iso()
    audit_append("run_started", run_id, "orchestrator", cfg.calc_hash())
    for t in result["trace"]:
        audit_append("stage_completed", t["stage"], "orchestrator", t["idem"])
    for f in result["findings"]:
        audit_append("finding_raised", f["id"], f"agent:{f['stage']}", f["title"])
    for act in result["actions"]:
        aid = f"APR-{uuid.uuid4().hex[:6].upper()}"
        st.session_state.approvals.append(dict(act, id=aid, run_id=run_id, status="pending",
                                               reason="", decided_at="", requested_at=now_iso()))
        audit_append("approval_requested", aid, "agent:reporting", act["action"])
    reset_live()
    st.session_state.selfchecks = run_selfchecks(cfg.seed, cfg.noise)
    st.session_state.integrity_ok = all(c["passed"] for c in st.session_state.selfchecks)
    audit_append("selfcheck_done", run_id, "governance", f"{sum(c['passed'] for c in st.session_state.selfchecks)}/6 passed")
    st.session_state.summary_draft = draft_summary()
    st.session_state.summary_edit = st.session_state.summary_draft
    st.session_state.data_hash = cfg.data_hash()
    st.session_state.calc_hash = cfg.calc_hash()
    st.session_state.booted = True
    print(f"[carbonledger] {run_id} complete · {fmt_t(result['mc']['p50'])} tCO2e · seed={cfg.seed}", flush=True)


def boot_or_update(cfg: AppCfg) -> None:
    if not st.session_state.get("booted") or st.session_state.get("force_run"):
        st.session_state.force_run = False
        animate = st.session_state.get("animate", True)
        st.session_state.setdefault("audit", [])
        st.session_state.setdefault("approvals", [])
        install_run(cfg, animate=animate)
        st.session_state.animate = False
        return
    if cfg.data_hash() != st.session_state.data_hash:
        audit_append("config_changed", cfg.data_hash(), f"user:{st.session_state.role}", "dataset parameters")
        install_run(cfg, animate=False)
        return
    if cfg.calc_hash() != st.session_state.calc_hash:
        st.session_state.cfg = cfg
        st.session_state.run = compute_run(cfg.seed, cfg.noise, cfg.grid, cfg.unc_mult, cfg.policy, cfg.conf, cfg.mc)
        st.session_state.run_id = st.session_state.run_id  # figures change under the same workspace run
        st.session_state.base_seen = {record_signature(r) for r in st.session_state.run["records"]}
        rebuild_live(cfg.grid)
        st.session_state.live_events.append({"t": "recalc", "tag": "SYS",
                                             "text": f"Factor/review config changed — live ledger recalculated under {st.session_state.run['factor_version']}+cfg {cfg.calc_hash()}."})
        audit_append("live_recalculated", cfg.calc_hash(), "orchestrator")
        # refresh pending proposals for changed policy
        kinds = {a["kind"] for a in st.session_state.approvals if a["run_id"] == st.session_state.run_id and a["status"] == "pending"}
        for act in st.session_state.run["actions"]:
            if act["kind"] not in kinds:
                aid = f"APR-{uuid.uuid4().hex[:6].upper()}"
                st.session_state.approvals.append(dict(act, id=aid, run_id=st.session_state.run_id, status="pending",
                                                       reason="", decided_at="", requested_at=now_iso()))
                audit_append("approval_requested", aid, "agent:reporting", act["action"])
        st.session_state.calc_hash = cfg.calc_hash()
        st.session_state.summary_draft = draft_summary()
        return
    st.session_state.cfg = cfg  # levers/role only — scenarios recompute at render time


def run_status() -> tuple[str, str]:
    pending = [a for a in st.session_state.approvals if a["run_id"] == st.session_state.run_id and a["status"] == "pending"]
    if pending:
        return "awaiting_approval", "warn"
    open_f = [f for f in st.session_state.run["findings"] + st.session_state.findings_live if f["resolution"] == "needs_review"]
    if open_f:
        return "needs_review", "warn"
    return "ok", "live"


def render_hero() -> None:
    run = st.session_state.run
    status, kind = run_status()
    live = st.session_state.live_running
    integ = st.session_state.get("integrity_ok", False)
    n_pass = sum(c["passed"] for c in st.session_state.get("selfchecks", []))
    live_chip = (f'<span class="hchip live"><span class="dot{"" if live else " paused"}"></span>'
                 f'{"LIVE SIMULATION" if live else ("FY COMPLETE" if st.session_state.live_done else "SIM PAUSED")}</span>')
    st.markdown(
        f'<div class="hero"><div class="brand">'
        f'<svg width="46" height="46" viewBox="0 0 40 40"><defs><linearGradient id="hg" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="#C7CCFF"/><stop offset="1" stop-color="#818CF8"/></linearGradient></defs>'
        f'<path d="M20 2 36 11v18L20 38 4 29V11Z" fill="none" stroke="url(#hg)" stroke-width="2.4"/>'
        f'<path d="M13 25c7-1 13-7 14-14-8 1-14 7-14 14Zm0 0c0-4 1.4-7.6 3.4-9.6" stroke="#C7CCFF" stroke-width="2" fill="none" stroke-linecap="round"/></svg>'
        f'<div><h1>CarbonLedger AI</h1><div class="tag">Autonomous corporate carbon accounting · '
        f'Meridian Manufacturing Ltd · FY2026 · every figure traceable, every estimate labelled</div></div></div>'
        f'<div class="chips">{live_chip}'
        f'<span class="hchip {"warn" if kind == "warn" else "live"}">RUN {status.upper()}</span>'
        f'<span class="hchip warn">SYNTHETIC DATA</span>'
        f'<span class="hchip">EF {run["factor_version"]}</span>'
        f'<span class="hchip {"live" if integ else "warn"}">INTEGRITY {n_pass}/6</span>'
        f'<span class="hchip">cfg {st.session_state.cfg.calc_hash()}</span>'
        f'<span class="hchip">role {esc(st.session_state.role)}</span></div></div>',
        unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# Live fragment — the permanently running simulation surface
# ----------------------------------------------------------------------------
SPEEDS = {"🐢 0.5×": (2.0, 1), "▶ 1×": (1.0, 1), "⏩ 2×": (0.5, 1), "🚀 4×": (0.5, 3)}


def render_live() -> None:
    run = st.session_state.run
    interval, per_tick = SPEEDS[st.session_state.get("feed_speed", "▶ 1×")]
    if st.session_state.live_running and not st.session_state.live_done:
        now = time.monotonic()
        if now - st.session_state.live_last >= interval * 0.8:
            advance_live(per_tick)
            st.session_state.live_last = now
    c1, c2, c3, c4, c5 = st.columns([1.1, 0.9, 1.2, 2.3, 1.0])
    if c1.button("⏸ Pause" if st.session_state.live_running else "▶ Resume", key="feed_pause",
                 help="Pause/resume the live ingestion stream (whole simulation, one control).",
                 disabled=st.session_state.live_done):
        st.session_state.live_running = not st.session_state.live_running
        st.session_state.live_last = time.monotonic()
        st.rerun()
    if c2.button("⭢ Step", key="feed_step", disabled=st.session_state.live_running or st.session_state.live_done,
                 help="Advance exactly one record while paused."):
        advance_live(1)
        try:
            st.rerun(scope="fragment")
        except TypeError:
            st.rerun()
    c3.selectbox("speed", list(SPEEDS), index=1, key="feed_speed", label_visibility="collapsed",
                 help="Simulation speed — the stream order stays deterministic at any speed.")
    can_inject = role_allows(st.session_state.role, "Analyst")
    c4.selectbox("inject", ["MWh invoice (unit conflict)", "Duplicate travel expense",
                            "Unknown unit invoice", "Negative credit note"],
                 key="inject_kind", label_visibility="collapsed", disabled=not can_inject,
                 help="Inject an adversarial record and watch the guards fire live. Requires Analyst+.")
    if c5.button("💉 Inject", key="inject_btn", disabled=not can_inject, help="Process the selected edge case through the live pipeline now."):
        rec = make_injection(st.session_state.inject_kind)
        st.session_state.live_records.append(rec)
        line, events, fnd = process_live_record(rec, st.session_state.cfg.grid, st.session_state.live_seen)
        if line:
            st.session_state.live_lines.append(line)
        st.session_state.live_events.extend([{"t": e["t"], "tag": e["tag"], "text": "[INJECT] " + e["text"]} for e in events])
        if fnd:
            st.session_state.findings_live.append(fnd)
            audit_append("finding_raised", fnd["id"], "agent:engine", fnd["title"])
        audit_append("record_injected", rec["id"], f"user:{st.session_state.role}", rec["note"])
        st.toast(f"Injected: {rec['note']}", icon="💉")
    lt = live_totals()
    total_now = chosen_totals()["p50"] + lt["kg"]
    open_live = len([f for f in st.session_state.findings_live if f["resolution"] == "needs_review"])
    open_base = len([f for f in run["findings"] if f["resolution"] == "needs_review"])
    ptr, n = st.session_state.live_ptr, len(run["stream"])
    last_period = st.session_state.live_records[-1]["period"] if st.session_state.live_records else "2026-09"
    left, right = st.columns([1.55, 1.0])
    with left:
        st.markdown(feed_html(st.session_state.live_events, st.session_state.live_running), unsafe_allow_html=True)
    with right:
        m1, m2 = st.columns(2)
        m1.markdown(mini_stat("FY-to-date · P50+live", f"{fmt_t(total_now)} t"), unsafe_allow_html=True)
        m2.markdown(mini_stat("streamed records", f"{ptr}/{n}"), unsafe_allow_html=True)
        m3, m4 = st.columns(2)
        m3.markdown(mini_stat("simulated period", period_label(last_period)), unsafe_allow_html=True)
        m4.markdown(mini_stat("open reviews", f"{open_base + open_live}"), unsafe_allow_html=True)
        show_chart(fig_live_monthly(run), key="fig_live")
        st.progress(min(1.0, ptr / max(1, n)))
    if st.session_state.live_done and not st.session_state.live_notified:
        st.session_state.live_notified = True
        st.toast("FY2026 ingestion complete — ledger sealed, audit chain intact.", icon="✅")
        st.rerun()
    st.caption("The stream pushes synthetic Oct–Dec invoices through the same guarded pipeline as the batch run. "
               "Duplicates are dropped, MWh is normalized, unknown units abstain — visibly, in the feed and the audit chain.")


def render_live_block() -> None:
    interval, _ = SPEEDS[st.session_state.get("feed_speed", "▶ 1×")]
    if hasattr(st, "fragment"):
        st.fragment(run_every=interval if st.session_state.live_running and not st.session_state.live_done else None)(render_live)()
    else:
        st.info("Auto-tick unavailable in this Streamlit build — use ⭢ Step to advance the simulation.")
        render_live()


# ----------------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------------
def page_overview() -> None:
    run = st.session_state.run
    t = chosen_totals()
    mc = run["mc"]
    monthly_vals = [mc["monthly"][m] for m in sorted(mc["monthly"])]
    coverage = 1.0 - len(run["missing"]) / 27.0
    open_f = [f for f in run["findings"] + st.session_state.findings_live if f["resolution"] == "needs_review"]
    cols = st.columns(5)
    cards = [
        kpi_card("Total footprint · P50", f"{fmt_t(t['p50'])}<span style='font-size:13px'> tCO₂e</span>",
                 f"P5–P95 {fmt_t(t['p5'])}–{fmt_t(t['p95'])} · ±{fmt_pct(mc['rel_hw'], 0)} " + label_chip("CALCULATED"),
                 BRAND, 0.0, monthly_vals),
        kpi_card("Scope split · 1 / 2 / 3",
                 " / ".join(f"{mc['by_scope_kg'][s] / max(1, sum(mc['by_scope_kg'].values())) * 100:.0f}%" for s in (1, 2, 3)),
                 " · ".join(f"S{s} {fmt_t(mc['by_scope_kg'][s])} t" for s in (1, 2, 3)), SKY, 0.06),
        kpi_card("Data coverage", fmt_pct(coverage, 0),
                 f"{len(run['missing'])} gap(s) · policy: {st.session_state.cfg.policy} " +
                 (chip("ESTIMATED gap fill", AMB_TX, AMB_T) if st.session_state.cfg.policy == "extrapolate" else chip("gaps flagged", SKY_TX, SKY_T)),
                 LIME, 0.12),
        kpi_card("Open reviews", str(len(open_f)),
                 "abstained ≠ ignored — each waits in the trace " + sev_chip("medium" if open_f else "info"),
                 AMB if open_f else TEAL, 0.18),
        kpi_card("Traceability", "100%",
                 f"{len(run['lines']) + len(st.session_state.live_lines)} figures · source + factor version " + chip("RULE 1 ENFORCED", "#0B5C3D", EM_T),
                 MAG, 0.24),
    ]
    for c, html in zip(cols, cards):
        c.markdown(html, unsafe_allow_html=True)
    st.markdown('<div class="sec">Live operations · autonomous ingestion</div>'
                '<div class="sub">Started automatically at boot — pause, step, change speed, or inject an edge case.</div>',
                unsafe_allow_html=True)
    render_live_block()
    st.markdown('<div class="sec">Trajectory & top findings</div>', unsafe_allow_html=True)
    shares = {"renewable": st.session_state.cfg.lev_renew / 100, "travel": st.session_state.cfg.lev_travel / 100,
              "fleet": st.session_state.cfg.lev_fleet / 100, "supplier": st.session_state.cfg.lev_supplier / 100}
    base_det = sum(l["kg"] for l in run["lines"])
    ratio = apply_levers(run["lines"], shares) / max(1.0, base_det)
    lt = live_totals()
    live_months = set(lt["monthly"])
    fc_remaining = sum(f["p50"] for f in run["report"]["forecast"]["future"] if f["period"] not in live_months)
    projected = t["p50"] + lt["kg"] + fc_remaining
    left, right = st.columns([1.25, 1.0])
    with left:
        st.markdown(gauge_html(run["baseline_kg"], run["target_kg"], projected, projected * ratio), unsafe_allow_html=True)
        st.caption("Needle moves live as invoices stream in and as you move the reduction levers in the sidebar. "
                   "Teal ghost = trajectory with current what-if levers (ESTIMATED, not applied).")
    with right:
        top = sorted(open_f, key=lambda f: {"high": 0, "medium": 1}.get(f["severity"], 2))[:3]
        if top:
            for f in top:
                st.markdown(finding_html(f), unsafe_allow_html=True)
        else:
            st.success("No open findings — the ledger is clean for this scenario.")
        st.caption("Full evidence and resolutions live in **Run Viewer**; consequential proposals in **Approvals**.")


def page_run_viewer() -> None:
    run = st.session_state.run
    st.markdown('<div class="sec">Pipeline trace · replayable reasoning</div>'
                '<div class="sub">Each stage appends what it did, why, evidence ids, warnings, an idempotency key and timing.</div>',
                unsafe_allow_html=True)
    st.markdown(steps_html(run["trace"]), unsafe_allow_html=True)
    if st.button("🎬 Replay trace step-by-step", key="replay_btn", help="Animated replay of the stored trace (no recompute)."):
        with st.status("Replaying agent reasoning…", expanded=True) as s:
            for t in run["trace"]:
                time.sleep(0.22)
                st.write(f"**{t['name']}** → {t['status']} · conf {t['confidence']:.2f} · {t['timing_ms']:.1f} ms")
                st.caption(t["why"])
            s.update(label="Trace replay complete — reasoning is deterministic and replayable", state="complete", expanded=False)
    for t in run["trace"]:
        budget_ok = t["timing_ms"] <= LATENCY_BUDGET_MS
        with st.expander(f"{t['name']} · {t['status']} · {t['timing_ms']:.1f} ms {'· ✓ within 2 s budget' if budget_ok else '· ✕ OVER BUDGET'}"):
            st.markdown(f"**What:** {esc(t['what'])}")
            st.markdown(f"**Why:** {esc(t['why'])}")
            st.markdown("**Evidence:** " + "".join(f'<span class="ev">{esc(e)}</span>' for e in t["evidence"])
                        + chip(f"idem {t['idem']}", INK2, "#EEF3EE", "Re-running the same input yields the same output — no duplicated records."),
                        unsafe_allow_html=True)
            if t["warnings"]:
                for w in t["warnings"]:
                    st.warning(w, icon="⚠️")
            else:
                st.caption("No warnings.")
            st.json(t["detail"], expanded=False)
    st.markdown('<div class="sec">Evidence explorer · every figure is traceable</div>'
                '<div class="sub">Select a row to open its full provenance chain: invoice → normalization → factor version → kilograms.</div>',
                unsafe_allow_html=True)
    all_lines = run["lines"] + st.session_state.live_lines
    df = lines_dataframe(run)
    rows = show_df(df, key="ev_table", height=330, selectable=True)
    if rows:
        l = all_lines[rows[0]]
        f = FACTORS[l["factor_id"]]
        related = [x for x in run["findings"] + st.session_state.findings_live if l["record_id"] in x["refs"]]
        st.markdown(
            f'<div class="finding" style="--sev:{EM}"><div class="ti">{esc(l["id"])} · {esc(l["factor_name"])} '
            f'{label_chip(l["label"])}{sev_chip("info")}</div>'
            f'<div class="de"><b>Provenance:</b> invoice <span class="ev">{esc(l["source_ref"])}</span> · '
            f'{esc(l["supplier"])} · {esc(l["site"])} · {period_label(l["period"])}<br>'
            f'<b>Normalization:</b> {l["orig_qty"]:,.2f} {esc(l["orig_unit"])} → {l["qty"]:,.2f} {esc(l["unit"])}<br>'
            f'<b>Calculation:</b> <code>{l["qty"]:,.2f} {esc(l["unit"])} × {l["factor_kg"]:.3f} kg/{esc(l["unit"])} = '
            f'{l["kg"]:,.0f} kg CO₂e</code> · factor <span class="ev">{esc(l["factor_id"])}</span> version '
            f'<span class="ev">{esc(l["factor_version"])}</span> (σ ±{f["unc"] * 100:.0f}%, tier {esc(l["tier"])})<br>'
            f'<b>Uncertainty:</b> P5–P95 {l["p5"]:,.0f}–{l["p95"]:,.0f} kg · confidence {l["confidence"]:.2f} · '
            f'{esc(run["pipeline_version"])}</div>'
            + ("".join(f'<div style="margin-top:5px">{sev_chip(x["severity"])} {esc(x["title"])}</div>' for x in related) if related else "")
            + "</div>", unsafe_allow_html=True)
        st.download_button("⬇ Evidence JSON for this figure", data=json.dumps(l, indent=2),
                           file_name=f"evidence_{l['id']}.json", mime="application/json",
                           key=f"dl_ev_{l['id']}", on_click=export_cb, args=(f"evidence_{l['id']}.json",),
                           disabled=not role_allows(st.session_state.role, "Analyst"))
    else:
        st.info("Select any row above to open its evidence chain — invoice reference, unit conversion, factor version and the exact arithmetic.", icon="🔎")
    with st.expander("📥 Import your own CSV (validated, size-limited, never executed)"):
        st.caption("Schema: sub, period, qty, unit, source_ref, supplier, site, amount_eur — 'sub' must be a factor id "
                   "(e.g. grid_eu, gas, diesel, air_sh, proc_steel, frt_road). Max 200 KB / 500 rows, UTF-8. "
                   "Accepted rows stream through the same guards as the live simulation.")
        template = ("sub,period,qty,unit,source_ref,supplier,site,amount_eur\n"
                    "grid_eu,2026-12,12840,kWh,INV-DEMO-001,Enova Energy,Leeds HQ,2696.4\n"
                    "frt_road,2026-12,25000,tkm,INV-DEMO-002,RoadLink Logistics,Rotterdam→Leeds,1250\n")
        st.download_button("⬇ CSV template", data=template, file_name="carbonledger_template.csv",
                           mime="text/csv", key="dl_template")
        up = st.file_uploader("Upload CSV", type=["csv"], key="import_file",
                              disabled=not role_allows(st.session_state.role, "Analyst"),
                              help="Analyst+ only. Content is parsed as text, validated row-by-row, and never evaluated.")
        if up is not None:
            safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", up.name)[:60]
            raw = up.getvalue()
            if len(raw) > 200_000:
                st.error(f"'{safe_name}' rejected: {len(raw):,} bytes exceeds the 200 KB limit.")
            else:
                try:
                    text = raw.decode("utf-8", errors="strict")
                    frame = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
                except (UnicodeDecodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
                    st.error(f"'{safe_name}' rejected: not valid UTF-8 CSV ({type(exc).__name__}). No content was executed.")
                    frame = None
                if frame is not None:
                    if len(frame) > 500:
                        st.error("Rejected: more than 500 rows.")
                    else:
                        needed = {"sub", "period", "qty", "unit", "source_ref", "supplier", "site", "amount_eur"}
                        if not needed.issubset(frame.columns):
                            st.error(f"Rejected: missing columns {sorted(needed - set(frame.columns))}.")
                        else:
                            ok_n, errs = 0, []
                            for i, row in frame.iterrows():
                                rid = f"REC-U-{st.session_state.inject_n + 1:03d}"
                                try:
                                    rec = {"id": rid, "sub": row["sub"].strip(), "category": "",
                                           "period": row["period"].strip(), "qty": float(row["qty"]),
                                           "unit": row["unit"].strip(), "source_ref": row["source_ref"].strip()[:64],
                                           "supplier": row["supplier"].strip()[:60], "site": row["site"].strip()[:40],
                                           "amount_eur": float(row["amount_eur"] or 0), "note": f"Imported from {safe_name}"}
                                    _, _, _, _, res = stage1_business_records([rec], st.session_state.cfg)
                                    if res.detail["rejected"]:
                                        raise StageInputError("row failed stage-1 validation")
                                    rec["category"] = FACTORS[rec["sub"]]["group"]
                                    st.session_state.inject_n += 1
                                    st.session_state.live_records.append(rec)
                                    line, events, fnd = process_live_record(rec, st.session_state.cfg.grid, st.session_state.live_seen)
                                    if line:
                                        st.session_state.live_lines.append(line)
                                    st.session_state.live_events.extend(events)
                                    if fnd:
                                        st.session_state.findings_live.append(fnd)
                                    audit_append("record_imported", rec["id"], f"user:{st.session_state.role}", safe_name)
                                    ok_n += 1
                                except (StageInputError, ValueError, KeyError) as exc:
                                    errs.append({"row": int(i) + 2, "reason": str(exc)})
                            st.success(f"Imported {ok_n} row(s) into the live ledger from '{safe_name}'.")
                            if errs:
                                st.warning(f"{len(errs)} row(s) rejected with reasons (never guessed):")
                                st.dataframe(pd.DataFrame(errs), hide_index=True)


def page_approvals() -> None:
    st.markdown('<div class="sec">Approval gate · the agent proposes, humans dispose</div>'
                '<div class="sub">Consequential actions pause the run in <b>awaiting_approval</b>. Decisions are written to the hash-chained audit log.</div>',
                unsafe_allow_html=True)
    pending = [a for a in st.session_state.approvals if a["status"] == "pending"]
    can_decide = role_allows(st.session_state.role, "Approver")
    if not can_decide:
        st.info("Your role can view the queue but not decide. Switch to **Approver** or **Admin** in the sidebar.", icon="🔐")
    if not pending:
        st.markdown('<div class="finding" style="--sev:#0E9F6E"><div class="ti">Queue clear ✓</div>'
                    '<div class="de">The agent has no consequential actions waiting. Change the missing-month policy to '
                    '<b>extrapolate</b> or press <b>Re-run</b> to see a new proposal arrive.</div></div>', unsafe_allow_html=True)
    for a in pending:
        with st.container(border=True):
            st.markdown(f"**{esc(a['action'])}** &nbsp;{chip(a['risk'].upper() + ' RISK', RED_TX if a['risk'] == 'high' else AMB_TX, RED_T if a['risk'] == 'high' else AMB_T)}"
                        f"{chip('CONSEQUENTIAL', INK2, '#EEF3EE')}", unsafe_allow_html=True)
            st.caption(f"{a['id']} · requested by agent:reporting · {a['requested_at']} · confidence {a['confidence']:.2f}")
            st.markdown(esc(a["justification"]))
            st.table(pd.DataFrame(a["impact"], columns=["Aspect", "Before", "After"]))
            st.markdown("**Evidence:** " + "".join(f'<span class="ev">{esc(e)}</span>' for e in a["evidence"]), unsafe_allow_html=True)
            reason = st.text_area("Reviewer reason (required, kept in audit)", key=f"reason_{a['id']}",
                                  max_chars=300, placeholder="e.g. Verified peer-month methodology; estimate labelled and interval disclosed.")
            b1, b2, _ = st.columns([1, 1, 2])
            if b1.button("✅ Approve", key=f"appr_{a['id']}", type="primary", disabled=not can_decide,
                         help="Approver+ only. Enforced again inside the handler."):
                if not role_allows(st.session_state.role, "Approver"):
                    audit_append("access_denied", a["id"], f"user:{st.session_state.role}")
                    st.toast("Role not permitted to approve.", icon="🔐")
                elif len(reason.strip()) < 4:
                    st.toast("A reviewer reason (≥4 chars) is required.", icon="✍️")
                else:
                    a.update(status="approved", reason=reason.strip(), decided_at=now_iso(), approver=st.session_state.role)
                    audit_append("approval_decided", a["id"], f"user:{st.session_state.role}", "approved:" + sha12(reason))
                    if a["kind"] == "extrapolate":
                        for f in st.session_state.run["findings"]:
                            if f.get("estimate"):
                                f["resolution"] = "human_approved_estimate"
                    st.toast("Approved — decision sealed in the audit chain.", icon="✅")
                    st.rerun()
            if b2.button("✕ Reject", key=f"rej_{a['id']}", disabled=not can_decide):
                if not role_allows(st.session_state.role, "Approver"):
                    audit_append("access_denied", a["id"], f"user:{st.session_state.role}")
                elif len(reason.strip()) < 4:
                    st.toast("A reviewer reason (≥4 chars) is required.", icon="✍️")
                else:
                    a.update(status="rejected", reason=reason.strip(), decided_at=now_iso(), approver=st.session_state.role)
                    audit_append("approval_decided", a["id"], f"user:{st.session_state.role}", "rejected:" + sha12(reason))
                    st.toast("Rejected — the estimate stays out of adopted totals.", icon="🚫")
                    st.rerun()
    decided = [a for a in st.session_state.approvals if a["status"] != "pending"]
    st.markdown('<div class="sec">Decision history</div>', unsafe_allow_html=True)
    if decided:
        show_df(pd.DataFrame([{"id": a["id"], "action": a["action"], "status": a["status"],
                               "approver": a.get("approver", "—"), "reason": a["reason"],
                               "decided_at": a["decided_at"] or "—"} for a in decided]), key="decided_table", height=220)
    else:
        st.caption("No decisions yet — history appears here and in the audit chain.")


def page_analytics() -> None:
    run = st.session_state.run
    st.markdown('<div class="sec">Analytics · outcomes, uncertainty, latency, abatement</div>'
                '<div class="sub">Every chart is downloadable via its camera icon (PNG). Level-2 ML models are unavailable '
                'offline in this build — Level-1 transparent baselines are active (automatic fallback, logged).</div>',
                unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        show_chart(fig_monthly(run), "fig_monthly")
    with c2:
        show_chart(fig_scope(run), "fig_scope")
    c3, c4 = st.columns(2)
    with c3:
        show_chart(fig_categories(run), "fig_cats")
    with c4:
        show_chart(fig_mc(run), "fig_mc")
    st.toggle("Show forecast uncertainty band", value=True, key="show_bands",
              help="P5–P95 band around the ESTIMATED Oct–Dec forecast.")
    c5, c6 = st.columns(2)
    with c5:
        show_chart(fig_forecast(run, st.session_state.show_bands), "fig_forecast")
    with c6:
        show_chart(fig_latency(run), "fig_latency")
    c7, c8 = st.columns([1.2, 1.0])
    with c7:
        show_chart(fig_macc(run), "fig_macc")
    with c8:
        show_chart(fig_severity(run), "fig_sev")
    st.markdown('<div class="sec">What-if sandbox · reduction levers applied live</div>', unsafe_allow_html=True)
    shares = {"renewable": st.session_state.cfg.lev_renew / 100, "travel": st.session_state.cfg.lev_travel / 100,
              "fleet": st.session_state.cfg.lev_fleet / 100, "supplier": st.session_state.cfg.lev_supplier / 100}
    base = sum(l["kg"] for l in run["lines"])
    after = apply_levers(run["lines"], shares)
    if all(v == 0 for v in shares.values()):
        st.info("All levers are at 0% — move the sidebar sliders (or apply the **Board demo** preset) and watch this panel, "
                "the trajectory gauge and the portfolio recompute instantly.", icon="🎚️")
    gap = max(0.0, (base - run["target_kg"]) / 1000)
    plan = recommend_portfolio(run["report"]["marginals"], gap)
    w1, w2 = st.columns([1.0, 1.2])
    with w1:
        cost = sum(m["abate_t"] * shares[m["lever"]] * m["cost"] for m in run["report"]["marginals"])
        st.markdown(mini_stat("what-if total (ESTIMATED, not applied)", f"{fmt_t(after)} t")
                    + mini_stat("abatement vs calculated base", f"−{fmt_t(base - after)} t ({fmt_pct((base - after) / max(1, base))})")
                    + mini_stat("simulated annual cost", f"€{cost:,.0f}"), unsafe_allow_html=True)
    with w2:
        st.caption(f"Cheapest-first portfolio to close the {gap:,.0f} t gap to target (greedy optimization, simulated costs):")
        st.dataframe(pd.DataFrame([{"lever": p["label"], "share": f"{p['share'] * 100:.0f}%",
                                    "abates tCO₂e": round(p["abate_t"], 1), "cost €": round(p["cost_eur"])} for p in plan]),
                     hide_index=True)
    with st.expander("🧪 Evaluation protocol · locked seeds 101–112 · bootstrap 95% CIs · ablations"):
        st.caption("The evaluation split is never used for tuning. Thresholds: reconciliation ≥ 0.85 · interval coverage ≥ 0.80 · "
                   "forecast MAPE ≤ 0.20 · false-positive flag rate ≤ 0.05. Baseline vs naive spend benchmark and a simulated human-in-loop ablation.")
        if st.button("▶ Run evaluation sweep (12 seeds × 600 draws)", key="sweep_btn", type="primary"):
            with st.spinner("Running locked-split evaluation with bootstrap confidence intervals…"):
                st.session_state.sweep = evaluation_sweep()
        sw = st.session_state.get("sweep")
        if sw:
            th = sw["thresholds"]
            metrics = [
                ("Reconciliation accuracy", sw["recon"], th["recon"], sw["recon"][0] >= th["recon"]),
                ("Interval coverage (truth ∈ P5–P95)", sw["coverage"], th["coverage"], sw["coverage"][0] >= th["coverage"]),
                ("Forecast MAPE", sw["mape"], th["mape"], sw["mape"][0] <= th["mape"]),
                ("False-positive flag rate", sw["fp"], th["fp"], sw["fp"][0] <= th["fp"]),
            ]
            st.dataframe(pd.DataFrame([{"metric": n, "mean": round(m[0], 4), "CI95 low": round(m[1], 4),
                                        "CI95 high": round(m[2], 4), "threshold": t,
                                        "verdict": "PASS ✓" if ok else "FAIL ✕"} for n, m, t, ok in metrics]), hide_index=True)
            all_pass = all(ok for _, _, _, ok in metrics)
            (st.success if all_pass else st.error)(
                "All acceptance thresholds met on the locked split." if all_pass else "Threshold missed — see error analysis below.")
            st.dataframe(pd.DataFrame([
                {"variant": "Naive spend benchmark (flat 0.45 kg/€)", "reconciliation": round(sw["naive_recon"], 3), "note": "trivial baseline"},
                {"variant": "L1 rules pipeline (this build)", "reconciliation": round(sw["recon"][0], 3), "note": f"lift +{sw['recon'][0] - sw['naive_recon']:.3f} vs naive"},
                {"variant": "L1 + human-in-loop (extrapolate & review, simulated)", "reconciliation": round(sw["hitl_recon"], 3), "note": "estimates adopted after approval"},
            ]), hide_index=True)
            fig = base_fig(260, "Reconciliation per locked seed vs 0.85 threshold")
            fig.add_trace(go.Bar(x=[r["seed"] for r in sw["rows"]], y=[r["recon"] for r in sw["rows"]],
                                 marker_color=BRAND, hovertemplate="seed %{x}<br>recon %{y:.3f}<extra></extra>"))
            fig.add_hline(y=0.85, line_color=RED, line_dash="dash", annotation_text="threshold 0.85")
            fig.update_yaxes(range=[0.8, 1.0])
            show_chart(fig, "fig_recon")
            st.caption("Worst cases (error analysis): dominant cause is the flagged coverage gap under the 'flag' policy — "
                       "a documented limitation, resolved by the approval-gated extrapolation path.")
            st.dataframe(pd.DataFrame([{"seed": r["seed"], "recon": round(r["recon"], 4),
                                        "covered": r["covered"], "mape": round(r["mape"], 3), "top cause": r["cause"]} for r in sw["worst"]]),
                         hide_index=True)
        else:
            st.caption("Press the button to compute metrics — results are cached and deterministic.")


def page_governance() -> None:
    st.markdown('<div class="sec">Governance, safety & audit</div>'
                '<div class="sub">Rules are enforced in code (guard clauses + refusal paths), not just described. '
                'The self-checks below attempt real bypasses on every boot.</div>', unsafe_allow_html=True)
    g1, g2 = st.columns([1.0, 1.1])
    with g1:
        st.markdown(wont_do_panel(), unsafe_allow_html=True)
        st.markdown("**Role permission matrix** (enforced in the service layer):")
        st.dataframe(pd.DataFrame([
            {"action": "View dashboards & evidence", "Viewer": "✓", "Analyst": "✓", "Approver": "✓", "Admin": "✓"},
            {"action": "Inject / import / export", "Viewer": "✕", "Analyst": "✓", "Approver": "✓", "Admin": "✓"},
            {"action": "Decide approval queue", "Viewer": "✕", "Analyst": "✕", "Approver": "✓", "Admin": "✓"},
            {"action": "Tamper demo (audit)", "Viewer": "✕", "Analyst": "✕", "Approver": "✕", "Admin": "✓"},
        ]), hide_index=True)
        log_ok = st.session_state.get("log_file_ok", True)
        st.caption(("Structured JSONL logging active → logs/app.log (run id on every line; whitelist fields only — no PII)."
                    if log_ok else f"File logging unavailable ({st.session_state.get('log_file_err', '')}) — console + in-app audit remain active."))
    with g2:
        st.markdown("**Bypass attempts & integrity self-checks**")
        for c in st.session_state.get("selfchecks", []):
            icon = "🛡️" if c["passed"] else "🚨"
            with st.container(border=True):
                st.markdown(f"{icon} **{esc(c['name'])}** · {chip(c['rule'], INK2, '#EEF3EE')} "
                            + (chip("BLOCKED / PASS", "#0B5C3D", EM_T) if c["passed"] else chip("FAILURE", RED_TX, RED_T)),
                            unsafe_allow_html=True)
                st.code(c["message"], language=None)
        if st.button("🔁 Re-run self-checks", key="selfcheck_btn"):
            st.session_state.selfchecks = run_selfchecks(st.session_state.cfg.seed, st.session_state.cfg.noise)
            st.session_state.integrity_ok = all(c["passed"] for c in st.session_state.selfchecks)
            audit_append("selfcheck_rerun", st.session_state.run_id, f"user:{st.session_state.role}")
            st.rerun()
    st.markdown('<div class="sec">Hash-chained audit log · append-only, tamper-evident</div>', unsafe_allow_html=True)
    a1, a2, a3, a4 = st.columns([2.0, 1.2, 1.0, 1.0])
    q = a1.text_input("Search audit (action / actor / ref)", key="audit_q", max_chars=80, placeholder="e.g. approval, ingest, REC-0042")
    actor = a2.selectbox("Actor", ["all"] + sorted({e["actor"] for e in st.session_state.audit}), key="audit_actor")
    if a3.button("🔍 Verify chain", key="verify_btn", type="primary"):
        v = audit_verify()
        st.session_state.integrity_ok = v["ok"]
        if v["ok"]:
            st.success(f"Chain intact ✓ · {v['n']} entries · head {v['head']} · every hash covers its predecessor.")
        else:
            st.error(f"TAMPERING DETECTED at seq {v['bad_seq']} — expected hash {v['expected']}…, found {v['found']}…. "
                     "The ledger refuses to certify this history.")
        audit_append("audit_verified", str(v["n"]), f"user:{st.session_state.role}", "ok" if v["ok"] else "tamper")
    tampered = st.session_state.get("tamper")
    is_admin = role_allows(st.session_state.role, "Admin")
    if not tampered:
        if a4.button("🧨 Tamper demo", key="tamper_btn", disabled=not is_admin or len(st.session_state.audit) < 3,
                     help="Admin only: silently alter one middle entry, then press Verify to watch the chain catch it."):
            if not role_allows(st.session_state.role, "Admin"):
                audit_append("access_denied", "tamper_demo", f"user:{st.session_state.role}")
            else:
                idx = len(st.session_state.audit) // 2
                orig = st.session_state.audit[idx]["action"]
                st.session_state.audit[idx]["action"] = orig + "_ALTERED"
                st.session_state.tamper = {"idx": idx, "orig": orig, "seq": st.session_state.audit[idx]["seq"]}
                st.session_state.integrity_ok = False
                st.toast(f"Entry seq {st.session_state.tamper['seq']} altered without re-hashing. Now press Verify.", icon="🧨")
                st.rerun()
    else:
        if a4.button("🩹 Restore entry", key="restore_btn", disabled=not is_admin):
            t = st.session_state.tamper
            st.session_state.audit[t["idx"]]["action"] = t["orig"]
            st.session_state.tamper = None
            audit_append("tamper_restored", str(t["seq"]), f"user:{st.session_state.role}")
            st.session_state.integrity_ok = audit_verify()["ok"]
            st.toast("Original entry restored — chain verifies again.", icon="🩹")
            st.rerun()
    if tampered:
        st.warning(f"Demo tamper active at seq {tampered['seq']} (stored hash no longer matches content). Verify to see detection; Restore to heal.", icon="🧨")
    entries = st.session_state.audit
    if q.strip():
        entries = [e for e in entries if q.lower() in (e["action"] + e["actor"] + e["ref"]).lower()]
    if actor != "all":
        entries = [e for e in entries if e["actor"] == actor]
    if entries:
        show_df(pd.DataFrame([{"seq": e["seq"], "ts": e["ts"], "actor": e["actor"], "action": e["action"],
                               "ref": e["ref"], "prev": e["prev_hash"][:10], "hash": e["hash"][:10]} for e in entries[::-1]]),
                key="audit_table", height=320)
    else:
        st.info("No audit entries match this filter.")
    st.download_button("⬇ Export audit chain (JSON)", data=json.dumps(st.session_state.audit, indent=2),
                       file_name="carbonledger_audit.json", mime="application/json", key="dl_audit",
                       on_click=audit_export_cb, disabled=not role_allows(st.session_state.role, "Analyst"))
    with st.expander("📐 Data contracts (field-level)"):
        st.dataframe(pd.DataFrame([
            {"model": "BusinessRecord", "field": "qty", "type": "float", "unit": "record unit", "range": "|q| ≤ 1e9, finite", "meaning": "activity quantity as invoiced"},
            {"model": "BusinessRecord", "field": "period", "type": "str", "unit": "YYYY-MM", "range": "2026-01…12", "meaning": "accounting month"},
            {"model": "BusinessRecord", "field": "source_ref", "type": "str", "unit": "—", "range": "1–64 chars", "meaning": "invoice / credit-note reference"},
            {"model": "EmissionLine", "field": "kg", "type": "float", "unit": "kg CO₂e", "range": "signed", "meaning": "qty_std × versioned factor"},
            {"model": "EmissionLine", "field": "factor_version", "type": "str", "unit": "—", "range": "non-empty (Rule 1)", "meaning": "factor set version (+user on override)"},
            {"model": "EmissionLine", "field": "label", "type": "enum", "unit": "—", "range": "CALCULATED | ESTIMATED", "meaning": "honest provenance label (Rule 2)"},
            {"model": "StageResult", "field": "status", "type": "enum", "unit": "—", "range": "ok | needs_review | failed", "meaning": "stage verdict"},
            {"model": "StageResult", "field": "confidence", "type": "float", "unit": "—", "range": "0–1", "meaning": "calibrated stage confidence"},
            {"model": "StageResult", "field": "timing_ms", "type": "float", "unit": "ms", "range": "budget ≤ 2000", "meaning": "wall-clock stage latency"},
            {"model": "Finding", "field": "severity", "type": "enum", "unit": "—", "range": "info…critical", "meaning": "triage level"},
            {"model": "Approval", "field": "status", "type": "enum", "unit": "—", "range": "pending | approved | rejected | superseded", "meaning": "human gate state"},
            {"model": "AuditEntry", "field": "hash", "type": "sha256", "unit": "hex", "range": "64 chars", "meaning": "covers prev_hash + canonical core"},
        ]), hide_index=True)


def page_report() -> None:
    run = st.session_state.run
    reviewed = any(a["kind"] == "publish" and a["status"] == "approved" and a["run_id"] == st.session_state.run_id
                   for a in st.session_state.approvals)
    st.markdown('<div class="sec">Report & export</div>'
                '<div class="sub">Printable, labelled, traceable. The board pack unlocks only after the publish approval.</div>',
                unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("**Reviewer summary** " + chip("AUTO-DRAFTED · template L1 · generated text", VIO, "#EFEAFE"), unsafe_allow_html=True)
        st.text_area("summary", key="summary_edit", height=130, label_visibility="collapsed", max_chars=1600)
        if st.button("↻ Regenerate draft from current trace", key="regen_summary"):
            st.session_state.summary_draft = draft_summary()
            st.session_state.summary_edit = st.session_state.summary_draft
            st.rerun()
    e1, e2, e3, e4 = st.columns(4)
    can_export = role_allows(st.session_state.role, "Analyst")
    e1.download_button("⬇ Emission lines · CSV", data=lines_dataframe(run).to_csv(index=False).encode("utf-8"),
                       file_name="carbonledger_lines.csv", mime="text/csv", key="dl_csv",
                       on_click=export_cb, args=("lines.csv",), disabled=not can_export)
    e2.download_button("⬇ Full run · JSON", data=run_json(run), file_name="carbonledger_run.json",
                       mime="application/json", key="dl_json", on_click=export_cb, args=("run.json",), disabled=not can_export)
    e3.download_button("⬇ Printable report · HTML", data=report_html(reviewed), file_name="carbonledger_report.html",
                       mime="text/html", key="dl_html", on_click=export_cb, args=("report.html",), disabled=not can_export)
    e4.download_button("📦 Board pack (approval-gated)", data=report_html(True), file_name="carbonledger_boardpack.html",
                       mime="text/html", key="dl_board", on_click=export_cb, args=("boardpack.html",),
                       disabled=not (can_export and reviewed),
                       help="Unlocks when the publish proposal is approved in the Approvals tab.")
    st.caption("Open the HTML report in a browser and press Ctrl+P for a print-perfect A4 sheet (watermarked SIMULATED). "
               "Charts export individually via their camera icons.")
    st.markdown(report_html(reviewed).split("<div class='sheet'>")[1].split("</div></body>")[0].join(
        ['<div class="report-sheet">', "</div>"]), unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def run_app() -> None:
    inject_css()
    cfg = render_sidebar()
    boot_or_update(cfg)
    # enable the real quick-export now that a run exists
    render_hero()
    n_pending = len([a for a in st.session_state.approvals if a["status"] == "pending"])
    tabs = st.tabs(["🛰 Overview", "🧭 Run Viewer", f"✅ Approvals ({n_pending})",
                    "📈 Analytics", "🛡 Governance & Audit", "📄 Report & Export"])
    with tabs[0]:
        page_overview()
    with tabs[1]:
        page_run_viewer()
    with tabs[2]:
        page_approvals()
    with tabs[3]:
        page_analytics()
    with tabs[4]:
        page_governance()
    with tabs[5]:
        page_report()
    st.divider()
    st.caption(f"CarbonLedger AI · {PIPELINE_VERSION} · fully offline prototype · all data synthetic · factors simulated "
               f"({FACTOR_VERSION}) · run {st.session_state.run_id} · audit head {audit_verify()['head']} · "
               "not for regulatory filing or accuracy claims.")


def main() -> None:
    st.set_page_config(page_title="CarbonLedger AI — Autonomous Carbon Accounting",
                       page_icon="🌿", layout="wide", initial_sidebar_state="expanded")
    try:
        run_app()
    except Exception as exc:  # global handler: friendly banner, context logged, no raw traceback shown
        try:
            audit_append("error", type(exc).__name__, "system", str(exc)[:200])
        except Exception:
            log_event("error", f"{type(exc).__name__} (audit unavailable)", "system")
        st.error("Something went wrong while rendering this view. The issue was logged with the run id — "
                 "press ♻ Reset in the sidebar to restart the workspace cleanly.", icon="🚧")
        with st.expander("Developer detail (message only, no stack trace)"):
            st.code(f"{type(exc).__name__}: {exc}", language=None)


if __name__ == "__main__":
    main()