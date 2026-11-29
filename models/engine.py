"""Modell-Engine: 7 Modelle, alle kausal (nur Daten bis zur jeweiligen Kerze).

Jedes Modell liefert einen Score 0–100. Bullish = Score >= Schwelle, außer Crash (invertiert).
HMM, MS-AR und Crash werden walk-forward neu geschätzt (Parameter nur aus der Vergangenheit).
"""
from __future__ import annotations

from math import exp, sqrt

import numpy as np
import pandas as pd
from numba import njit
from scipy.special import ndtr
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

SQ2PI = 2.5066282746310002

TF = {
    "1d": dict(bpd=1, mom_days=(7, 30, 90, 180), msar_h_days=7, crash_days=14, crash_floor=0.15, crash_floor_rel=0.04,
               fund_span_days=7, min_train_days=365, refit_days=30, hmm_days=(7, 30), crash_start_days=730),
    "4h": dict(bpd=6, mom_days=(1, 3, 7, 30), msar_h_days=1, crash_days=3, crash_floor=0.08, crash_floor_rel=0.02,
               fund_span_days=3, min_train_days=180, refit_days=30, hmm_days=(1, 7), crash_start_days=365),
}
HL_BASE_FUNDING = 0.0000125  # Zinskomponente pro Stunde (0,01 % je 8 h)


