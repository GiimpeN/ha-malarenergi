"""Fjärrvärmeanalys: graddagsmodeller, jämförelser och besparingar.

Rena funktioner, utan Home Assistant- eller nätberoenden, så att de kan enhetstestas med
syntetiska data. Collectorns (Node) beräkningssätt är utgångspunkten.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any

THRESHOLD = 17.0
DEFAULT_PRICE = 0.975
DEFAULT_NORMAL_DD = 4000.0
DEFAULT_FAST_DAYS = 30
DEFAULT_TAU = 12.0
DEFAULT_MIN_HOURS = 200


def _round(value: float | None, digits: int = 1) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits) + 0.0


def linreg(points: list[tuple[float, float]]) -> dict[str, float | None] | None:
    """y = bas + k*x. Kräver minst tio punkter och spridning i x."""
    n = len(points)
    if n < 10:
        return None
    sx = sum(x for x, _ in points)
    sy = sum(y for _, y in points)
    sxx = sum(x * x for x, _ in points)
    sxy = sum(x * y for x, y in points)
    syy = sum(y * y for _, y in points)
    denom = n * sxx - sx * sx
    if denom <= 1e-12:
        return None
    k = (n * sxy - sx * sy) / denom
    bas = (sy - k * sx) / n
    sst = syy - sy * sy / n
    sse = sum((y - (bas + k * x)) ** 2 for x, y in points)
    r2 = 1 - sse / sst if sst > 0 else None
    se_k = math.sqrt(max(0.0, sse / (n - 2) / (sxx - sx * sx / n))) if n > 2 else None
    rel_se = se_k / k if se_k is not None and k > 0 else None
    return {"k": k, "bas": bas, "r2": r2, "n": float(n), "se_k": se_k, "rel_se": rel_se}


def calendar_last_year(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 februari -> 28 februari
        return date(day.year - 1, 2, 28)


def effective_temperatures(hours: dict[datetime, float], tau: float) -> dict[datetime, float]:
    """Temperatur viktad med husets tidskonstant, timme för timme i kronologisk ordning."""
    out: dict[datetime, float] = {}
    prev_t: float | None = None
    prev_at: datetime | None = None
    for at in sorted(hours):
        t = float(hours[at])
        if prev_t is None or prev_at is None:
            eff = t
        else:
            hours_gap = max(0.0, (at - prev_at).total_seconds() / 3600)
            eff = prev_t + (1 - math.exp(-hours_gap / tau)) * (t - prev_t)
        out[at] = eff
        prev_t, prev_at = eff, at
    return out


@dataclass(frozen=True)
class DayPoint:
    day: date
    kwh: float
    cost: float | None
    temp: float | None
    threshold: float = THRESHOLD
    hours: int = 24

    @property
    def dd(self) -> float | None:
        return None if self.temp is None else max(0.0, self.threshold - self.temp)


def _pct(a: float, b: float) -> float | None:
    return (a / b) * 100 if b else None


def _window(days: list[date], latest: date | None, n: int) -> set[date]:
    return {d for d in days if latest is not None and 0 <= (latest - d).days < n}


def _regression(points: list[DayPoint]) -> dict[str, float | None] | None:
    return linreg([(p.dd or 0.0, p.kwh) for p in points if p.dd is not None])


def analyze_energy(
    *,
    today: date,
    fetched_at: datetime,
    daily: dict[date, dict[str, float | None]],
    daily_temp: dict[date, float],
    hourly: dict[datetime, dict[str, float | None]],
    hourly_temp: dict[datetime, float],
    realtime: dict[str, Any] | None = None,
    summary: dict[str, float | None] | None = None,
    previous_total: float = 0.0,
    price_per_kwh: float = DEFAULT_PRICE,
    normal_degree_days: float = DEFAULT_NORMAL_DD,
    threshold: float = THRESHOLD,
    fast_days: int = DEFAULT_FAST_DAYS,
    tau: float = DEFAULT_TAU,
    min_hours: int = DEFAULT_MIN_HOURS,
    measure_dates: list[str] | tuple[str, ...] = (),
    indoor: dict[date, float] | None = None,
    tz: tzinfo = timezone.utc,
) -> dict[str, Any]:
    """Bygg värden och attribut från rå data.

    daily innehåller bara hela, avräknade dygn (inte dagens partiella). hourly innehåller
    avräknade timmar, nycklade på UTC-timmen. Värden kan vara None när underlag saknas.
    """
    points = sorted(
        (
            DayPoint(
                d,
                float(row["kwh"]),
                row.get("cost"),
                daily_temp.get(d),
                threshold,
                int(row.get("hours", 24)),
            )
            for d, row in daily.items()
            if row.get("kwh") is not None
        ),
        key=lambda p: p.day,
    )
    # Samma helhetskrav som collectorn: minst 12 timmar och positiv förbrukning.
    hela = [p for p in points if p.dd is not None and p.hours >= 12 and p.kwh > 0]
    by_day = {p.day: p for p in hela}
    days = [p.day for p in points]
    latest = max((p.day for p in hela), default=None)
    values: dict[str, Any] = {}
    attrs: dict[str, dict[str, Any]] = {}
    stämpel = fetched_at.isoformat()

    def setv(key: str, value: Any, **detail: Any) -> None:
        values[key] = value
        attrs[key] = {"hämtad": stämpel, "källa": "Mälarenergi BFF", **detail}

    # 12-månadersmodellen, med samma fallback som collectorn.
    recent = [p for p in hela if (today - p.day).days <= 365 and (p.dd or 0) > 0]
    model = _regression(recent) or _regression([p for p in hela if (p.dd or 0) > 0])
    setv(
        "k",
        _round(model["k"], 3) if model else None,
        underlag=int(model["n"]) if model else 0,
        status="ok" if model else "för få kalla dygn",
    )
    setv(
        "bas",
        _round(model["bas"], 2) if model else None,
        underlag=int(model["n"]) if model else 0,
        status="ok" if model else "för få kalla dygn",
    )
    setv(
        "r2",
        _round((model["r2"] or 0) * 100, 1) if model and model.get("r2") is not None else None,
        underlag=int(model["n"]) if model else 0,
        status="ok" if model else "för få kalla dygn",
    )

    season_start = date(today.year if today.month >= 9 else today.year - 1, 9, 1)
    season = [p for p in hela if p.day >= season_start and (p.dd or 0) > 0]
    season_model = _regression(season) if len(season) >= 40 else None
    setv(
        "k_sasong",
        _round(season_model["k"], 3) if season_model else None,
        underlag=len(season),
        krav=40,
        status="ok" if season_model else "för få kalla dygn",
        säsong_start=season_start.isoformat(),
    )
    setv("sasongsunderlag", len(season), krav=40)

    last30 = [p for p in hela if p.day in _window(days, latest, fast_days)]
    dd30 = sum(p.dd or 0.0 for p in last30)
    kwh30 = sum(p.kwh for p in last30)
    t30 = [p.temp for p in last30 if p.temp is not None]
    temp30 = sum(t30) / len(t30) if t30 else None
    fast_period = f"senaste {fast_days} hela dygnen"
    setv(
        "dd30",
        _round(dd30, 1) if last30 else None,
        dygn=len(last30),
        senaste_hela_dag=str(latest or ""),
        period=fast_period,
    )
    setv(
        "kwh30",
        _round(kwh30, 1) if last30 else None,
        dygn=len(last30),
        senaste_hela_dag=str(latest or ""),
        period=fast_period,
    )
    setv("temp30", _round(temp30, 1), dygn=len(t30), senaste_hela_dag=str(latest or ""), period=fast_period)

    cold30 = [p for p in last30 if (p.dd or 0) > 0]
    m30 = _regression(cold30) if len(cold30) >= 15 else None
    k30 = m30 if m30 and (m30.get("r2") or 0) >= 0.6 else None
    setv(
        "k30",
        _round(k30["k"], 3) if k30 else None,
        fonster_dygn=fast_days,
        krav_kalla_dygn=15,
        underlag=len(cold30),
        r2_procent=_round((m30.get("r2") or 0) * 100, 1) if m30 else None,
        status="ok" if k30 else "för få kalla dygn eller låg förklaringsgrad",
        period=fast_period,
    )

    # Innevarande månad och jämförelse med samma dagar i fjol.
    month_days = [p for p in hela if p.day.year == today.year and p.day.month == today.month]
    month_kwh = sum(p.kwh for p in month_days)
    month_cost = sum(p.cost for p in month_days) if month_days and all(p.cost is not None for p in month_days) else None
    month_dd = sum(p.dd or 0.0 for p in month_days if p.dd is not None)
    month_prev = [by_day[d] for p in month_days if (d := calendar_last_year(p.day)) in by_day]
    prev_month_kwh = sum(p.kwh for p in month_prev)
    setv(
        "manad_kwh",
        _round(month_kwh, 1) if month_days else None,
        period=today.strftime("%Y-%m"),
        dygn_med_data=len(month_days),
        graddagar=_round(month_dd, 1),
        i_fjol_samma_dygn_kwh=_round(prev_month_kwh, 1) if month_days else None,
        skillnad_procent=_round(_pct(month_kwh - prev_month_kwh, prev_month_kwh), 1) if month_days else None,
    )
    setv(
        "manad_kr",
        _round(month_cost, 0) if month_cost is not None else None,
        period=today.strftime("%Y-%m"),
        dygn_med_data=len(month_days),
    )
    setv(
        "kr_per_dd",
        _round(month_cost / month_dd, 2) if month_cost is not None and month_dd > 1 else None,
        period=today.strftime("%Y-%m"),
    )
    setv(
        "norm_kwh",
        _round(summary.get("norm_kwh"), 1) if summary and summary.get("norm_kwh") is not None else None,
        **(summary or {}),
    )
    setv(
        "vatten",
        summary.get("water") if summary else None,
        period="i år",
        senaste_manad_m3=(summary or {}).get("water_last"),
        senaste_manad_i_fjol_m3=(summary or {}).get("water_last_prev"),
        senaste_manad_procent=(summary or {}).get("water_last_pct"),
    )

    raw_total = sum(p.kwh for p in points)
    values["total"] = _round(max(previous_total, raw_total), 1)
    attrs["total"] = {"hämtad": stämpel, "källa": "Mälarenergi BFF", "raknad_kwh": _round(raw_total, 1)}

    # Löpande jämförelse per helt dygn i år mot samma dag i fjol, väderkorrigerad.
    def model_at(day: date) -> dict[str, float | None] | None:
        ps = [p for p in hela if p.day <= day and (p.dd or 0) > 0 and 0 <= (day - p.day).days < 365]
        return _regression(ps) if len(ps) >= 250 else None

    year_rows: list[dict[str, Any]] = []
    for p in hela:
        if p.day.year != today.year:
            continue
        prev = by_day.get(calendar_last_year(p.day))
        m = model_at(p.day) if prev else None
        if prev is None or m is None or prev.dd is None or p.dd is None:
            continue
        corr = (m["k"] or 0.0) * (p.dd - prev.dd)
        year_rows.append(
            {
                "day": p.day,
                "actual": p.kwh,
                "last_year": prev.kwh,
                "correction": corr,
                "delta": p.kwh - (prev.kwh + corr),
            }
        )
    last_year_row = year_rows[-1] if year_rows else None
    if last_year_row:
        expected = last_year_row["actual"] - last_year_row["delta"]
        setv(
            "forandring_dag",
            _round(last_year_row["delta"], 1),
            dag=last_year_row["day"].isoformat(),
            faktisk_kwh=_round(last_year_row["actual"], 1),
            i_fjol_kwh=_round(last_year_row["last_year"], 1),
            vaderkorrigering_kwh=_round(last_year_row["correction"], 1),
            procent=_round(_pct(last_year_row["delta"], expected), 1),
            status="ok",
        )
    else:
        setv("forandring_dag", None, status="underlag saknas")
    if year_rows:
        actual = sum(r["actual"] for r in year_rows)
        ly = sum(r["last_year"] for r in year_rows)
        corr = sum(r["correction"] for r in year_rows)
        delta = sum(r["delta"] for r in year_rows)
        expected = actual - delta
        setv(
            "forandring_ar",
            _round(delta, 0),
            period=f"{today.year}-01-01 till {year_rows[-1]['day'].isoformat()}",
            dygn=len(year_rows),
            faktisk_kwh=_round(actual, 1),
            i_fjol_kwh=_round(ly, 1),
            vaderkorrigering_kwh=_round(corr, 1),
            procent=_round(_pct(delta, expected), 1),
            status="ok",
        )
    else:
        setv("forandring_ar", None, status="underlag saknas")

    # Fönsterjämförelser.
    def window_compare(n: int) -> dict[str, float | None] | None:
        now_days = [p for p in hela if p.day in _window(days, latest, n)]
        if len(now_days) < max(5, int(n * 0.7)):
            return None
        prev = [by_day[d] for p in now_days if (d := calendar_last_year(p.day)) in by_day]
        if len(prev) != len(now_days) or model is None:
            return None
        kwh_now = sum(p.kwh for p in now_days)
        kwh_prev = sum(p.kwh for p in prev)
        dd_now = sum(p.dd or 0.0 for p in now_days)
        dd_prev = sum(p.dd or 0.0 for p in prev)
        corr = (model["k"] or 0.0) * (dd_now - dd_prev)
        expected = kwh_prev + corr
        if expected <= 0:
            return None
        return {
            "day_count": float(len(now_days)),
            "actual": kwh_now,
            "last_year": kwh_prev,
            "correction": corr,
            "expected": expected,
            "delta": kwh_now - expected,
            "pct": (kwh_now - expected) / expected * 100,
            "raw_delta": kwh_now - kwh_prev,
            "dd_now": dd_now,
            "dd_prev": dd_prev,
        }

    deltas = [r["delta"] for r in year_rows]
    sd = None
    if len(deltas) > 30:
        mean = sum(deltas) / len(deltas)
        sd = math.sqrt(sum((x - mean) ** 2 for x in deltas) / (len(deltas) - 1))

    def window_sensor(key: str, n: int, label: str) -> None:
        r = window_compare(n)
        if not r:
            setv(key, None, status="underlag saknas")
            return
        uncertainty = 1.96 * sd * math.sqrt(r["day_count"]) if sd is not None else None
        setv(
            key,
            _round(r["delta"], 1),
            dygn=int(r["day_count"]),
            faktisk_kwh=_round(r["actual"], 1),
            i_fjol_kwh=_round(r["last_year"], 1),
            vaderkorrigering_kwh=_round(r["correction"], 1),
            utan_vaderkorrigering_kwh=_round(r["raw_delta"], 1),
            forvantad_kwh=_round(r["expected"], 1),
            procent_av_forvantat=_round(r["pct"], 1),
            graddagar_nu=_round(r["dd_now"], 1),
            graddagar_i_fjol=_round(r["dd_prev"], 1),
            modell_k=_round(model["k"], 3) if model else None,
            osakerhet_plus_minus_kwh=_round(uncertainty, 1),
            status="ok",
            period=label,
        )

    window_sensor("forandring30", 30, "senaste 30 hela dygnen")
    window_sensor("forandring7", 7, "senaste 7 hela dygnen")
    window_sensor("forandring14", 14, "senaste 14 hela dygnen")

    # Innetemperatur: löpande 30-dygnsjämförelse justerad för skillnad i innetemperatur.
    indoor = indoor or {}
    now_window = [p for p in hela if p.day in _window(days, latest, 30)]
    r30 = window_compare(30)
    indoor_correction = None
    indoor_cover = 0.0
    if now_window:
        indoor_cover = sum(1 for p in now_window if p.day in indoor) / len(now_window)
    if model and r30:
        # Dagar utan mätning lämnas ojusterade i stället för att låtsas ha 22 grader.
        indoor_correction = (model.get("k") or 0.0) * sum(indoor[p.day] - 22.0 for p in now_window if p.day in indoor)
    if r30 and indoor_correction is not None and indoor_cover >= 0.5:
        adjusted = r30["delta"] - indoor_correction
        setv(
            "forandring_just",
            _round(adjusted, 1),
            status="ok",
            period="senaste 30 hela dygnen",
            utan_inne_justering_kwh=_round(r30["delta"], 1),
            inne_justering_kwh=_round(indoor_correction, 1),
            innetemp_tackning_procent=_round(indoor_cover * 100, 0),
            procent_av_forvantat=_round(_pct(adjusted, r30["expected"]), 1),
        )
    else:
        setv(
            "forandring_just",
            None,
            status="innetemperaturunderlag saknas",
            innetemp_tackning_procent=_round(indoor_cover * 100, 0),
        )

    indoor_points = [
        DayPoint(p.day, p.kwh, p.cost, p.temp, p.threshold)
        for p in hela
        if p.day in _window(days, latest, fast_days) and (p.dd or 0) > 0 and p.day in indoor and p.temp is not None
    ]
    ua_reg = (
        linreg([(indoor[p.day] - float(p.temp), p.kwh) for p in indoor_points]) if len(indoor_points) >= 10 else None
    )
    ua_valid = (
        ua_reg is not None
        and len(indoor_points) >= 20
        and (ua_reg.get("k") or 0) > 0
        and ua_reg.get("rel_se") is not None
        and float(ua_reg["rel_se"]) <= 0.3
    )
    setv(
        "ua",
        _round(float(ua_reg["k"]) * 1000 / 24, 1) if ua_valid and ua_reg else None,
        underlag=len(indoor_points),
        krav_underlag=20,
        r2_procent=_round((ua_reg.get("r2") or 0) * 100, 1) if ua_reg else None,
        relativt_medelfel_procent=_round((ua_reg.get("rel_se") or 0) * 100, 1) if ua_reg else None,
        enhet="W/K",
        status="ok" if ua_valid else "innetemperaturunderlag saknas eller för osäkert",
    )

    # Åtgärdsjämförelse (dagvis), endast med tillräckligt och säkert underlag.
    measure = sorted(d for d in measure_dates if _parse_date(d))[-1:] or []
    after_rows: list[DayPoint] = []
    before_rows: list[DayPoint] = []
    comparison = None
    if measure:
        measure_day = _parse_date(measure[0])
        after_rows = [p for p in hela if p.day >= measure_day and (p.dd or 0) > 0]
        if after_rows:
            same_period = [by_day.get(calendar_last_year(p.day)) for p in after_rows]
            if all(p is not None for p in same_period):
                before_rows = [p for p in same_period if p is not None]
                comparison = "samma period förra året"
            else:
                before_rows = [p for p in hela if p.day < measure_day and (p.dd or 0) > 0]
                comparison = "alla kalla dygn före åtgärden"
        rf = _regression(before_rows) if len(before_rows) >= 30 else None
        re = _regression(after_rows) if len(after_rows) >= 20 else None
        reliable = (
            rf is not None
            and re is not None
            and (rf.get("r2") or 0) >= 0.6
            and (re.get("r2") or 0) >= 0.6
            and any((p.dd or 0) >= 18 for p in before_rows)
            and any((p.dd or 0) >= 18 for p in after_rows)
            and (rf.get("k") or 0) > 0
        )
        if reliable and rf and re:
            saving = ((rf["k"] or 0) - (re["k"] or 0)) * normal_degree_days
            setv(
                "besparing_kwh",
                _round(saving, 0),
                atgardsdatum=measure_day.isoformat(),
                jamfor_med=comparison,
                k_fore=_round(rf["k"], 3),
                k_efter=_round(re["k"], 3),
                dygn_fore=len(before_rows),
                dygn_efter=len(after_rows),
                r2_fore=_round((rf.get("r2") or 0) * 100, 1),
                r2_efter=_round((re.get("r2") or 0) * 100, 1),
                normalgraddagar=normal_degree_days,
                status="ok",
            )
            values["besparing_kr"] = _round(saving * price_per_kwh, 0)
            attrs["besparing_kr"] = dict(attrs["besparing_kwh"], pris_per_kwh=price_per_kwh)
        else:
            setv("besparing_kwh", None, atgardsdatum=measure_day.isoformat(), status="underlag saknas")
            setv("besparing_kr", None, atgardsdatum=measure_day.isoformat(), status="underlag saknas")
    else:
        setv("besparing_kwh", None, status="inget åtgärdsdatum")
        setv("besparing_kr", None, status="inget åtgärdsdatum")

    # Timvis modell: EMA-väder, kWh per gradtimme -> kWh per graddygnsekvivalent.
    eff_temp = effective_temperatures(hourly_temp, tau)
    start_hour = fetched_at - timedelta(hours=fast_days * 24)
    weather30: list[dict[str, float | datetime]] = []
    for at in sorted(eff_temp):
        if at < start_hour or at > fetched_at:
            continue
        raw_t = hourly_temp[at]
        gt = max(0.0, threshold - eff_temp[at])
        gt_raw = max(0.0, threshold - raw_t)
        if gt > 0:
            weather30.append({"at": at, "gt": gt, "gt_raw": gt_raw})
    hourly_cold: list[tuple[float, float]] = []
    hours_with_data = 0
    for at, row in hourly.items():
        kwh = row.get("kwh")
        if kwh is None or at < start_hour or at > fetched_at or at not in eff_temp:
            continue
        hours_with_data += 1
        gt = max(0.0, threshold - eff_temp[at])
        if gt > 0 and kwh > 0:
            hourly_cold.append((gt, float(kwh)))
    hr = linreg(hourly_cold) if len(hourly_cold) >= min_hours else None
    hr_unc = 1.96 * hr["rel_se"] if hr and hr.get("rel_se") is not None else None
    hourly_valid = hr is not None and (hr.get("k") or 0) > 0 and hr_unc is not None and hr_unc <= 0.5
    setv(
        "gradtimmar30",
        _round(sum(w["gt_raw"] for w in weather30), 1) if weather30 else None,
        kalla_timmar=len(weather30),
        timmar_med_forbrukning=hours_with_data,
        gradtimmar_modell=_round(sum(w["gt"] for w in weather30), 1) if weather30 else None,
        graddagar_ekvivalent=_round(sum(w["gt_raw"] for w in weather30) / 24, 1) if weather30 else None,
        medeltemp=_round(sum(hourly_temp[w["at"]] for w in weather30) / len(weather30), 1) if weather30 else None,
        tidskonstant=tau,
    )
    setv(
        "k_timvis_30d",
        _round((hr["k"] or 0) * 24, 3) if hourly_valid and hr else None,
        underlag_timmar=len(hourly_cold),
        r2_procent=_round((hr.get("r2") or 0) * 100, 1) if hr else None,
        osakerhet_procent=_round(hr_unc * 100, 1) if hr_unc is not None else None,
        kwh_per_gradtimme=_round(hr["k"], 4) if hr else None,
        tidskonstant=tau,
        status="ok" if hourly_valid else "för få/säkra kalla timmar",
    )

    # Åtgärd timvis: samma kalenderperiod i fjol, föregående åtgärdsperiod eller allt före.
    measure_all = sorted(d for d in (_parse_date(x) for x in measure_dates) if d)
    hourly_saving = None
    if len(measure_all) >= 1 and hourly_cold:
        latest_measure = measure_all[-1]
        previous_measure = measure_all[-2] if len(measure_all) > 1 else None
        cold_hours: list[tuple[datetime, float, float]] = []
        for at, row in hourly.items():
            kwh = row.get("kwh")
            if kwh is None or at not in eff_temp or kwh <= 0:
                continue
            gt = max(0.0, threshold - eff_temp[at])
            if gt > 0:
                cold_hours.append((at, gt, float(kwh)))
        after_h = [p for p in cold_hours if p[0].astimezone(tz).date() >= latest_measure]
        before_h: list[tuple[datetime, float, float]] = []
        comparison = "alla kalla timmar före åtgärden"
        if previous_measure:
            between = [p for p in cold_hours if previous_measure <= p[0].astimezone(tz).date() < latest_measure]
            if len(between) >= min_hours * 2:
                before_h = between
                comparison = "perioden mellan de två senaste åtgärderna"
        if not before_h and after_h:
            same_period_days = {calendar_last_year(p[0].astimezone(tz).date()) for p in after_h}
            same_period = [p for p in cold_hours if p[0].astimezone(tz).date() in same_period_days]
            if same_period:
                before_h = same_period
                comparison = "samma period förra året"
        if not before_h:
            before_h = [p for p in cold_hours if p[0].astimezone(tz).date() < latest_measure]
        rf = linreg([(p[1], p[2]) for p in before_h]) if len(before_h) >= min_hours else None
        re = linreg([(p[1], p[2]) for p in after_h]) if len(after_h) >= min_hours else None
        if (
            rf
            and re
            and (rf["k"] or 0) > 0
            and (re["k"] or 0) > 0
            and rf.get("se_k") is not None
            and re.get("se_k") is not None
        ):
            diff_se = math.hypot(rf["se_k"], re["se_k"]) * 2
            diff_k = rf["k"] - re["k"]
            if abs(diff_k) > 1.96 * diff_se:
                hourly_saving = diff_k * 24 * normal_degree_days
                setv(
                    "besparing_timvis_kwh",
                    _round(hourly_saving, 0),
                    atgardsdatum=latest_measure.isoformat(),
                    jamfor_med=comparison,
                    k_fore=_round(rf["k"] * 24, 3),
                    k_efter=_round(re["k"] * 24, 3),
                    timmar_fore=len(before_h),
                    timmar_efter=len(after_h),
                    r2_fore=_round((rf["r2"] or 0) * 100, 1),
                    r2_efter=_round((re["r2"] or 0) * 100, 1),
                    osakerhet_procent=_round(1.96 * diff_se / rf["k"] * 100, 1),
                    normalgraddagar=normal_degree_days,
                    status="ok",
                )
                values["besparing_timvis_kr"] = _round(hourly_saving * price_per_kwh, 0)
                attrs["besparing_timvis_kr"] = dict(attrs["besparing_timvis_kwh"], pris_per_kwh=price_per_kwh)
    if hourly_saving is None:
        setv("besparing_timvis_kwh", None, status="underlag saknas eller inte statistiskt säker")
        setv("besparing_timvis_kr", None, status="underlag saknas eller inte statistiskt säker")

    # Realtid (avräknad timme, aldrig påhittad nolla).
    realtime = realtime or {}
    energitime = realtime.get("time")
    realtime_fresh = bool(realtime.get("fresh"))
    realtime_status = "ok" if realtime_fresh else "gammalt värde: senaste avräknade timmen är inte aktuell"
    setv(
        "effekt",
        realtime.get("power"),
        avraknad_timme=energitime.isoformat() if isinstance(energitime, datetime) else None,
        alder_timmar=_round(realtime.get("age_hours"), 1),
        aktuell=realtime_fresh,
        upplosning_kwh_per_timme=1,
        medeleffekt_senaste_dygn_kw=(_round(sum(p.kwh for p in last30 if p.day == latest) / 24, 2) if last30 else None),
        status=realtime_status if realtime.get("power") is not None else "ingen avräknad timme",
    )
    setv(
        "flode",
        realtime.get("flow"),
        avraknad_timme=energitime.isoformat() if isinstance(energitime, datetime) else None,
        alder_timmar=_round(realtime.get("age_hours"), 1),
        aktuell=realtime_fresh,
        status=realtime_status if realtime.get("flow") is not None else "ingen avräknad timme",
    )
    setv(
        "avkylning",
        realtime.get("qw"),
        avraknad_timme=energitime.isoformat() if isinstance(energitime, datetime) else None,
        alder_timmar=_round(realtime.get("age_hours"), 1),
        aktuell=realtime_fresh,
        status=realtime_status if realtime.get("qw") is not None else "ingen avräknad timme",
    )
    setv(
        "energidata",
        energitime if isinstance(energitime, datetime) else None,
        alder_timmar=_round(realtime.get("age_hours"), 1),
    )
    setv("alder", _round(realtime.get("age_hours"), 1))
    setv("senast", fetched_at)
    setv(
        "matvarde",
        datetime.combine(latest, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=12) if latest else None,
    )

    return {"values": values, "attrs": attrs, "latest_day": latest, "model": model}


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
