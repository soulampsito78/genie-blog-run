"""Regression for the Today market prose shown in the customer email."""

import pytest

from main import stabilize_today_genie_validation_fields
from product_surface_contract import PRODUCT_SURFACE_DIAGNOSTIC_KEY, prepare_final_customer_copy
from renderers import render_email_html
from today_claim_context import SESSION_CAUSALITY


def _slot(day, change, status="settled"):
    return {"market_date": day, "change_pct": change, "observation_status": status}


def _runtime():
    return {
        "target_date": "2026-12-16",
        "korea_japan_indices": {"indices": {
            "KOSPI": _slot("2026-12-15", -2.36),
            "KOSDAQ": _slot("2026-12-15", 0.86),
            "NIKKEI": _slot("2026-12-15", -0.83),
        }},
        "overnight_us_market": {"indices": {
            "SPX": _slot("2026-12-15", -1.30),
            "NASDAQ": _slot("2026-12-15", -0.87),
            "DJI": _slot("2026-12-15", -1.62),
        }},
    }


def _repair(runtime):
    # Wrong direction activates the same pre-validation repair used by generation.
    return stabilize_today_genie_validation_fields({
        "title": "시장 브리핑", "summary": "코스피는 상승했습니다.",
        "market_setup": "코스피는 상승했습니다.", "key_watchpoints": [],
        "closing_message": "오늘 수급을 확인합니다.",
    }, runtime)


def test_repair_and_customer_email_keep_venues_separate():
    runtime = _runtime()
    data = _repair(runtime)
    output = render_email_html("today_genie", data)
    assert "같은 세션" not in output
    assert "한국 증시 2026-12-15 현지 마감" in output
    assert "일본 증시 2026-12-15 현지 마감" in output
    assert "미국 증시 2026-12-15 현지 마감" in output
    for value in ("코스피(-2.36%)", "코스닥(+0.86%)", "니케이(-0.83%)", "나스닥(-0.87%)"):
        assert value in output
    inspected = prepare_final_customer_copy("today_genie", data, source_input=runtime)
    assert SESSION_CAUSALITY not in inspected[PRODUCT_SURFACE_DIAGNOSTIC_KEY]["issue_codes"]


def test_different_dates_and_unknown_date_are_not_borrowed_from_other_markets():
    runtime = _runtime()
    runtime["korea_japan_indices"]["indices"]["NIKKEI"]["market_date"] = "2026-12-11"
    runtime["overnight_us_market"]["indices"]["SPX"]["market_date"] = None
    result = _repair(runtime)["market_setup"]
    assert "일본 증시 2026-12-11 현지 마감 기준 등락률은 니케이(-0.83%)" in result
    assert "미국 증시 마감 기준 등락률은 S&P 500(-1.30%)" in result
    assert "미국 증시 2026-12-15 현지 마감 기준 등락률은 나스닥(-0.87%)" in result


def test_unsettled_observation_does_not_enter_repaired_prose():
    runtime = _runtime()
    runtime["korea_japan_indices"]["indices"]["NIKKEI"]["observation_status"] = "unsettled_session"
    assert "니케이(-0.83%)" not in _repair(runtime)["market_setup"]


@pytest.mark.parametrize("text", [
    "코스닥은 상승했습니다. 같은 세션에서 코스피와 S&P 500은 하락했습니다.",
    "동일한 세션에서 니케이와 나스닥은 하락했습니다.",
])
def test_surface_review_catches_cross_market_same_session_claim(text):
    output = prepare_final_customer_copy("today_genie", {"market_setup": text}, source_input={})
    assert SESSION_CAUSALITY in output[PRODUCT_SURFACE_DIAGNOSTIC_KEY]["issue_codes"]


@pytest.mark.parametrize("text", [
    "한국 증시는 먼저 마감했습니다. 이후 미국 증시는 하락했습니다.",
    "코스피와 코스닥은 같은 세션에서 하락했습니다. 미국 증시는 이후 마감했습니다.",
    "코스피와 나스닥은 같은 세션이 아닙니다.",
])
def test_surface_review_leaves_separate_or_single_market_sessions_alone(text):
    output = prepare_final_customer_copy("today_genie", {"market_setup": text}, source_input={})
    assert SESSION_CAUSALITY not in output[PRODUCT_SURFACE_DIAGNOSTIC_KEY]["issue_codes"]
