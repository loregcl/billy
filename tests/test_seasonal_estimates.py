"""Seasonal estimates for bill types: manual monthly profile, same month of the
previous year from history, and a price adjustment from a given month."""
import pytest
from test_bill_placeholders import manager, run  # noqa: F401
from test_liquidity_projection import accounts

# Monthly electricity bills of 2025 (April and October missing). December is an
# out-of-scale bill and is excluded from estimates.
BILLS_2025 = {1: 176.22, 2: 251.11, 3: 597.42, 5: 253.94, 6: 370.75, 7: 130.31,
              8: 274.42, 9: 151.67, 11: 249.10, 12: 599.98}


def load_history(manager, account_id):
    for month, amount in BILLS_2025.items():
        run(manager.async_add(year=2025, month=month, category_id="electricity", category_name=None,
                              amount=amount, paid=True, payment_date=f"2025-{month:02d}-20",
                              account_id=account_id, exclude_from_estimates=month == 12))


def set_profile(manager, **profile):
    category = manager.category("electricity")
    run(manager.async_update_category(
        "electricity", name=category["name"], interval_months=1, enabled=True,
        estimate_profile=profile))
    return manager.category("electricity")


def projection_by_month(manager):
    key = f"bill:{manager.category('electricity')['name']}"
    return {p["month"]: -p["breakdown"].get(key, 0)
            for p in manager.liquidity_projection(12, breakdown=True)["total"]["projection"]}


def test_without_profile_estimates_are_unchanged(manager, monkeypatch):
    checking, _ = accounts(manager, monkeypatch)
    load_history(manager, checking)
    flat = projection_by_month(manager)
    assert len(set(flat.values()) - {0}) == 1  # same estimate every month
    assert "estimate_profile" not in manager.category("electricity")


def test_seasonal_history_with_price_adjustment(manager, monkeypatch):
    checking, _ = accounts(manager, monkeypatch)
    load_history(manager, checking)
    base = projection_by_month(manager)["2026-10"]  # no October in history -> base estimate
    set_profile(manager, seasonal_history=True, adjust_percent=14.29, adjust_from="2027-01")
    months = projection_by_month(manager)
    assert months["2026-10"] == base                     # no same month: base, before the adjustment
    assert months["2026-11"] == 249.10                   # same month 2025, before the adjustment
    assert months["2026-12"] == base                     # December 2025 is excluded from estimates
    assert months["2027-01"] == pytest.approx(176.22 * 1.1429, abs=0.01)
    assert months["2027-03"] == pytest.approx(597.42 * 1.1429, abs=0.01)
    assert months["2027-04"] == pytest.approx(base * 1.1429, abs=0.02)  # no April: adjusted base


def test_manual_month_wins_over_history(manager, monkeypatch):
    checking, _ = accounts(manager, monkeypatch)
    load_history(manager, checking)
    monthly = [None] * 12
    monthly[3] = 300  # April
    monthly[10] = 260  # November
    set_profile(manager, seasonal_history=True, monthly=monthly, adjust_percent=10, adjust_from="2027-01")
    months = projection_by_month(manager)
    assert months["2026-11"] == 260                      # manual value, before the adjustment
    assert months["2027-04"] == pytest.approx(330, abs=0.01)
    assert months["2027-02"] == pytest.approx(251.11 * 1.10, abs=0.01)


def test_forecast_uses_the_same_seasonal_estimates(manager, monkeypatch):
    checking, _ = accounts(manager, monkeypatch)
    load_history(manager, checking)
    set_profile(manager, seasonal_history=True, adjust_percent=14.29, adjust_from="2027-01")
    months = projection_by_month(manager)
    name = manager.category("electricity")["name"]
    forecast = {row["key"]: row["categories"].get(name, 0) for row in manager.forecast(12)}
    assert forecast  # the panel forecast starts next month
    # panel forecast and liquidity projection agree month by month
    for key, amount in months.items():
        if key in forecast:
            assert forecast[key] == pytest.approx(amount, abs=0.01), key
    assert manager._category_estimate_for(manager.category("electricity"), [], 100.0, 2027, 1) == pytest.approx(114.29)


