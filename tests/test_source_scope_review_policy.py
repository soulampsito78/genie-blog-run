from datetime import datetime
from zoneinfo import ZoneInfo
import pytest

from publication_review_policy import source_scope_manual_review_eligible, is_harmless_editorial_code
from customer_review_confirmation import today_delegated_warning_eligible
from delegated_gate import validate_automatic_qa_producer, GateError
from delegated_review import validate_candidate_preflight, evaluate_shadow_review, CandidatePreflightError
from tests.test_delegated_review_shadow import case as shadow_case
from hashlib import sha256
import copy
import json

NOW = datetime(2026, 11, 26, 6, 20, tzinfo=ZoneInfo("Asia/Seoul"))
CODE = "customer_surface_session_causality_unverified"


def meta():
    return dict(run_id="20261126_060542_today_genie_0748f23f", mode="today_genie", target_date="2026-11-26",
        response_status=200, validation_result="pass", runtime_safety_status="RUNTIME_SAFETY_PASS",
        customer_surface_status="PRODUCT_REVIEW_REQUIRED", issue_codes=[CODE], product_surface_issue_codes=[CODE])


def test_source_warning_enters_independent_review_and_never_automatic_pass():
    row = meta()
    assert source_scope_manual_review_eligible(row, now=NOW)
    assert today_delegated_warning_eligible(row, now=NOW)
    assert not is_harmless_editorial_code(CODE)
    with pytest.raises(GateError):
        validate_automatic_qa_producer(row)


@pytest.mark.parametrize("code", ["unknown", "rights_unverified", "customer_surface_numeric_mismatch", "privacy_failure"])
def test_unrelated_unknown_and_security_findings_do_not_enter_source_review(code):
    row = meta()
    row["issue_codes"].append(code)
    assert not source_scope_manual_review_eligible(row, now=NOW)


def test_nested_unknown_cannot_hide_behind_ui_lists():
    row = meta()
    row["runtime_validation_check"] = {"issue_details": [{"code": "rights_unverified"}]}
    assert not source_scope_manual_review_eligible(row, now=NOW)


@pytest.mark.parametrize("field,value", [("runtime_safety_status", "RUNTIME_SAFETY_FAIL"),
    ("validation_result", "fail"), ("target_date", "2026-11-25")])
def test_safety_first_pass_and_freshness_remain_required(field, value):
    row = meta(); row[field] = value
    assert not source_scope_manual_review_eligible(row, now=NOW)


def corrected_keysuri_natural():
    return {
        "run_id": "20261126_153000_keysuri_korea_tech_abcdef12",
        "mode": "keysuri_korea_tech", "target_date": "2026-11-26",
        "response_status": None, "execution_class": "natural_scheduled",
        "validation_result": "pass", "runtime_safety_status": "RUNTIME_SAFETY_PASS",
        "artifact_status": "emailed", "artifact_storage_durable": True,
        "email_sent": True, "owner_email_delivery_status": "smtp_accepted",
        "reader_surface_enforced": True, "reader_surface_complete": True,
        "unknown_issue_codes": [],
        "copy_review_required": True, "original_copy_revision": {"owner_mail_state": "SMTP_ACCEPTED"},
        "safety_verdict": "SAFE", "editorial_verdict": "READY",
        "customer_surface_status": "PRODUCT_REVIEW_REQUIRED",
        "product_surface_issue_codes": ["customer_surface_claim_scope_unverified"],
        "product_surface_blocking_issue_codes": ["customer_surface_claim_scope_unverified"],
        "issue_codes": ["keysuri_korean_connector_ellipsis_repaired", "keysuri_korean_repeated_token_repaired"],
        "repaired_issue_codes": ["keysuri_korean_connector_ellipsis_repaired", "keysuri_korean_repeated_token_repaired"],
        "visible_text_quality_issue_codes": ["keysuri_korean_connector_ellipsis_repaired", "keysuri_korean_repeated_token_repaired"],
        "visible_text_quality_status": "pass", "visible_text_ellipsis_repaired": True,
        "visible_text_repeated_token_repaired": True,
        "repair_history": [{"before": "x.. y", "after": "x y"}],
    }


def test_corrected_keysuri_natural_warning_enters_only_independent_review():
    row = corrected_keysuri_natural()
    original = copy.deepcopy(row)
    assert source_scope_manual_review_eligible(row, now=NOW)
    assert row == original
    with pytest.raises(GateError, match="AUTOMATIC_QA_STALE_AFTER_COPY_EDIT"):
        validate_automatic_qa_producer(row)


@pytest.mark.parametrize("field,value", [
    ("response_status", 500), ("execution_class", "manual"),
    ("artifact_status", "stored"), ("artifact_storage_durable", False),
    ("email_sent", False), ("owner_email_delivery_status", "unknown"),
    ("reader_surface_complete", False), ("copy_review_required", False),
    ("unknown_issue_codes", ["unclassified_problem"]),
    ("original_copy_revision", {"owner_mail_state": "UNKNOWN"}),
    ("visible_text_quality_status", "block"), ("visible_text_ellipsis_repaired", False),
    ("visible_text_repeated_token_repaired", False), ("repaired_issue_codes", []),
    ("visible_text_quality_issue_codes", []), ("repair_history", []),
    ("runtime_safety_status", "RUNTIME_SAFETY_FAIL"), ("safety_verdict", "UNSAFE"),
])
def test_corrected_keysuri_warning_stays_blocked_if_required_evidence_missing(field, value):
    row = corrected_keysuri_natural(); row[field] = value
    assert not source_scope_manual_review_eligible(row, now=NOW)


@pytest.mark.parametrize("code", ["rights_unverified", "privacy_failure", "unknown",
                                  "keysuri_korean_connector_ellipsis_blocked"])
def test_corrected_keysuri_warning_never_masks_other_failures(code):
    row = corrected_keysuri_natural(); row["issue_codes"].append(code)
    assert not source_scope_manual_review_eligible(row, now=NOW)


def test_corrected_keysuri_exact_artifact_preflight_still_needs_review_evidence():
    row = corrected_keysuri_natural()
    candidate, review = shadow_case("keysuri_korea_tech")
    candidate.update(run_id=row["run_id"], publication_date="2026-11-26",
                     artifact_metadata=row, customer_surface_status="PRODUCT_REVIEW_REQUIRED")
    candidate["artifact_sha256"] = sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    now = datetime(2026, 11, 26, 6, 20, tzinfo=ZoneInfo("Asia/Seoul"))
    validate_candidate_preflight(candidate, now=now, allow_today_warning=False)
    assert evaluate_shadow_review(candidate, None, now=now)["verdict"] == "REVIEW_UNAVAILABLE"
    corrupted = copy.deepcopy(candidate); corrupted["artifact_metadata"]["email_sent"] = False
    with pytest.raises(CandidatePreflightError, match="ARTIFACT_METADATA_BINDING_MISMATCH"):
        validate_candidate_preflight(corrupted, now=now, allow_today_warning=False)
