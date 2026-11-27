"""Optional experimental scikit-learn module with strict anti-overfitting safeguards.

sklearn / numpy imports are deferred to function-call time so that the backend
can still start when the DLLs are blocked by Application Control policies.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List

from app.core.logging_config import get_logger

logger = get_logger(__name__)

MIN_REQUIRED_ROWS = 200

# --- lazy import helpers -------------------------------------------------- #
_sklearn_available: bool | None = None


def _check_sklearn() -> bool:
    """Return True if sklearn (and numpy) can be imported."""
    global _sklearn_available
    if _sklearn_available is not None:
        return _sklearn_available
    try:
        import numpy as np  # noqa: F401
        from sklearn.linear_model import LogisticRegression  # noqa: F401
        _sklearn_available = True
    except Exception as exc:
        logger.warning("sklearn/numpy unavailable – ML features disabled: %s", exc)
        _sklearn_available = False
    return _sklearn_available


def evaluate_experimental_model(snapshots: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Train/evaluate an experimental directional classifier ONLY if >= 200 genuine
    chronological DB rows exist. Never fabricates or augments synthetic training rows.

    Safeguards:
    - Strict chronological ordering (no random shuffle)
    - Train / Validation / Test split (60% / 20% / 20%)
    - StandardScaler fit on training fold ONLY
    - Walk-forward expanding-window validation
    """
    base_unavail = {
        "is_experimental": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if len(snapshots) < MIN_REQUIRED_ROWS:
        return {
            **base_unavail,
            "status": "INSUFFICIENT_DATA",
            "message": "INSUFFICIENT HISTORICAL DATA FOR RELIABLE MODEL TRAINING.",
            "rows_available": len(snapshots),
            "rows_required": MIN_REQUIRED_ROWS,
            "disclaimer": (
                "Experimental research module only. Requires at least 200 genuine "
                "chronological market snapshots before fitting."
            ),
        }

    if not _check_sklearn():
        return {
            **base_unavail,
            "status": "ML_UNAVAILABLE",
            "message": (
                "Machine-learning libraries (numpy/sklearn) could not be loaded on "
                "this system. The ML module is disabled."
            ),
            "rows_available": len(snapshots),
            "rows_required": MIN_REQUIRED_ROWS,
            "disclaimer": (
                "sklearn DLL blocked by Application Control policy. "
                "All other platform features continue to work normally."
            ),
        }

    # --- imports are safe at this point ---------------------------------- #
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import (
        accuracy_score,
        confusion_matrix,
        f1_score,
        precision_score,
        recall_score,
    )
    from sklearn.preprocessing import StandardScaler

    # Sort strictly chronologically by timestamp
    ordered = sorted(snapshots, key=lambda r: r["timestamp"])

    features: List[List[float]] = []
    targets: List[int] = []
    for i in range(1, len(ordered) - 1):
        prev_px = ordered[i - 1].get("price")
        curr_px = ordered[i].get("price")
        next_px = ordered[i + 1].get("price")
        vol = ordered[i].get("volume_24h") or 0.0
        pct = ordered[i].get("price_change_pct_24h") or 0.0

        if not prev_px or not curr_px or not next_px or prev_px <= 0 or curr_px <= 0:
            continue

        ret_1 = (curr_px - prev_px) / prev_px
        features.append([ret_1, float(pct) / 100.0, float(np.log1p(max(0.0, vol)))])
        targets.append(1 if next_px > curr_px else 0)

    if len(features) < MIN_REQUIRED_ROWS - 5:
        return {
            "status": "INSUFFICIENT_DATA",
            "message": "INSUFFICIENT HISTORICAL DATA FOR RELIABLE MODEL TRAINING.",
            "rows_available": len(features),
            "rows_required": MIN_REQUIRED_ROWS,
            "is_experimental": True,
            "disclaimer": "Insufficient valid non-null price transitions.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    X = np.asarray(features, dtype=float)
    y = np.asarray(targets, dtype=int)

    n = len(X)
    train_end = int(n * 0.6)
    val_end = int(n * 0.8)

    X_train, y_train = X[:train_end], y[:train_end]
    X_val, y_val = X[train_end:val_end], y[train_end:val_end]
    X_test, y_test = X[val_end:], y[val_end:]

    if len(np.unique(y_train)) < 2:
        return {
            "status": "INSUFFICIENT_CLASS_VARIANCE",
            "message": "INSUFFICIENT HISTORICAL DATA FOR RELIABLE MODEL TRAINING.",
            "rows_available": len(X),
            "rows_required": MIN_REQUIRED_ROWS,
            "is_experimental": True,
            "disclaimer": "Training window lacks both up and down observations.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Fit scaler strictly on training split
    scaler = StandardScaler()
    X_train_s = scaler.fit_transform(X_train)
    X_val_s = scaler.transform(X_val)
    X_test_s = scaler.transform(X_test)

    model = LogisticRegression(max_iter=500, C=0.5)
    model.fit(X_train_s, y_train)

    val_acc = float(accuracy_score(y_val, model.predict(X_val_s))) if len(X_val) > 0 else None
    
    y_test_pred = model.predict(X_test_s) if len(X_test) > 0 else np.array([])
    test_acc = float(accuracy_score(y_test, y_test_pred)) if len(X_test) > 0 else None
    precision = float(precision_score(y_test, y_test_pred, zero_division=0)) if len(X_test) > 0 else None
    recall = float(recall_score(y_test, y_test_pred, zero_division=0)) if len(X_test) > 0 else None
    f1 = float(f1_score(y_test, y_test_pred, zero_division=0)) if len(X_test) > 0 else None

    cm_list = [[0, 0], [0, 0]]
    fpr = None
    fnr = None
    if len(X_test) > 0:
        cm = confusion_matrix(y_test, y_test_pred, labels=[0, 1])
        cm_list = cm.tolist()
        tn, fp, fn, tp = cm.ravel()
        fpr = round(float(fp / (fp + tn)), 4) if (fp + tn) > 0 else 0.0
        fnr = round(float(fn / (fn + tp)), 4) if (fn + tp) > 0 else 0.0

    # Walk-forward expanding window validation (3 folds)
    wf_scores: List[float] = []
    step = max(10, (n - train_end) // 3)
    for split_idx in range(train_end, n - step, step):
        wf_X_tr = X[:split_idx]
        wf_y_tr = y[:split_idx]
        wf_X_te = X[split_idx : split_idx + step]
        wf_y_te = y[split_idx : split_idx + step]
        if len(np.unique(wf_y_tr)) < 2 or len(wf_X_te) == 0:
            continue
        wf_scaler = StandardScaler()
        wf_model = LogisticRegression(max_iter=500, C=0.5)
        wf_model.fit(wf_scaler.fit_transform(wf_X_tr), wf_y_tr)
        wf_scores.append(float(accuracy_score(wf_y_te, wf_model.predict(wf_scaler.transform(wf_X_te)))))

    return {
        "status": "TRAINED_EXPERIMENTAL",
        "message": "Experimental walk-forward baseline evaluated (NOT financial advice).",
        "rows_available": len(X),
        "rows_required": MIN_REQUIRED_ROWS,
        "split_sizes": {"train": len(X_train), "val": len(X_val), "test": len(X_test)},
        "validation_accuracy": round(val_acc, 4) if val_acc is not None else None,
        "test_accuracy": round(test_acc, 4) if test_acc is not None else None,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1_score": round(f1, 4) if f1 is not None else None,
        "confusion_matrix": cm_list,
        "false_positive_rate": fpr,
        "false_negative_rate": fnr,
        "walk_forward_mean_accuracy": round(float(np.mean(wf_scores)), 4) if wf_scores else None,
        "is_experimental": True,
        "disclaimer": (
            "Experimental statistical baseline only. Past short-horizon patterns do not "
            "predict future cryptocurrency prices."
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
