"""Canonical Historical 60-Minute Forward Outcome Evaluator & Timestamp Alignment Engine.

Strict Guarantees:
1. All comparisons normalize datetimes to UTC (naive -> UTC, offset-aware -> astimezone(UTC)).
2. Candle Open vs Close Alignment:
   - Exchange klines use candle `open_time`; a closed `N`-minute bar is finalized at
     `close_time = open_time + timedelta(minutes=N)`.
   - Unclosed bars (`close_time > now_utc`) are NEVER treated as finalized historical observations
     or forward outcomes.
   - `HIST_RECONSTRUCTED` rows preserve original stored timestamps for backward provenance while
     resolving the true effective evaluation instant (`T_eff = candle_close_time`) whenever legacy
     rows stored `candle_open_time` alongside `candle_close` price.
3. Zero Look-Ahead Bias:
   - Only market snapshots strictly AFTER `T_eff` (`ts > T_eff`) and closed candles opening AT OR
     AFTER `T_eff` (`open_ts >= T_eff`) enter forward horizon and MFE/MAE calculations.
4. No Synthetic Precision / No Fabrication:
   - 15m reconstructed historical observations NEVER fabricate `outcome_5m_pct`; it remains NULL.
   - Full 60-minute coverage requires either dense snapshot coverage up to >= 55m with a valid
     endpoint near +60m, OR continuous consecutive closed 15m candles (at least 4 bars covering
     >= 60m with zero interior missing-candle gaps).
   - `outcome_evaluated = True` is ONLY set when `outcome_60m_pct` is genuinely computed.
5. Idempotent Transactional Backfill + Dry-Run Support:
   - Safely evaluates newly matured records, repairs incomplete/corrupted flags (e.g.
     `outcome_evaluated=True` with `outcome_60m_pct=None` or polluted `outcome_5m_pct` on 15m
     reconstructed bars), and preserves valid existing outcomes unless `force_repair=True`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.models.models import CandleHistory, MarketFeatureObservation, MarketSnapshot
from app.schemas.schemas import DataStatus, HistoricalBackfillItem, HistoricalBackfillResponse

logger = get_logger(__name__)

CANDLE_INTERVAL_MINUTES = 15
MIN_YEAR = 2015
MAX_YEAR = 2100


def normalize_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize naive or local/offset-aware datetime strictly to UTC; return None if invalid."""
    if dt is None or not isinstance(dt, datetime):
        return None
    try:
        utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None
    if utc_dt.year < MIN_YEAR or utc_dt.year > MAX_YEAR:
        return None
    return utc_dt


def _finite(val: Any) -> bool:
    return val is not None and isinstance(val, (int, float)) and math.isfinite(float(val))


def compute_directional_return_pct(
    entry_price: float,
    future_price: float,
    direction: str = "LONG",
) -> float:
    """Raw directional percentage move (strictly separate from fee/slippage execution costs)."""
    if entry_price <= 0 or future_price <= 0:
        raise ValueError("Prices must be positive for return computation.")
    d = (direction or "LONG").upper()
    if d == "SHORT":
        return ((entry_price - future_price) / entry_price) * 100.0
    return ((future_price - entry_price) / entry_price) * 100.0