def shift(a: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(a, np.nan, dtype=float)
    if n < len(a):
        out[n:] = a[:-n] if n > 0 else a
    return out


# ---------------------------------------------------------------- einfache Modelle
def momentum(c: np.ndarray, cfg: dict) -> tuple[np.ndarray, np.ndarray]:
    bpd = cfg["bpd"]
    r = np.diff(np.log(c), prepend=np.nan)
    sig = pd.Series(r).ewm(span=30 * bpd, min_periods=10 * bpd).std().to_numpy()
    zs = []
    for d in cfg["mom_days"]:
        h = d * bpd
        z = np.log(c / shift(c, h)) / (sig * np.sqrt(h))
        zs.append(z)
    Z = np.vstack(zs)
    ok = np.sum(~np.isnan(Z[:2]), axis=0) == 2
    with np.errstate(all="ignore"), __import__('warnings').catch_warnings():
        __import__('warnings').simplefilter('ignore')
        zbar = np.nanmean(Z, axis=0)
    zbar[~ok] = np.nan
    return 100 * ndtr(zbar), zbar


def atr_flux(h: np.ndarray, l: np.ndarray, n: int = 14) -> np.ndarray:
    """Richtungs-Fluss nach Wilder (+DI / (+DI + −DI)), ATR-normiert, 0–100."""
    up = np.diff(h, prepend=np.nan)
    dn = -np.diff(l, prepend=np.nan)
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    P = pd.Series(pdm).ewm(alpha=1 / n, adjust=False).mean().to_numpy()
    M = pd.Series(mdm).ewm(alpha=1 / n, adjust=False).mean().to_numpy()
    with np.errstate(all="ignore"):
        s = 100 * P / (P + M)
    s[: n + 1] = np.nan
    return s


def social_trend(inter: np.ndarray) -> np.ndarray:
    """Social-Aufmerksamkeit je Coin: Interaktionen (log) als 7-Tage-Schnitt gegen den 90-Tage-Schnitt, als z-Wert.
    Steigende Aufmerksamkeit über dem Normalniveau -> bullish (walk-forward 2020–2026 in 6 von 7 Jahren positiv)."""
    it = pd.Series(np.log(np.clip(inter, 1, None)))
    mu = it.rolling(90, min_periods=60).mean()
    sd = it.rolling(90, min_periods=60).std()
    z = (it.ewm(span=7, min_periods=5).mean() - mu) / sd
    return 100 * ndtr(z.to_numpy())


def positioning(fund_bar: np.ndarray, cfg: dict) -> np.ndarray:
    """Funding-basierte Positionierung (kontra): überfüllte Longs -> niedriger Score."""
    bpd = cfg["bpd"]
    f = pd.Series(fund_bar)
    if cfg.get("winsor", True):
        # Ausreißer (einzelne Extrem-Funding-Tage, z. B. Short-Squeeze) auf Median ± 5 MAD der letzten 30 Tage begrenzen
        med = f.rolling(30 * bpd, min_periods=10 * bpd).median()
        mad = (f - med).abs().rolling(30 * bpd, min_periods=10 * bpd).median()
        f = f.clip(lower=med - 5 * mad, upper=med + 5 * mad).where(med.notna(), f)
    sm = f.ewm(span=cfg["fund_span_days"] * bpd, min_periods=max(2, bpd)).mean()
    mu = sm.rolling(90 * bpd, min_periods=20 * bpd).mean()
    sd = sm.rolling(90 * bpd, min_periods=20 * bpd).std()
    z = ((sm - mu) / sd).to_numpy()
    excess_ann = ((sm.to_numpy() / (24 / bpd)) - HL_BASE_FUNDING) * 24 * 365  # pro Stunde -> p.a.
    x = 0.6 * z + 0.4 * (excess_ann / 0.25)
    if cfg.get("winsor", True):
        x = np.clip(x, -3, 3)
    s = 100 * (1 - ndtr(x))
    s[np.isnan(fund_bar)] = np.nan
    return s


# ---------------------------------------------------------------- HMM (Gauß, diagonal) in numba
@njit(cache=True)
def _emis_diag(X, means, vars_):
    T, D = X.shape
    K = means.shape[0]
    B = np.empty((T, K))
    for t in range(T):
        for k in range(K):
            ll = 0.0
            for d in range(D):
                z = X[t, d] - means[k, d]
                ll += -0.5 * z * z / vars_[k, d] - 0.5 * np.log(2 * np.pi * vars_[k, d])
            B[t, k] = ll
    # zeilenweise stabilisieren
    for t in range(T):
        m = B[t, 0]
        for k in range(1, K):
            if B[t, k] > m:
                m = B[t, k]
        for k in range(K):
            B[t, k] = np.exp(B[t, k] - m) + 1e-300
    return B


@njit(cache=True)
def _forward(B, P, pi0):
    T, K = B.shape
    alpha = np.empty((T, K))
    scale = np.empty(T)
    s = 0.0
    for k in range(K):
        alpha[0, k] = pi0[k] * B[0, k]
        s += alpha[0, k]
    for k in range(K):
        alpha[0, k] /= s
    scale[0] = s
    for t in range(1, T):
        s = 0.0
        for k in range(K):
            acc = 0.0
            for j in range(K):
                acc += alpha[t - 1, j] * P[j, k]
            alpha[t, k] = acc * B[t, k]
            s += alpha[t, k]
        for k in range(K):
            alpha[t, k] /= s
        scale[t] = s
    return alpha, scale


@njit(cache=True)
def _posteriors(B, P, pi0):
    T, K = B.shape
    alpha, scale = _forward(B, P, pi0)
    beta = np.ones((T, K))
    for t in range(T - 2, -1, -1):
        for j in range(K):
            acc = 0.0
            for k in range(K):
                acc += P[j, k] * B[t + 1, k] * beta[t + 1, k]
            beta[t, j] = acc / scale[t + 1]
    gamma = alpha * beta
    for t in range(T):
        s = gamma[t].sum()
        for k in range(K):
            gamma[t, k] /= s
    xi = np.zeros((K, K))
    for t in range(T - 1):
        tmp = np.empty((K, K))
        s = 0.0
        for j in range(K):
            for k in range(K):
                tmp[j, k] = alpha[t, j] * P[j, k] * B[t + 1, k] * beta[t + 1, k]
                s += tmp[j, k]
        xi += tmp / s
    return gamma, xi


@njit(cache=True)
def hmm_em(X, means, vars_, P, pi0, n_iter, tied):
    T, D = X.shape
    K = means.shape[0]
    for _ in range(n_iter):
        B = _emis_diag(X, means, vars_)
        gamma, xi = _posteriors(B, P, pi0)
        for j in range(K):
            s = xi[j].sum()
            for k in range(K):
                P[j, k] = max(xi[j, k] / s, 1e-4)
            P[j] /= P[j].sum()
        pi0 = gamma[0] * 0.98 + 0.01
        for k in range(K):
            w = gamma[:, k]
            sw = w.sum() + 1e-12
            for d in range(D):
                m = (w * X[:, d]).sum() / sw
                v = (w * (X[:, d] - m) ** 2).sum() / sw
                means[k, d] = m
                vars_[k, d] = max(v, 1e-8)
        if tied:
            for d in range(D):
                acc = 0.0
                for k in range(K):
                    acc += (gamma[:, k] * (X[:, d] - means[k, d]) ** 2).sum()
                v = max(acc / T, 1e-8)
                for k in range(K):
                    vars_[k, d] = v
    return means, vars_, P, pi0


@njit(cache=True)
def hmm_filter(X, means, vars_, P, pi0):
    B = _emis_diag(X, means, vars_)
    alpha, _ = _forward(B, P, pi0)
    return alpha


# ---------------------------------------------------------------- MS-AR(1) nach Hamilton, EM in numba
@njit(cache=True)
def _emis_msar(y, x, c, phi, sig):
    T = y.shape[0]
    K = c.shape[0]
    B = np.empty((T, K))
    for t in range(T):
        for k in range(K):
            z = (y[t] - c[k] - phi[k] * x[t]) / sig[k]
            B[t, k] = exp(-0.5 * z * z) / (sig[k] * SQ2PI) + 1e-300
    return B


@njit(cache=True)
def msar_em(y, x, c, phi, sig, P, pi0, n_iter, tied):
    K = c.shape[0]
    T = y.shape[0]
    for _ in range(n_iter):
        B = _emis_msar(y, x, c, phi, sig)
        gamma, xi = _posteriors(B, P, pi0)
        for j in range(K):
            s = xi[j].sum()
            for k in range(K):
                P[j, k] = max(xi[j, k] / s, 1e-4)
            P[j] /= P[j].sum()
        pi0 = gamma[0] * 0.98 + 0.01
        for k in range(K):
            w = gamma[:, k]
            Sw = w.sum() + 1e-12
            Sx = (w * x).sum()
            Sy = (w * y).sum()
            Sxx = (w * x * x).sum()
            Sxy = (w * x * y).sum()
            det = Sw * Sxx - Sx * Sx
            if abs(det) < 1e-18:
                continue
            ph = (Sw * Sxy - Sx * Sy) / det
            ph = min(max(ph, -0.98), 0.98)
            cc = (Sy - ph * Sx) / Sw
            res = y - cc - ph * x
            v = (w * res * res).sum() / Sw
            phi[k] = ph
            c[k] = cc
            sig[k] = sqrt(max(v, 1e-10))
        if tied:
            acc = 0.0
            for k in range(K):
                res = y - c[k] - phi[k] * x
                acc += (gamma[:, k] * res * res).sum()
            sv = sqrt(max(acc / T, 1e-10))
            for k in range(K):
                sig[k] = sv
    return c, phi, sig, P, pi0


@njit(cache=True)
def msar_filter(y, x, c, phi, sig, P, pi0):
    B = _emis_msar(y, x, c, phi, sig)
    alpha, _ = _forward(B, P, pi0)
    return alpha


# ---------------------------------------------------------------- Walk-forward-Treiber
def _blocks(T: int, min_train: int, step: int):
    k = min_train
    while k < T:
        yield k, min(k + step, T)
        k = min(k + step, T)


def hmm_feature_matrix(c: np.ndarray, bpd: int, variant: str = 'r_trend', days=(7, 30)) -> np.ndarray:
    r = np.diff(np.log(c), prepend=np.nan)
    w = days[0] * bpd
    trend = pd.Series(r).rolling(w, min_periods=w).mean().to_numpy() * np.sqrt(w)
    if variant == 'trend2':
        w2 = days[1] * bpd
        trend2 = pd.Series(r).rolling(w2, min_periods=w2).mean().to_numpy() * np.sqrt(w2)
        return np.column_stack([trend, trend2])
    return np.column_stack([r, trend])


def hmm_bull_prob(c: np.ndarray, cfg: dict, variant: str = 'trend2', tied: bool = True) -> np.ndarray:
    bpd = cfg["bpd"]
    X = hmm_feature_matrix(c, bpd, variant, cfg['hmm_days'])
    valid = ~np.isnan(X).any(axis=1)
    idx = np.where(valid)[0]
    out = np.full(len(c), np.nan)
    if len(idx) < cfg["min_train_days"] * bpd + 10:
        return out
    Xv = np.ascontiguousarray(X[idx])
    scale = np.nanstd(Xv[: cfg["min_train_days"] * bpd], axis=0)
    Xv = Xv / scale
    means = vars_ = P = pi0 = None
    for k0, k1 in _blocks(len(Xv), cfg["min_train_days"] * bpd, cfg["refit_days"] * bpd):
        tr = Xv[:k0]
        if means is None:
            q = np.argsort(tr[:, 1])
            lo, hi = q[: len(q) // 2], q[len(q) // 2:]
            means = np.vstack([tr[hi].mean(0), tr[lo].mean(0)])
            vars_ = np.vstack([tr[hi].var(0), tr[lo].var(0)]) + 1e-6
            P = np.array([[0.97, 0.03], [0.03, 0.97]])
            pi0 = np.array([0.5, 0.5])
            n_iter = 80
        else:
            n_iter = 25
        means, vars_, P, pi0 = hmm_em(tr, means.copy(), vars_.copy(), P.copy(), pi0.copy(), n_iter, tied)
        alpha = hmm_filter(Xv[:k1], means, vars_, P, pi0)
        bull = int(np.argmax(means[:, -1] + means[:, 0]))
        out[idx[k0:k1]] = alpha[k0:k1, bull]
    return 100 * out


def msar_bull_prob(c: np.ndarray, cfg: dict, tied: bool = False) -> np.ndarray:
    bpd = cfg["bpd"]
    H = cfg["msar_h_days"] * bpd
    y = np.log(c / shift(c, H))
    x = shift(y, 1)
    valid = ~(np.isnan(y) | np.isnan(x))
    idx = np.where(valid)[0]
    out = np.full(len(c), np.nan)
    if len(idx) < cfg["min_train_days"] * bpd + 10:
        return out
    yv, xv = np.ascontiguousarray(y[idx]), np.ascontiguousarray(x[idx])
    sc = np.std(yv[: cfg["min_train_days"] * bpd])
    yv, xv = yv / sc, xv / sc
    par = None
    for k0, k1 in _blocks(len(yv), cfg["min_train_days"] * bpd, cfg["refit_days"] * bpd):
        if par is None:
            m = yv[:k0].mean()
            s = yv[:k0].std()
            par = (np.array([m + 0.5 * s, m - 0.5 * s]) * 0.2, np.array([0.8, 0.8]),
                   np.array([s * 0.5, s * 0.8]), np.array([[0.97, 0.03], [0.03, 0.97]]), np.array([0.5, 0.5]))
            n_iter = 80
        else:
            n_iter = 25
        c_, phi, sig, P, pi0 = msar_em(yv[:k0], xv[:k0], *(p.copy() for p in par), n_iter, tied)
        par = (c_, phi, sig, P, pi0)
        alpha = msar_filter(yv[:k1], xv[:k1], c_, phi, sig, P, pi0)
        mu = c_ / (1 - phi)
        bull = int(np.argmax(mu))
        out[idx[k0:k1]] = alpha[k0:k1, bull]
    return 100 * out


# ---------------------------------------------------------------- Crash (gepoolte Logit, walk-forward)
CRASH_FEATURES = ["volratio", "dd30", "dist200", "ret7", "momz", "fng", "lvol"]


def crash_features(df: pd.DataFrame, cfg: dict, momz: np.ndarray, fng: np.ndarray) -> pd.DataFrame:
    bpd = cfg["bpd"]
    c = df["c"].to_numpy()
    r = np.diff(np.log(c), prepend=np.nan)
    rs = pd.Series(r)
    sd_s = rs.rolling(7 * bpd, min_periods=5 * bpd).std()
    sd_l = rs.rolling(90 * bpd, min_periods=30 * bpd).std()
    cs = pd.Series(c)
    mx30 = cs.rolling(30 * bpd, min_periods=10 * bpd).max()
    sma = cs.rolling(200 * bpd, min_periods=60 * bpd).mean()
    H = cfg["crash_days"] * bpd
    fwd_min = cs[::-1].rolling(H, min_periods=H).min()[::-1].shift(-1)
    # Crash = Einbruch um mehr als 1,25 Standardabweichungen über den Horizont; die feste Untergrenze nur noch klein,
    # damit ruhige Werte wie PAXG (Gold) nicht an einer für sie unerreichbaren 15-%-Schwelle gemessen werden
    floor = cfg.get("crash_floor_rel", 0.04) if cfg.get("crash_rel", True) else cfg["crash_floor"]
    thr = np.maximum(floor, 1.25 * sd_l.to_numpy() * np.sqrt(H))
    label = ((fwd_min / cs - 1).to_numpy() <= -thr).astype(float)
    label[np.isnan(fwd_min.to_numpy()) | np.isnan(thr)] = np.nan
    out = pd.DataFrame({
        "t": df["t"].to_numpy(),
        "volratio": (sd_s / sd_l).to_numpy(),
        "dd30": np.log(cs / mx30).to_numpy() / (sd_l.to_numpy() * np.sqrt(30 * bpd)),
        "dist200": np.log(cs / sma).to_numpy() / (sd_l.to_numpy() * np.sqrt(200 * bpd)),
        "ret7": np.log(cs / cs.shift(7 * bpd)).to_numpy() / (sd_l.to_numpy() * np.sqrt(7 * bpd)),
        "momz": momz,
        "fng": (fng - 50) / 25,
        "lvol": np.log(sd_l.to_numpy() * np.sqrt(bpd)),
        "thr": thr,
        "label": label,
    })
    out["label_t"] = out["t"] + (H + 1) * (86_400_000 // bpd)  # Zeitpunkt, ab dem das Label bekannt ist
    return out


def crash_walk_forward(frames: dict[str, pd.DataFrame], cfg: dict) -> dict[str, dict]:
    """Ein Logit-Modell über alle Coins; monatlich neu geschätzt, nur mit bekannten Labels."""
    allf = pd.concat([f.assign(coin=k, row=np.arange(len(f))) for k, f in frames.items()], ignore_index=True)
    feat_ok = ~allf[["volratio", "dd30", "ret7", "lvol"]].isna().any(axis=1)
    allf = allf[feat_ok].copy()
    allf[CRASH_FEATURES] = allf[CRASH_FEATURES].fillna(0.0)
    allf["p"] = np.nan
    allf["base"] = np.nan
    t_min, t_max = allf["t"].min(), allf["t"].max()
    month = 30 * 86_400_000
    T = t_min + cfg['crash_start_days'] * 86_400_000
    model = scaler = None
    while T <= t_max:
        # Training nur mit Labels, die zum Zeitpunkt T bereits feststanden; Vorhersage für den Monat danach
        train = allf[(allf["label_t"] <= T) & allf["label"].notna()]
        if len(train) > 1500 and train["label"].sum() > 60:
            scaler = StandardScaler().fit(train[CRASH_FEATURES])
            model = LogisticRegression(C=0.3, max_iter=500).fit(scaler.transform(train[CRASH_FEATURES]), train["label"])
            base = float(train["label"].mean())
            sel = (allf["t"] > T) & (allf["t"] <= T + month)
            if sel.any():
                allf.loc[sel, "p"] = model.predict_proba(scaler.transform(allf.loc[sel, CRASH_FEATURES]))[:, 1]
                allf.loc[sel, "base"] = base
        T += month
    res = {}
    for coin, g in allf.groupby("coin"):
        n = len(frames[coin])
        p = np.full(n, np.nan)
        b = np.full(n, np.nan)
        p[g["row"].to_numpy()] = g["p"].to_numpy()
        b[g["row"].to_numpy()] = g["base"].to_numpy()
        with np.errstate(all="ignore"):
            score = 100 * p / (p + b)
        res[coin] = {"score": score, "p": p, "base": b, "thr": frames[coin]["thr"].to_numpy()}
    coef = dict(zip(CRASH_FEATURES, np.round(model.coef_[0], 3).tolist())) if model is not None else {}
    res["_coef"] = coef
    return res