def test_profile_is_normalized_validated_and_removable(manager, monkeypatch):
    accounts(manager, monkeypatch)
    category = set_profile(manager, seasonal_history=False, monthly=["", 120, None], adjust_percent=0)
    assert category["estimate_profile"]["monthly"][:3] == [None, 120.0, None]
    assert len(category["estimate_profile"]["monthly"]) == 12
    with pytest.raises(ValueError):
        set_profile(manager, monthly=[-5])
    with pytest.raises(ValueError):
        set_profile(manager, adjust_percent=5, adjust_from="2027-13")
    category = set_profile(manager, seasonal_history=False, monthly=[], adjust_percent=0)
    assert "estimate_profile" not in category
    # an unchanged update (estimate_profile not sent) keeps the profile
    set_profile(manager, seasonal_history=True)
    current = manager.category("electricity")
    run(manager.async_update_category("electricity", name=current["name"], interval_months=1, enabled=True))
    assert manager.category("electricity")["estimate_profile"]["seasonal_history"] is True


def test_profile_survives_save_and_load(manager, monkeypatch):
    accounts(manager, monkeypatch)
    set_profile(manager, seasonal_history=True, adjust_percent=14.29, adjust_from="2027-01")
    run(manager._save())
    run(manager.async_load())
    assert manager.category("electricity")["estimate_profile"] == {
        "seasonal_history": True, "monthly": [None] * 12, "adjust_percent": 14.29, "adjust_from": "2027-01"}


def test_manual_profile_without_history_projects_only_its_months(manager, monkeypatch):
    accounts(manager, monkeypatch)
    category = run(manager.async_add_category(name="TARI", interval_months=3))
    monthly = [None] * 12
    for month in (2, 5, 8, 11):  # quarterly instalments
        monthly[month - 1] = 120
    run(manager.async_update_category(category["id"], name="TARI", interval_months=3, enabled=True,
                                      estimate_profile={"monthly": monthly, "adjust_percent": 5,
                                                        "adjust_from": "2027-01"}))
    key = "bill:TARI"
    months = {p["month"]: -p["breakdown"].get(key, 0)
              for p in manager.liquidity_projection(12, breakdown=True)["total"]["projection"]}
    assert months["2026-11"] == 120                         # before the adjustment
    assert months["2027-02"] == pytest.approx(126)          # +5% from January 2027
    assert months["2027-05"] == pytest.approx(126)
    assert months["2027-08"] == pytest.approx(126)
    assert all(v == 0 for m, v in months.items() if m not in {"2026-11", "2027-02", "2027-05", "2027-08"})
    forecast = {row["key"]: row["categories"].get("TARI", 0) for row in manager.forecast(12)}
    assert forecast["2027-02"] == pytest.approx(126) and forecast["2027-01"] == 0


def test_without_profile_and_history_nothing_is_projected(manager, monkeypatch):
    accounts(manager, monkeypatch)
    run(manager.async_add_category(name="Acqua test", interval_months=4))
    months = manager.liquidity_projection(12, breakdown=True)["total"]["projection"]
    assert all("bill:Acqua test" not in p["breakdown"] for p in months)


def test_first_real_bill_switches_back_to_history(manager, monkeypatch):
    checking, _ = accounts(manager, monkeypatch)
    category = run(manager.async_add_category(name="Acqua test", interval_months=4))
    monthly = [None] * 12
    monthly[0] = monthly[4] = monthly[8] = 90
    run(manager.async_update_category(category["id"], name="Acqua test", interval_months=4, enabled=True,
                                      estimate_profile={"monthly": monthly}))
    run(manager.async_add(year=2026, month=9, category_id=category["id"], category_name=None, amount=80,
                          paid=True, payment_date="2026-09-20", account_id=checking))
    months = {p["month"]: -p["breakdown"].get("bill:Acqua test", 0)
              for p in manager.liquidity_projection(12, breakdown=True)["total"]["projection"]}
    # cadence from the September bill: January and May; January has a manual amount
    assert months["2027-01"] == 90 and months["2027-05"] == 90
    assert months["2026-10"] == 0 and months["2026-11"] == 0
