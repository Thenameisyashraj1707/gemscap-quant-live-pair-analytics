from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.stattools import adfuller


@dataclass
class AnalyticsResult:
    hedge_ratio: float
    spread: pd.Series
    zscore: pd.Series
    rolling_corr: pd.Series
    stats: dict
    adf_pvalue: Optional[float] = None
    adf_stat: Optional[float] = None


def resample_ohlcv(ticks: pd.DataFrame, rule: str) -> pd.DataFrame:
    """
    ticks index: datetime
    columns: price, qty
    """
    if ticks.empty:
        return ticks

    ohlc = ticks["price"].resample(rule).ohlc()
    vol = ticks["qty"].resample(rule).sum().rename("volume")
    out = pd.concat([ohlc, vol], axis=1).dropna()
    return out


def _ols_hedge_ratio(x: pd.Series, y: pd.Series) -> float:
    # y ~ a + b*x, hedge ratio b
    df = pd.concat([x, y], axis=1).dropna()
    if df.shape[0] < 30:
        return float("nan")

    X = sm.add_constant(df.iloc[:, 0].values)
    Y = df.iloc[:, 1].values
    model = sm.OLS(Y, X).fit()
    return float(model.params[1])


def compute_pair_analytics(
    px_a: pd.Series,
    px_b: pd.Series,
    rolling_window: int = 120,
) -> Tuple[float, pd.Series, pd.Series, pd.Series, dict]:
    df = pd.concat([px_a.rename("a"), px_b.rename("b")], axis=1).dropna()

    if df.shape[0] < max(rolling_window, 60):
        # still return partial
        hedge = _ols_hedge_ratio(df["a"], df["b"])
        spread = df["b"] - hedge * df["a"]

        mean_p = spread.rolling(rolling_window).mean()
        std_p = spread.rolling(rolling_window).std()

        # ✅ FIX: avoid divide-by-zero / invalid values
        std_p = std_p.replace(0, np.nan)
        z = (spread - mean_p) / std_p

        corr = df["a"].pct_change().rolling(rolling_window).corr(df["b"].pct_change())

        stats = {
            "n_points": int(df.shape[0]),
            "last_a": float(df["a"].iloc[-1]) if df.shape[0] else np.nan,
            "last_b": float(df["b"].iloc[-1]) if df.shape[0] else np.nan,
            "spread_last": float(spread.iloc[-1]) if df.shape[0] else np.nan,
            "z_last": float(z.iloc[-1]) if df.shape[0] else np.nan,
        }
        return hedge, spread, z, corr, stats

    hedge = _ols_hedge_ratio(df["a"], df["b"])
    spread = df["b"] - hedge * df["a"]

    mean = spread.rolling(rolling_window).mean()
    std = spread.rolling(rolling_window).std()

    # ✅ FIX: avoid divide-by-zero / invalid z-scores
    std = std.replace(0, np.nan)
    z = (spread - mean) / std

    ret_a = df["a"].pct_change()
    ret_b = df["b"].pct_change()
    corr = ret_a.rolling(rolling_window).corr(ret_b)

    stats = {
        "n_points": int(df.shape[0]),
        "last_a": float(df["a"].iloc[-1]),
        "last_b": float(df["b"].iloc[-1]),
        "hedge_ratio": float(hedge),
        "spread_last": float(spread.iloc[-1]),
        "z_last": float(z.iloc[-1]),
        "corr_last": float(corr.iloc[-1]),
        "spread_mean": float(spread.tail(rolling_window).mean()),
        "spread_std": float(spread.tail(rolling_window).std()),
        "ret_vol_a": float(ret_a.tail(rolling_window).std()),
        "ret_vol_b": float(ret_b.tail(rolling_window).std()),
    }
    return hedge, spread, z, corr, stats


def run_adf_test(series: pd.Series) -> Tuple[Optional[float], Optional[float]]:
    s = series.dropna()
    if s.shape[0] < 60:
        return None, None

    res = adfuller(s.values, autolag="AIC")
    adf_stat = float(res[0])
    pval = float(res[1])
    return pval, adf_stat