def deduplicate_candles_by_open_ts(
    raw_candles: Sequence[Dict[str, Any]],
    *,
    interval_minutes: int = CANDLE_INTERVAL_MINUTES,
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Deduplicate, sort ascending by UTC open_time, and exclude unclosed bars (close_ts > now_utc)."""
    ref_now = normalize_utc(now_utc) or datetime.now(timezone.utc)
    by_open: Dict[datetime, Dict[str, Any]] = {}
    delta = timedelta(minutes=interval_minutes)

    for c in raw_candles or []:
        open_ts = normalize_utc(c.get("timestamp")) or normalize_utc(c.get("open_ts"))
        close_px = c.get("close")
        if open_ts is None or not _finite(close_px) or float(close_px) <= 0:
            continue
        close_ts = normalize_utc(c.get("close_timestamp")) or normalize_utc(c.get("close_ts")) or (open_ts + delta)
        # Strict no-future-bar guard: never use still-open candle as closed truth
        if close_ts > ref_now:
            continue

        ex = str(c.get("exchange") or "unknown").lower()
        existing = by_open.get(open_ts)
        # Prefer binance primary exchange when multiple exchanges report same bar open_time
        if existing is not None and existing.get("exchange") == "binance" and ex != "binance":
            continue

        cl = float(close_px)
        op = float(c["open"]) if _finite(c.get("open")) and float(c["open"]) > 0 else cl
        hi = float(c["high"]) if _finite(c.get("high")) and float(c["high"]) > 0 else max(op, cl)
        lo = float(c["low"]) if _finite(c.get("low")) and float(c["low"]) > 0 else min(op, cl)
        by_open[open_ts] = {
            "open_ts": open_ts,
            "close_ts": close_ts,
            "open": op,
            "high": max(hi, op, cl),
            "low": min(lo, op, cl),
            "close": cl,
            "volume": float(c.get("volume") or 0.0),
            "exchange": ex,
        }

    return [by_open[k] for k in sorted(by_open.keys())]


def resolve_effective_signal_time(
    *,
    stored_ts: Optional[datetime],
    origin: str,
    entry_price: float,
    candle_open_timestamp: Optional[datetime] = None,
    candles_15m: Sequence[Dict[str, Any]] = (),
    now_utc: Optional[datetime] = None,
) -> Tuple[Optional[datetime], Optional[datetime], str]:
    """Resolve true chronological evaluation instant T_eff (UTC) without mutating DB timestamp.

    For `LIVE_COLLECTOR`: `T_eff = stored_ts`.
    For `HIST_RECONSTRUCTED`:
      - If `candle_open_timestamp` is explicitly recorded -> `stored_ts` is already `candle_close_ts`.
      - For legacy 15m reconstructed bars that stored `timestamp = candle_open_ts` alongside
        `price = candle_close`, verify against `candles_15m` and resolve `T_eff = obs_ts + 15m`
        so forward outcomes strictly evaluate AFTER the bar closed!
    """
    ref_now = normalize_utc(now_utc) or datetime.now(timezone.utc)
    obs_utc = normalize_utc(stored_ts)
    if obs_utc is None or obs_utc > ref_now + timedelta(seconds=60):
        return None, None, "Timestamp missing, out-of-range, or in future"

    c_open_utc = normalize_utc(candle_open_timestamp)
    if c_open_utc is not None:
        return obs_utc, c_open_utc, "close_aligned_explicit"

    if origin == "HIST_RECONSTRUCTED":
        delta = timedelta(minutes=CANDLE_INTERVAL_MINUTES)
        # Check if obs_utc matches a candle whose close happened at obs_utc + 15m (legacy open_time convention)
        by_open = {c["open_ts"]: c for c in candles_15m}
        c_curr = by_open.get(obs_utc)
        c_prev = by_open.get(obs_utc - delta)

        if c_curr is not None and entry_price > 0:
            diff_curr = abs(c_curr["close"] - entry_price) / entry_price
            diff_prev = (
                abs(c_prev["close"] - entry_price) / entry_price
                if c_prev is not None
                else 999.0
            )
            within_curr_hl = c_curr["low"] * 0.998 <= entry_price <= c_curr["high"] * 1.002
            # If current bar [obs_utc, obs_utc+15m) matches entry close closer than prev bar (or is an
            # in-progress capture whose high/low bracketed entry), obs_utc is the candle OPEN time.
            if (diff_curr < 0.0008 and diff_curr <= diff_prev) or (within_curr_hl and diff_curr < diff_prev and diff_prev > 0.0005):
                return obs_utc + delta, obs_utc, "legacy_open_ts_shifted_to_close"
        elif candles_15m and entry_price > 0:
            # Handle offline / unclosed-bar-era legacy rows on 15m boundary: only shift if c_prev doesn't match
            if c_prev is None and obs_utc.minute % CANDLE_INTERVAL_MINUTES == 0 and obs_utc.second == 0:
                return obs_utc + delta, obs_utc, "legacy_15m_open_assumed_close"

    return obs_utc, None, "direct_signal_timestamp"


@dataclass
class OutcomeEvaluationResult:
    outcome_5m_pct: Optional[float]
    outcome_15m_pct: Optional[float]
    outcome_30m_pct: Optional[float]
    outcome_60m_pct: Optional[float]
    mfe_pct: Optional[float]
    mae_pct: Optional[float]
    time_to_favorable_min: Optional[float]
    time_to_adverse_min: Optional[float]
    outcome_evaluated: bool
    eval_status: str  # EVALUATED, PENDING_FORWARD_DATA, INSUFFICIENT_CANDLE_COVERAGE, INVALID_TIMESTAMP, INVALID_ENTRY_PRICE
    outcome_source: Optional[str]
    diagnostic: str
    effective_eval_ts: Optional[datetime] = None
    earliest_forward_ts: Optional[datetime] = None
    latest_forward_ts: Optional[datetime] = None
    forward_candles_count: int = 0


def evaluate_observation_forward_outcome(
    *,
    stored_ts: Optional[datetime],
    entry_price: Optional[float],
    origin: str,
    direction: str = "LONG",
    candle_open_timestamp: Optional[datetime] = None,
    candles_15m: Sequence[Dict[str, Any]] = (),
    snapshots: Sequence[Tuple[datetime, float]] = (),
    now_utc: Optional[datetime] = None,
) -> OutcomeEvaluationResult:
    """Strictly causal evaluator over [T_eff, T_eff + 60m] using snapshots and/or closed 15m candles."""
    ref_now = normalize_utc(now_utc) or datetime.now(timezone.utc)
    if not _finite(entry_price) or float(entry_price) <= 0:
        return OutcomeEvaluationResult(
            outcome_5m_pct=None,
            outcome_15m_pct=None,
            outcome_30m_pct=None,
            outcome_60m_pct=None,
            mfe_pct=None,
            mae_pct=None,
            time_to_favorable_min=None,
            time_to_adverse_min=None,
            outcome_evaluated=False,
            eval_status="INVALID_ENTRY_PRICE",
            outcome_source=None,
            diagnostic=f"Entry price unavailable or non-positive ({entry_price}).",
        )
    px0 = float(entry_price)
    clean_candles = deduplicate_candles_by_open_ts(candles_15m, now_utc=ref_now)
    t_eff, _, ts_mode = resolve_effective_signal_time(
        stored_ts=stored_ts,
        origin=origin,
        entry_price=px0,
        candle_open_timestamp=candle_open_timestamp,
        candles_15m=clean_candles,
        now_utc=ref_now,
    )
    if t_eff is None:
        return OutcomeEvaluationResult(
            outcome_5m_pct=None,
            outcome_15m_pct=None,
            outcome_30m_pct=None,
            outcome_60m_pct=None,
            mfe_pct=None,
            mae_pct=None,
            time_to_favorable_min=None,
            time_to_adverse_min=None,
            outcome_evaluated=False,
            eval_status="INVALID_TIMESTAMP",
            outcome_source=None,
            diagnostic=f"Invalid or future observation timestamp ({stored_ts}).",
        )

    is_hist_15m = origin == "HIST_RECONSTRUCTED"
    elapsed_min = (ref_now - t_eff).total_seconds() / 60.0
    if elapsed_min < 60.0:
        ready_at = t_eff + timedelta(minutes=60)
        return OutcomeEvaluationResult(
            outcome_5m_pct=None,
            outcome_15m_pct=None,
            outcome_30m_pct=None,
            outcome_60m_pct=None,
            mfe_pct=None,
            mae_pct=None,
            time_to_favorable_min=None,
            time_to_adverse_min=None,
            outcome_evaluated=False,
            eval_status="PENDING_FORWARD_DATA",
            outcome_source=None,
            diagnostic=(
                f"Awaiting 60m forward close after {t_eff.strftime('%Y-%m-%dT%H:%M:%SZ')} "
                f"({elapsed_min:.1f}m / 60.0m elapsed; ready >= {ready_at.strftime('%H:%M:%SZ')})."
            ),
            effective_eval_ts=t_eff,
        )

    # Filter strictly causal snapshots: T_eff < ts <= T_eff + 66m
    snaps_clean: List[Tuple[datetime, float]] = []
    t_max_window = t_eff + timedelta(minutes=75)
    for raw_ts, raw_px in snapshots or ():
        s_ts = normalize_utc(raw_ts)
        if s_ts is None or not _finite(raw_px) or float(raw_px) <= 0:
            continue
        if t_eff < s_ts <= t_max_window:
            snaps_clean.append((s_ts, float(raw_px)))
    snaps_clean.sort(key=lambda x: x[0])

    # Deduplicate same-second multi-exchange snapshots by averaging price at identical timestamp bucket
    dedup_snaps: List[Tuple[datetime, float]] = []
    for s_ts, s_px in snaps_clean:
        if dedup_snaps and abs((s_ts - dedup_snaps[-1][0]).total_seconds()) < 2.0:
            prev_ts, prev_px = dedup_snaps[-1]
            dedup_snaps[-1] = (prev_ts, (prev_px + s_px) / 2.0)
        else:
            dedup_snaps.append((s_ts, s_px))

    # Filter strictly forward closed 15m candles opening at or after T_eff (open_ts >= T_eff)
    fwd_candles = [
        c
        for c in clean_candles
        if c["open_ts"] >= t_eff and c["close_ts"] <= t_eff + timedelta(minutes=75)
    ]

    # Check continuous candle sequence covering 60m (>= 4 sequential bars with max open gap == 15m)
    continuous_candles = False
    missing_gaps: List[str] = []
    if len(fwd_candles) >= 4:
        # Check the first 4 candles from first open
        first_open = fwd_candles[0]["open_ts"]
        expected_step = timedelta(minutes=CANDLE_INTERVAL_MINUTES)
        # Allow start slack only within 15m (e.g., if signal happened at 12:42:10, first_open=12:45:00)
        start_delay_min = (first_open - t_eff).total_seconds() / 60.0
        covered_to_min = (fwd_candles[-1]["close_ts"] - t_eff).total_seconds() / 60.0
        for a, b in zip(fwd_candles, fwd_candles[1:]):
            gap_min = (b["open_ts"] - a["open_ts"]).total_seconds() / 60.0
            if gap_min > CANDLE_INTERVAL_MINUTES + 0.5:
                missing_gaps.append(
                    f"{(a['open_ts'] + expected_step).strftime('%H:%MZ')}..{b['open_ts'].strftime('%H:%MZ')}"
                )
        # Verify at least 4 contiguous closed bars before hitting any large gap and endpoint >= +55m
        contiguous_run: List[Dict[str, Any]] = [fwd_candles[0]]
        for c in fwd_candles[1:]:
            if abs(((c["open_ts"] - contiguous_run[-1]["open_ts"]).total_seconds() / 60.0) - CANDLE_INTERVAL_MINUTES) <= 0.5:
                contiguous_run.append(c)
            else:
                break
        if (
            start_delay_min <= 15.0
            and len(contiguous_run) >= 4
            and (contiguous_run[-1]["close_ts"] - t_eff).total_seconds() / 60.0 >= 55.0
            and covered_to_min >= 58.0
        ):
            continuous_candles = True
            fwd_candles = contiguous_run

    # Snapshot horizon lookup helper
    def _snap_at(target_min: int, max_slack_sec: int = 240) -> Optional[Tuple[datetime, float]]:
        target = t_eff + timedelta(minutes=target_min)
        # Strictly within T_eff..target+slack; prefer earliest tick >= target when within +slack
        ge_cands = [s for s in dedup_snaps if target <= s[0] <= target + timedelta(seconds=max_slack_sec)]
        if ge_cands:
            return ge_cands[0]
        near_cands = [s for s in dedup_snaps if abs((s[0] - target).total_seconds()) <= max_slack_sec]
        if near_cands:
            return min(near_cands, key=lambda s: abs((s[0] - target).total_seconds()))
        return None

    # Candle horizon lookup helper (using candle close_ts relative to T_eff)
    def _candle_at(target_min: int) -> Optional[Dict[str, Any]]:
        if not fwd_candles:
            return None
        target = t_eff + timedelta(minutes=target_min)
        # Prefer first candle whose close_ts >= target - 5m and <= target + 15m (closest to target)
        cands = [
            c
            for c in fwd_candles
            if -300.0 <= (c["close_ts"] - target).total_seconds() <= 900.0
        ]
        if not cands:
            return None
        # Exact match first, then earliest close >= target, then closest overall
        exact = [c for c in cands if abs((c["close_ts"] - target).total_seconds()) <= 60.0]
        if exact:
            return exact[0]
        after = [c for c in cands if c["close_ts"] >= target]
        if after:
            return after[0]
        return min(cands, key=lambda c: abs((c["close_ts"] - target).total_seconds()))

    # Determine whether 60-minute horizon is genuinely covered by snapshots, candles, or combined
    snap_60 = None if is_hist_15m else _snap_at(60, max_slack_sec=240)
    dense_snaps_ok = False
    if not is_hist_15m and len(dedup_snaps) >= 6:
        first_s_min = (dedup_snaps[0][0] - t_eff).total_seconds() / 60.0
        last_s_min = (dedup_snaps[-1][0] - t_eff).total_seconds() / 60.0
        if first_s_min <= 15.0 and last_s_min >= 56.0 and snap_60 is not None:
            dense_snaps_ok = True

    c_60 = _candle_at(60) if continuous_candles else None

    if not dense_snaps_ok and c_60 is None:
        reasons: List[str] = []
        if not dedup_snaps and not clean_candles:
            reasons.append("No forward market snapshots or closed 15m candles recorded after T_eff.")
        else:
            if not is_hist_15m and len(dedup_snaps) > 0:
                last_sm = (dedup_snaps[-1][0] - t_eff).total_seconds() / 60.0
                if snap_60 is None:
                    reasons.append(
                        f"Snapshot gap around +60m (have {len(dedup_snaps)} snaps covering up to +{last_sm:.1f}m, none within +-4m of +60m)"
                    )
            if missing_gaps:
                reasons.append(f"Missing 15m candle interval(s): {', '.join(missing_gaps)}")
            elif len(fwd_candles) < 4:
                reasons.append(
                    f"Insufficient closed 15m candles after {t_eff.strftime('%H:%M:%SZ')} "
                    f"(found {len(fwd_candles)}/4 continuous closed bars covering >=60m)"
                )
        if not reasons:
            reasons.append("Insufficient continuous 60m forward candle/snapshot coverage.")
        return OutcomeEvaluationResult(
            outcome_5m_pct=None,
            outcome_15m_pct=None,
            outcome_30m_pct=None,
            outcome_60m_pct=None,
            mfe_pct=None,
            mae_pct=None,
            time_to_favorable_min=None,
            time_to_adverse_min=None,
            outcome_evaluated=False,
            eval_status="INSUFFICIENT_CANDLE_COVERAGE",
            outcome_source=None,
            diagnostic="; ".join(reasons),
            effective_eval_ts=t_eff,
            earliest_forward_ts=(
                dedup_snaps[0][0]
                if dedup_snaps
                else (fwd_candles[0]["open_ts"] if fwd_candles else None)
            ),
            latest_forward_ts=(
                dedup_snaps[-1][0]
                if dedup_snaps
                else (fwd_candles[-1]["close_ts"] if fwd_candles else None)
            ),
            forward_candles_count=len(fwd_candles),
        )

    # Compute 5m/15m/30m/60m WITHOUT ever fabricating 5m from 15m candles!
    out_5: Optional[float] = None
    out_15: Optional[float] = None
    out_30: Optional[float] = None
    out_60: Optional[float] = None
    src_parts: List[str] = []

    if is_hist_15m:
        # Rule (Section 6): Historical 15m bars keep outcome_5m_pct strictly NULL
        out_5 = None
        c15 = _candle_at(15)
        c30 = _candle_at(30)
        if c15 is not None:
            out_15 = round(compute_directional_return_pct(px0, c15["close"], direction), 4)
        if c30 is not None:
            out_30 = round(compute_directional_return_pct(px0, c30["close"], direction), 4)
        out_60 = round(compute_directional_return_pct(px0, c_60["close"], direction), 4)  # type: ignore[index]
        src_parts.append("CANDLE_15M")
    else:
        s5 = _snap_at(5, max_slack_sec=180)
        s15 = _snap_at(15, max_slack_sec=240)
        s30 = _snap_at(30, max_slack_sec=240)
        if s5 is not None:
            out_5 = round(compute_directional_return_pct(px0, s5[1], direction), 4)
        if s15 is not None:
            out_15 = round(compute_directional_return_pct(px0, s15[1], direction), 4)
        elif continuous_candles:
            c15 = _candle_at(15)
            if c15 is not None:
                out_15 = round(compute_directional_return_pct(px0, c15["close"], direction), 4)
        if s30 is not None:
            out_30 = round(compute_directional_return_pct(px0, s30[1], direction), 4)
        elif continuous_candles:
            c30 = _candle_at(30)
            if c30 is not None:
                out_30 = round(compute_directional_return_pct(px0, c30["close"], direction), 4)

        if dense_snaps_ok and snap_60 is not None:
            out_60 = round(compute_directional_return_pct(px0, snap_60[1], direction), 4)
            src_parts.append("MARKET_SNAPSHOTS")
        elif c_60 is not None:
            out_60 = round(compute_directional_return_pct(px0, c_60["close"], direction), 4)
            src_parts.append("CANDLE_15M")

    # Compute MFE / MAE strictly across verified future horizon points within ~[0, 65m]
    mfe_candidates: List[Tuple[float, float]] = []  # (favorable_ret_pct, minutes_after)
    mae_candidates: List[Tuple[float, float]] = []  # (adverse_ret_pct, minutes_after)

    if not is_hist_15m:
        for s_ts, s_px in dedup_snaps:
            mins = (s_ts - t_eff).total_seconds() / 60.0
            if 0.0 < mins <= 65.0:
                ret = compute_directional_return_pct(px0, s_px, direction)
                mfe_candidates.append((ret, mins))
                mae_candidates.append((ret, mins))

    if continuous_candles:
        for c in fwd_candles[:4]:
            mins = (c["close_ts"] - t_eff).total_seconds() / 60.0
            if (direction or "LONG").upper() == "SHORT":
                fav_ret = compute_directional_return_pct(px0, c["low"], "SHORT")
                adv_ret = compute_directional_return_pct(px0, c["high"], "SHORT")
            else:
                fav_ret = compute_directional_return_pct(px0, c["high"], "LONG")
                adv_ret = compute_directional_return_pct(px0, c["low"], "LONG")
            mfe_candidates.append((fav_ret, mins))
            mae_candidates.append((adv_ret, mins))
        if "CANDLE_15M" not in src_parts:
            src_parts.append("CANDLE_15M")

    best_fav = max(mfe_candidates, key=lambda x: x[0]) if mfe_candidates else None
    worst_adv = min(mae_candidates, key=lambda x: x[0]) if mae_candidates else None

    source_label = "MIXED_SNAPSHOT_CANDLE" if len(src_parts) > 1 else (src_parts[0] if src_parts else "CANDLE_15M")
    earliest_f = (
        min(
            [x for x in [dedup_snaps[0][0] if dedup_snaps else None, fwd_candles[0]["open_ts"] if fwd_candles else None] if x is not None]
        )
        if (dedup_snaps or fwd_candles)
        else None
    )
    latest_f = (
        max(
            [x for x in [dedup_snaps[-1][0] if dedup_snaps else None, fwd_candles[-1]["close_ts"] if fwd_candles else None] if x is not None]
        )
        if (dedup_snaps or fwd_candles)
        else None
    )

    diag = (
        f"Evaluated via {source_label} (T_eff={t_eff.strftime('%Y-%m-%dT%H:%M:%SZ')}, mode={ts_mode}, "
        f"candles_15m={len(fwd_candles)}, snaps={len(dedup_snaps)}"
        + ("; outcome_5m_pct kept NULL per 15m granularity)" if is_hist_15m else ")")
    )

    return OutcomeEvaluationResult(
        outcome_5m_pct=out_5,
        outcome_15m_pct=out_15,
        outcome_30m_pct=out_30,
        outcome_60m_pct=out_60,
        mfe_pct=round(best_fav[0], 4) if best_fav is not None else None,
        mae_pct=round(worst_adv[0], 4) if worst_adv is not None else None,
        time_to_favorable_min=round(best_fav[1], 1) if best_fav is not None else None,
        time_to_adverse_min=round(worst_adv[1], 1) if worst_adv is not None else None,
        outcome_evaluated=True,
        eval_status="EVALUATED",
        outcome_source=source_label,
        diagnostic=diag,
        effective_eval_ts=t_eff,
        earliest_forward_ts=earliest_f,
        latest_forward_ts=latest_f,
        forward_candles_count=len(fwd_candles),
    )


async def _fetch_exchange_candles_for_symbols(
    symbols: Sequence[str], limit_15m: int = 500
) -> Dict[str, List[Dict[str, Any]]]:
    """Fetch closed historical 15m candles per symbol from healthy exchange adapters (Binance -> Bybit -> OKX)."""
    from app.collectors.market_collector import market_collector

    candles_map: Dict[str, List[Dict[str, Any]]] = {}
    try:
        adapters = [
            ("binance", market_collector.adapters.get("binance"), limit_15m),
            ("bybit", market_collector.adapters.get("bybit"), min(1000, limit_15m)),
            ("okx", market_collector.adapters.get("okx"), min(300, limit_15m)),
        ]
    except Exception:
        logger.debug("[backfill] Could not access exchange adapters; skipping REST candle fetch.")
        return candles_map

    for sym in symbols:
        raw: Optional[List[Dict[str, Any]]] = None
        for name, adapter, req_limit in adapters:
            if adapter is None or market_collector.should_skip_rest(name):
                continue
            try:
                raw = await adapter.get_klines(sym, interval="15m", limit=req_limit)
            except Exception as exc:
                logger.debug("[backfill] %s klines failed for %s: %s", name, sym, exc)
            if raw:
                break
        if not raw:
            # Final fallback to in-memory WS/collector cache if REST is unavailable everywhere
            for name in ("okx", "bybit", "binance"):
                rec = market_collector.get_cached_symbol(sym, exchange=name).get(f"{sym.upper()}:{name}")
                cached_k = rec.get("klines_15m") if rec else None
                if isinstance(cached_k, list) and cached_k:
                    raw = list(cached_k)
                    break
        if raw:
            candles_map[sym.upper()] = raw
    return candles_map


def _build_candles_from_db_rows(
    candle_rows: Sequence[CandleHistory],
    hist_obs_rows: Sequence[MarketFeatureObservation],
) -> Dict[str, List[Dict[str, Any]]]:
    """Build deterministic fallback 15m candles map from DB tables when offline."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for c in candle_rows:
        if (c.interval or "").lower() != "15m":
            continue
        ts = normalize_utc(c.timestamp)
        if ts is None or not _finite(c.close):
            continue
        out.setdefault(c.symbol.upper(), []).append(
            {
                "timestamp": ts,
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
                "exchange": c.exchange,
            }
        )
    return out


async def backfill_observation_outcomes(
    *,
    dry_run: bool = False,
    force_repair: bool = False,
    fetch_missing_candles: bool = True,
    symbols: Optional[Sequence[str]] = None,
    session: Optional[AsyncSession] = None,
    now_utc: Optional[datetime] = None,
) -> HistoricalBackfillResponse:
    """Idempotent transactional forward-outcome backfill across MarketFeatureObservation rows.

    - Processes pending observations (`outcome_evaluated == False`), plus broken/incomplete rows
      (`outcome_evaluated == True` with `outcome_60m_pct IS NULL`, or `HIST_RECONSTRUCTED` rows
      that accidentally stored fake/open-time `outcome_5m_pct`).
    - Never overwrites genuinely complete valid outcomes unless `force_repair=True`.
    - Supports `dry_run=True` to preview exact evaluation/repair counts without mutating DB.
    """
    ref_now = normalize_utc(now_utc) or datetime.now(timezone.utc)
    own_session = session is None
    db_sess = async_session_factory() if own_session else session

    logs: List[HistoricalBackfillItem] = []
    eval_cnt = 0
    repair_cnt = 0
    skip_valid_cnt = 0
    skip_pending_cnt = 0
    skip_insuff_cnt = 0
    fail_cnt = 0

    try:
        stmt = select(MarketFeatureObservation).order_by(MarketFeatureObservation.timestamp)
        if symbols:
            sym_set = [s.upper() for s in symbols]
            stmt = stmt.where(MarketFeatureObservation.symbol.in_(sym_set))
        rows = list((await db_sess.execute(stmt)).scalars().all())

        # Determine which rows need evaluation or repair
        needs_work: List[Tuple[MarketFeatureObservation, bool]] = []  # (row, is_repair)
        for row in rows:
            is_corrupt_60m = bool(row.outcome_evaluated) and row.outcome_60m_pct is None
            is_corrupt_hist5m = row.origin == "HIST_RECONSTRUCTED" and row.outcome_5m_pct is not None
            already_valid = (
                bool(row.outcome_evaluated)
                and row.outcome_60m_pct is not None
                and not is_corrupt_hist5m
            )
            if already_valid and not force_repair:
                skip_valid_cnt += 1
                # Still ensure missing diagnostic/eval_status metadata on untouched complete 6/6 rows is noted cleanly in memory
                continue
            needs_work.append((row, bool(row.outcome_evaluated) or is_corrupt_60m or is_corrupt_hist5m))

        if not needs_work:
            return HistoricalBackfillResponse(
                dry_run=dry_run,
                total_inspected=len(rows),
                evaluated_count=0,
                repaired_count=0,
                skipped_valid_count=skip_valid_cnt,
                skipped_pending_count=0,
                skipped_insufficient_coverage_count=0,
                failed_count=0,
                evaluated_at=ref_now,
                logs=[],
                data_status=DataStatus.LIVE,
            )

        target_syms = sorted({r.symbol.upper() for r, _ in needs_work})
        min_ts_needed = min(
            normalize_utc(r.timestamp) or ref_now for r, _ in needs_work
        ) - timedelta(hours=1)
        max_ts_needed = min(
            ref_now + timedelta(minutes=5),
            max(normalize_utc(r.timestamp) or ref_now for r, _ in needs_work) + timedelta(minutes=95),
        )

        # Load DB snapshots & 15m candles in bulk for target symbols (fast O(1) queries)
        snaps_by_sym: Dict[str, List[Tuple[datetime, float]]] = {}
        snap_res = await db_sess.execute(
            select(MarketSnapshot)
            .where(
                MarketSnapshot.symbol.in_(target_syms),
                MarketSnapshot.timestamp >= min_ts_needed,
                MarketSnapshot.timestamp <= max_ts_needed,
                MarketSnapshot.price.is_not(None),
            )
            .order_by(MarketSnapshot.timestamp)
        )
        for s in snap_res.scalars().all():
            sts = normalize_utc(s.timestamp)
            if sts is not None and _finite(s.price) and float(s.price) > 0:
                snaps_by_sym.setdefault(s.symbol.upper(), []).append((sts, float(s.price)))

        db_candle_rows = (
            await db_sess.execute(
                select(CandleHistory)
                .where(
                    CandleHistory.symbol.in_(target_syms),
                    CandleHistory.interval == "15m",
                    CandleHistory.timestamp >= min_ts_needed,
                    CandleHistory.close.is_not(None),
                )
                .order_by(CandleHistory.timestamp)
            )
        ).scalars().all()
        candles_raw_by_sym = _build_candles_from_db_rows(db_candle_rows, rows)

        if fetch_missing_candles:
            fetched = await _fetch_exchange_candles_for_symbols(target_syms, limit_15m=500)
            for sym, c_list in fetched.items():
                candles_raw_by_sym.setdefault(sym, []).extend(c_list)

        candles_by_sym: Dict[str, List[Dict[str, Any]]] = {
            sym: deduplicate_candles_by_open_ts(c_list, now_utc=ref_now)
            for sym, c_list in candles_raw_by_sym.items()
        }

        for row, is_repair in needs_work:
            try:
                sym = row.symbol.upper()
                res = evaluate_observation_forward_outcome(
                    stored_ts=row.timestamp,
                    entry_price=row.price,
                    origin=row.origin,
                    direction=row.signal_direction or "LONG",
                    candle_open_timestamp=row.candle_open_timestamp,
                    candles_15m=candles_by_sym.get(sym, []),
                    snapshots=snaps_by_sym.get(sym, []),
                    now_utc=ref_now,
                )

                if res.outcome_evaluated:
                    action = "REPAIRED" if is_repair else "EVALUATED"
                    if is_repair:
                        repair_cnt += 1
                    else:
                        eval_cnt += 1
                    if not dry_run:
                        row.outcome_5m_pct = res.outcome_5m_pct
                        row.outcome_15m_pct = res.outcome_15m_pct
                        row.outcome_30m_pct = res.outcome_30m_pct
                        row.outcome_60m_pct = res.outcome_60m_pct
                        row.mfe_pct = res.mfe_pct
                        row.mae_pct = res.mae_pct
                        row.time_to_favorable_min = res.time_to_favorable_min
                        row.time_to_adverse_min = res.time_to_adverse_min
                        row.outcome_evaluated = True
                        row.eval_status = res.eval_status
                        row.outcome_source = res.outcome_source
                        row.outcome_diagnostic = res.diagnostic
                        row.outcome_evaluated_at = ref_now
                else:
                    if res.eval_status == "PENDING_FORWARD_DATA":
                        action = "SKIPPED_PENDING"
                        skip_pending_cnt += 1
                    elif res.eval_status == "INSUFFICIENT_CANDLE_COVERAGE":
                        action = "SKIPPED_INSUFFICIENT_COVERAGE"
                        skip_insuff_cnt += 1
                    else:
                        action = "FAILED"
                        fail_cnt += 1
                    if not dry_run:
                        # Crucial repair: never keep outcome_evaluated=True if 60m outcome is NULL!
                        row.outcome_evaluated = False
                        row.eval_status = res.eval_status
                        row.outcome_diagnostic = res.diagnostic
                        if is_repair and row.origin == "HIST_RECONSTRUCTED":
                            row.outcome_5m_pct = None

                # Keep per-row audit logs focused on complete 6/6 rows or changed/failed rows (cap verbose noise)
                is_complete_6 = all(
                    _finite(v)
                    for v in (
                        row.funding_rate,
                        row.price_change_pct_24h if _finite(row.price_change_pct_24h) else row.price_change_pct_1h,
                        row.volume_ratio,
                        row.orderbook_imbalance,
                        row.short_liq_dominance,
                        row.oi_change_pct,
                    )
                )
                if is_complete_6 or action in ("EVALUATED", "REPAIRED", "SKIPPED_INSUFFICIENT_COVERAGE", "FAILED"):
                    logs.append(
                        HistoricalBackfillItem(
                            id=row.id or 0,
                            symbol=sym,
                            origin=row.origin,
                            timestamp=normalize_utc(row.timestamp) or ref_now,
                            action=action,
                            eval_status=res.eval_status,
                            outcome_60m_pct=res.outcome_60m_pct,
                            diagnostic=res.diagnostic,
                        )
                    )
                logger.info(
                    "[outcome_backfill%s] id=%s %s (%s) action=%s status=%s out60=%s | %s",
                    " DRY-RUN" if dry_run else "",
                    row.id,
                    sym,
                    row.origin,
                    action,
                    res.eval_status,
                    res.outcome_60m_pct,
                    res.diagnostic,
                )
            except Exception as exc:
                fail_cnt += 1
                logger.error("[outcome_backfill] Failed id=%s %s: %s", row.id, row.symbol, exc)
                logs.append(
                    HistoricalBackfillItem(
                        id=row.id or 0,
                        symbol=row.symbol,
                        origin=row.origin,
                        timestamp=normalize_utc(row.timestamp) or ref_now,
                        action="FAILED",
                        eval_status="ERROR",
                        outcome_60m_pct=None,
                        diagnostic=str(exc),
                    )
                )

        if not dry_run and (eval_cnt > 0 or repair_cnt > 0 or skip_insuff_cnt > 0 or skip_pending_cnt > 0 or fail_cnt > 0):
            await db_sess.commit()

        return HistoricalBackfillResponse(
            dry_run=dry_run,
            total_inspected=len(rows),
            evaluated_count=eval_cnt,
            repaired_count=repair_cnt,
            skipped_valid_count=skip_valid_cnt,
            skipped_pending_count=skip_pending_cnt,
            skipped_insufficient_coverage_count=skip_insuff_cnt,
            failed_count=fail_cnt,
            evaluated_at=ref_now,
            logs=logs[:200],
            data_status=DataStatus.LIVE,
        )
    finally:
        if own_session:
            await db_sess.close()
