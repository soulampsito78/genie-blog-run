"""Regression checks from the 12/14 source-fidelity failures; no model calls."""
import pytest
from keysuri_prompt_input import _generation_instructions
from prompts import build_full_prompt, build_top3_extraction_prompt
from product_surface_contract import prepare_final_customer_copy, PRODUCT_SURFACE_DIAGNOSTIC_KEY
from source_claim_scope import CLAIM_SCOPE_UNVERIFIED
from today_genie_top3_assembly import canonical_news_id
from tests.test_source_claim_scope_20261125 import source_input, inspect


def today_issue(headline, source_headline="Trump expected to sign Vietnam trade deal"):
    source = {"headline": source_headline, "url": "https://example.com/a"}
    payload = {"key_watchpoints": [{"news_id": canonical_news_id(source), "headline": headline, "detail": "관련 뉴스입니다."}]}
    result = prepare_final_customer_copy("today_genie", payload, source_input={"top_market_news": [source]})
    assert result["key_watchpoints"] == payload["key_watchpoints"]
    return result[PRODUCT_SURFACE_DIAGNOSTIC_KEY]["issue_codes"]


@pytest.mark.parametrize("headline,flag", [
    ("트럼프, G20서 베트남 무역협정 체결", True),
    ("트럼프, 베트남 무역협정 서명 예정", False),
    ("베트남 무역협정 체결 여부 미확인", False),
])
def test_expected_signing_is_not_a_completed_deal(headline, flag):
    assert (CLAIM_SCOPE_UNVERIFIED in today_issue(headline)) is flag


def test_signed_source_does_not_become_a_future_only_claim():
    assert CLAIM_SCOPE_UNVERIFIED not in today_issue("양국 무역협정 체결", "Vietnam trade agreement was signed")


def test_global_denial_is_required_only_when_the_bound_source_supplies_one():
    source = source_input("Chip smuggling investigation", "Company denied the allegations of illegal export.")
    assert CLAIM_SCOPE_UNVERIFIED in inspect("수출 우회 의혹이 제기됐습니다.", source)["issue_codes"]
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("수출 우회 의혹이 제기됐으며 회사는 의혹을 부인했습니다.", source)["issue_codes"]
    source = source_input("Chip smuggling investigation", "Authorities report an alleged illegal export.")
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("수출 우회 의혹이 제기됐습니다.", source)["issue_codes"]



def test_denial_from_another_article_cannot_satisfy_or_trigger_selected_card():
    source = source_input("Chip smuggling investigation", "Company denied allegations of illegal export.")
    source["source_pack"]["sources"][0]["snippet"] = "An unrelated organisation denied a separate allegation."
    result = inspect("수출 우회 의혹이 제기됐습니다.", source)
    assert CLAIM_SCOPE_UNVERIFIED in result["issue_codes"]
    unrelated = source_input("Chip smuggling investigation", "Alleged illegal export.")
    unrelated["source_pack"]["sources"][0]["snippet"] = "An unrelated organisation denied a separate allegation."
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("수출 우회 의혹이 제기됐습니다.", unrelated)["issue_codes"]


def test_no_denial_warning_if_the_visible_card_does_not_discuss_the_allegation():
    source = source_input("Chip smuggling investigation", "Company denied the allegations of illegal export.")
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("이 회사는 기술 연구를 진행합니다.", source)["issue_codes"]



def test_denials_of_two_named_parties_do_not_substitute_for_each_other():
    source = source_input("Chip export investigation", "Megaspeed denied the allegation. NVIDIA denied the allegation of illegal export.")
    bad = inspect("불법 반출 의혹이 제기됐고 메가스피드는 이를 부인했습니다.", source)
    assert CLAIM_SCOPE_UNVERIFIED in bad["issue_codes"]
    good = inspect("불법 반출 의혹에 메가스피드와 엔비디아는 각각 부인했습니다.", source)
    assert CLAIM_SCOPE_UNVERIFIED not in good["issue_codes"]


def test_regional_exception_is_not_global_removal():
    source = source_input("WhatsApp changes", "WhatsApp access changes, except Europe, Brazil and Turkey.")
    assert CLAIM_SCOPE_UNVERIFIED in inspect("왓츠앱 서비스가 전 세계에서 종료됩니다.", source)["issue_codes"]
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("왓츠앱은 일부 지역에서 중단되고 유럽·브라질·튀르키예는 유지됩니다.", source)["issue_codes"]


def test_people_range_is_preserved_and_unrelated_numbers_do_not_trigger():
    source = source_input("Research organisation", "The group employs 60 to 70 people.")
    assert CLAIM_SCOPE_UNVERIFIED in inspect("해당 단체는 60명을 고용합니다.", source)["issue_codes"]
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("해당 단체는 60~70명을 고용합니다.", source)["issue_codes"]
    assert CLAIM_SCOPE_UNVERIFIED not in inspect("60개국에서 연구합니다.", source)["issue_codes"]


def test_today_prompt_entrypoints_preserve_factual_qualifications():
    source = {"target_date": "2026-12-14", "top_market_news": []}
    for prompt in (build_top3_extraction_prompt(source), build_full_prompt("today_genie", source)):
        for phrase in ("예정·검토·제안·지원", "당사자 반론·부인", "60~70명을 60명", "서로 다른 기사의 주체"):
            assert phrase in prompt


def test_keysuri_both_prompt_paths_have_material_caveat_and_scope_rules():
    from keysuri_generation_prompt import build_keysuri_generation_prompt, build_keysuri_generation_prompt_compact
    source = source_input("Selected title", "Selected source")
    source["generation_instructions"] = _generation_instructions("keysuri_global_tech", "global", "글로벌 TOP 5")
    for builder in (build_keysuri_generation_prompt, build_keysuri_generation_prompt_compact):
        prompt = builder(source)
        for phrase in ("material denials", "regional exceptions", "60-70 people is not 60 people", "another company"):
            assert phrase in prompt
