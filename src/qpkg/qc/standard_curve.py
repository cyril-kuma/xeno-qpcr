"""The package's own standard-curve fit: OLS of Cq on log10(quantity), with confidence intervals (design 4.3).

One fit per plate x target over the amplified standard wells; internal-control targets are not fitted. Wells are
never dropped as outliers. A curve is judged on its point estimates. `qc.curve_fit.judge_by: confidence_interval`
judges slope and efficiency on their intervals instead: a limit fails only when the whole interval lies outside
it. R2 has no interval and is always the point estimate. Vendor statistics are never an input here.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from ..model.coverage import CHECK_NEEDS
from ..model.registry import register_check
from ..model.tables import FLOAT_DECIMALS, columns_of
from .controls import NO_WELLS
from .evaluation import Context, Finding, Well
from .rows import analyte_pairs, findings, limits
from .student_t import critical_value

CHECK_ID = "curve_fit"
_ROLE = CHECK_NEEDS[CHECK_ID][0]


def _line(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float | None]:
    """slope, intercept and R2 of the least-squares line; R2 is None when every Cq is the same."""
    dx, dy = x - x.mean(), y - y.mean()
    sxx, sxy, syy = float(dx @ dx), float(dx @ dy), float(dy @ dy)
    slope = sxy / sxx
    return slope, float(y.mean() - slope * x.mean()), (sxy * sxy / (sxx * syy) if syy else None)


def efficiency_pct(slope: float) -> float | None:
    """(10^(-1/slope) - 1) * 100; None where a slope of zero, or next to it, gives no finite number."""
    try:
        return (10.0 ** (-1 / slope) - 1) * 100
    except (ZeroDivisionError, OverflowError):
        return None


def fit(quantity: np.ndarray, cq: np.ndarray, confidence_level: float | None = None) -> dict[str, Any] | None:
    """The fit of one curve, or None without two quantities and one residual degree of freedom."""
    x, y = np.log10(np.asarray(quantity, float)), np.asarray(cq, float)
    n = len(x)
    if n - 2 < 1 or len(np.unique(x)) < 2:
        return None
    slope, intercept, r2 = _line(x, y)
    residual = y - (slope * x + intercept)
    variance = float(residual @ residual) / (n - 2)
    sxx = float((x - x.mean()) @ (x - x.mean()))
    out = {"n_points": n, "n_levels": len(np.unique(x)), "slope": slope, "intercept": intercept, "r2": r2,
           "efficiency_pct": efficiency_pct(slope), "slope_se": math.sqrt(variance / sxx),
           "intercept_se": math.sqrt(variance * (1 / n + float(x.mean()) ** 2 / sxx)),
           "residual_sd": math.sqrt(variance), "max_abs_residual": float(np.abs(residual).max())}
    kept = [np.arange(n) != i for i in range(n)]
    others = [_line(x[keep], y[keep])[2] for keep in kept if len(np.unique(x[keep])) >= 2]
    out["leave_one_out_r2_min"] = min((r for r in others if r is not None), default=None)
    if confidence_level is None:
        return out
    t = critical_value(confidence_level, n - 2)
    out["confidence_level"] = confidence_level
    for name in ("slope", "intercept"):
        half = t * out[f"{name}_se"]
        out[f"{name}_ci_low"], out[f"{name}_ci_high"] = out[name] - half, out[name] + half
    # efficiency rises with a negative slope; an interval that reaches zero has no bounded efficiency
    if out["slope_ci_high"] < 0:
        out["efficiency_ci_low"] = efficiency_pct(out["slope_ci_low"])
        out["efficiency_ci_high"] = efficiency_pct(out["slope_ci_high"])
    return out


def standard_wells(ctx: Context, plate_id: str, target_id: str) -> tuple[list[Well], list[str]]:
    """The counting standard wells of a pair, and the omitted ones by name."""
    return ctx.of_role(plate_id, target_id, _ROLE)


def used_wells(wells: list[Well]) -> list[Well]:
    return [w for w in wells if w.amplified and w.quantity is not None]


def fit_pair(ctx: Context, plate_id: str, target_id: str) -> dict[str, Any] | None:
    """The fit of one plate x target on the declared quantities."""
    wells = standard_wells(ctx, plate_id, target_id)[0]
    used = used_wells(wells)
    level = ctx.rules["qc"].get(CHECK_ID, {}).get("confidence_level")
    found = fit(np.array([w.quantity for w in used], float), np.array([float(w.cq) for w in used], float), level)
    return None if found is None else {"plate_id": plate_id, "target_id": target_id, "n_wells": len(wells), **found}


def fit_curves(ctx: Context) -> pd.DataFrame:
    """`curve_fits`: one row per plate x target whose standards can be fitted."""
    rows = [fit_pair(ctx, plate, target) for plate, target in analyte_pairs(ctx)]
    return pd.DataFrame([r for r in rows if r], columns=columns_of("curve_fit"), dtype=object)


def _outside(found: dict[str, Any], name: str, bounds: list[float], by_interval: bool) -> bool:
    low, high = bounds
    if not by_interval:
        return found[name] is None or not low <= found[name] <= high
    stem = name.removesuffix("_pct")
    ci_low, ci_high = found.get(f"{stem}_ci_low"), found.get(f"{stem}_ci_high")
    return ci_low is None or ci_high is None or ci_high < low or ci_low > high


def failures(found: dict[str, Any], limit: dict[str, Any]) -> list[str]:
    """The reason codes of one fit against its effective limits."""
    by_interval = limit.get("judge_by") == "confidence_interval"
    codes = []
    if found["r2"] is None or found["r2"] < limit["r2_min"]:
        codes.append("FAIL_curve_r2")
    if _outside(found, "slope", limit["slope_range"], by_interval):
        codes.append("FAIL_curve_slope")
    if _outside(found, "efficiency_pct", limit["efficiency_pct_range"], by_interval):
        codes.append("FAIL_curve_efficiency")
    return codes


def _recorded(found: dict[str, Any]) -> dict[str, Any]:
    return {k: (round(v, FLOAT_DECIMALS) if isinstance(v, float) else v) for k, v in found.items()
            if k not in ("plate_id", "target_id")}


def evaluate_curve_fit(ctx: Context, check_id: str, plate: str, target_id: str) -> list[Finding]:
    """The `curve_fit` finding of one plate x target; none for an internal control."""
    if ctx.is_internal(target_id):
        return []
    limit = limits(ctx, target_id, check_id)
    wells, excluded = standard_wells(ctx, plate, target_id)
    found = fit_pair(ctx, plate, target_id)
    at = {"expected": limit, "excluded": excluded, "role": _ROLE}
    if found is None:
        reason = "NOT_EVALUABLE_curve" if wells else NO_WELLS
        return findings(ctx, check_id, "not_evaluable", wells, reason_code=reason, **at)
    if found["n_levels"] < limit["min_levels"]:
        status, codes = "not_evaluable", ["NOT_EVALUABLE_curve"]
    else:
        codes = failures(found, limit)
        status = "fail" if codes else "pass"
    return findings(ctx, check_id, status, wells, reason_code="|".join(codes), observed=_recorded(found), **at)


register_check(CHECK_ID, "plate_target", evaluate_curve_fit)
