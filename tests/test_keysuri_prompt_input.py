"""Tests for Kee-Suri staged prompt input composer."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from keysuri_news_contract import NEWS_SCOPE_GLOBAL, NEWS_SCOPE_KOREA, SECTION_TOP5_GLOBAL, SECTION_TOP5_KOREA
from keysuri_prompt_input import OUTPUT_CONTRACT, build_keysuri_prompt_input
from keysuri_source_gate import GateResult, GateIssue
from owner_review_exposure_log_store import append_owner_review_exposure
from sent_news_log_store import append_or_upsert_sent_news

_REPO = Path(__file__).resolve().parent.parent


def _load_pack(name: str) -> dict:
    path = _REPO / "ops" / "feeds" / name
    return json.loads(path.read_text(encoding="utf-8"))


def _minimal_claim(claim_id: str, *, category: str = "policy") -> dict:
    return {
        "claim_id": claim_id,
        "statement": f"Staged example statement for {claim_id}.",
        "claim_type": "general",
        "source_ids": ["s1"],
        "confidence_label": "reported",
        "category": category,
        "headline": f"Headline {claim_id}",
        "summary": f"Summary {claim_id}",
        "why_it_matters": "Staged why it matters.",
        "business_implication": "Staged business implication.",
    }


def _minimal_pack(program_id: str, claims: list[dict]) -> dict:
    return {
        "program_id": program_id,
        "generated_at": "2026-06-04T10:00:00+09:00",
        "notes": "Test pack",
        "sources": [
            {
                "source_id": "s1",
                "source_name": "Example",
                "source_url": "https://example.com/source/test",
                "source_tier": "T2_TIER1_WIRE",
                "fetched_at": "2026-06-04T10:00:00+09:00",
            }
        ],
        "claims": claims,
    }


def _distinct_global_pack(num: int) -> dict:
    """A global pack of ``num`` distinct sources/claims, ranked c1..cN, so cross-day
    dedup-then-replace behaviour is deterministic (no diversity caps triggered)."""
    sources = [
        {
            "source_id": f"s{i}",
            "source_name": f"Source {i}",
            "source_url": f"https://source-{i}.example.com/news/{i}",
            "source_tier": "T2_TIER1_WIRE",
            "fetched_at": "2026-06-04T10:00:00+09:00",
        }
        for i in range(1, num + 1)
    ]
    claims = [
        {
            "claim_id": f"c{i}",
            "statement": f"Distinct global tech headline {i}",
            "claim_type": "general",
            "source_ids": [f"s{i}"],
            "confidence_label": "reported",
            "category": "policy",
            "headline": f"Distinct global tech headline {i}",
            "summary": f"Summary {i}",
            "why_it_matters": f"Why {i}",
            "business_implication": f"Business implication {i}",
        }
        for i in range(1, num + 1)
    ]
    return {
        "program_id": "keysuri_global_tech",
        "generated_at": "2026-06-04T10:00:00+09:00",
        "sources": sources,
        "claims": claims,
        "global_top5_selection": {
            "selected_source_ids": [f"s{i}" for i in range(1, 6)],
            "downstream_candidate_source_ids": [f"s{i}" for i in range(1, num + 1)],
        },
    }


class KeysuriPromptInputComposerTests(unittest.TestCase):
    def test_global_source_pack_ready_for_generation(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertEqual(result["prompt_status"], "ready_for_generation")
        self.assertEqual(result["prompt_profile"], "keysuri_global_tech_v1")

    def test_korea_source_pack_ready_for_generation(self) -> None:
        pack = _load_pack("keysuri_korea_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_korea_tech", pack)
        self.assertEqual(result["prompt_status"], "ready_for_generation")
        self.assertEqual(result["prompt_profile"], "keysuri_korea_tech_v1")

    def test_korea_prompt_preserves_scope_and_event_stage(self) -> None:
        result = build_keysuri_prompt_input("keysuri_korea_tech", _load_pack("keysuri_korea_sources.sample.json"))
        instructions = " ".join(result["generation_instructions"])
        for phrase in ("total energy demand into electricity demand",
                       "designation into certification",
                       "proposed investment into a completed payment",
                       "broad category label is not evidence"):
            self.assertIn(phrase, instructions)

    def test_top_5_news_has_exactly_five_items(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        items = result["top_5_news"]["items"]
        self.assertEqual(len(items), 5)

    def test_global_news_scope(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertEqual(result["news_scope"], NEWS_SCOPE_GLOBAL)
        self.assertEqual(result["top_5_news"]["news_scope"], NEWS_SCOPE_GLOBAL)

    def test_korea_news_scope(self) -> None:
        pack = _load_pack("keysuri_korea_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_korea_tech", pack)
        self.assertEqual(result["news_scope"], NEWS_SCOPE_KOREA)
        self.assertEqual(result["top_5_news"]["news_scope"], NEWS_SCOPE_KOREA)

    def test_global_forbids_korea_top5_heading(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertIn(SECTION_TOP5_KOREA, result["forbidden_outputs"])
        self.assertEqual(result["section_heading"], SECTION_TOP5_GLOBAL)

    def test_korea_forbids_global_top5_heading(self) -> None:
        pack = _load_pack("keysuri_korea_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_korea_tech", pack)
        self.assertIn(SECTION_TOP5_GLOBAL, result["forbidden_outputs"])
        self.assertEqual(result["section_heading"], SECTION_TOP5_KOREA)

    def test_forbids_top_3(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertTrue(any("TOP 3" in entry for entry in result["forbidden_outputs"]))

    def test_block_source_gate_raises_value_error(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        blocked = GateResult(
            verdict="block",
            issues=(
                GateIssue(
                    code="test_block",
                    message="Blocked for test",
                    severity="block",
                ),
            ),
        )
        with self.assertRaises(ValueError) as ctx:
            build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=blocked)
        self.assertIn("blocked", str(ctx.exception).lower())

    def test_insufficient_candidates_hold_review_required(self) -> None:
        pack = _minimal_pack(
            "keysuri_global_tech",
            [_minimal_claim("c1"), _minimal_claim("c2")],
        )
        gate = GateResult(verdict="pass", issues=())
        result = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)
        self.assertEqual(result["prompt_status"], "hold_review_required")
        self.assertIsNone(result["top_5_news"])
        self.assertEqual(result["top_5_selection_result"]["verdict"], "hold")

    def test_includes_source_gate_result(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertIn(result["source_gate_result"], ("pass", "hold"))

    def test_includes_top_5_selection_result(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertIn("verdict", result["top_5_selection_result"])

    def test_includes_fixed_section_labels(self) -> None:
        pack = _load_pack("keysuri_korea_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_korea_tech", pack)
        labels = result["fixed_section_labels"]
        self.assertEqual(labels["top_5_news"], SECTION_TOP5_KOREA)
        self.assertIn("deep_dive", labels)
        self.assertIn("one_line_checkpoint", labels)
        self.assertIn("closing_sources", labels)

    def test_output_contract(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertEqual(result["output_contract"], OUTPUT_CONTRACT)
        self.assertEqual(result["output_schema_summary"]["output_contract"], OUTPUT_CONTRACT)

    def test_surfaces_candidate_funnel_summary(self) -> None:
        sources = [
            {
                "source_id": f"s{i}",
                "source_name": f"Source {i}",
                "source_url": f"https://source-{i}.example.com/news",
                "source_tier": "T2_TIER1_WIRE",
                "fetched_at": "2026-06-04T10:00:00+09:00",
            }
            for i in range(1, 7)
        ]
        claims = [
            {
                "claim_id": f"c{i}",
                "statement": f"Distinct global tech headline {i}",
                "claim_type": "general",
                "source_ids": [f"s{i}"],
                "confidence_label": "reported",
                "category": "policy",
                "headline": f"Distinct global tech headline {i}",
                "summary": f"Summary {i}",
                "why_it_matters": f"Why {i}",
                "business_implication": f"Business implication {i}",
            }
            for i in range(1, 7)
        ]
        pack = {
            "program_id": "keysuri_global_tech",
            "generated_at": "2026-06-04T10:00:00+09:00",
            "sources": sources,
            "claims": claims,
            "global_top5_selection": {
                "selected_source_ids": ["s1", "s2", "s3", "s4", "s5"],
                "watchlist_source_ids": ["s6"],
                "downstream_candidate_source_ids": ["s1", "s2", "s3", "s4", "s5", "s6"],
            },
            "source_pack_funnel_summary": {
                "scored_candidate_count": 24,
                "scored_selected_count": 5,
                "scored_watchlist_count": 2,
                "scored_rejected_count": 17,
                "replacement_pool_count": 2,
            },
        }

        result = build_keysuri_prompt_input(
            "keysuri_global_tech",
            pack,
            gate_result=GateResult(verdict="pass", issues=()),
        )

        self.assertEqual(result["prompt_status"], "ready_for_generation")
        summary = result["candidate_funnel_summary"]
        self.assertEqual(summary["scored_candidate_count"], 24)
        self.assertEqual(summary["pre_diversity_candidate_count"], 6)
        self.assertEqual(summary["post_diversity_selected_count"], 5)


class KeysuriPromptInputExposureLogMergeTests(unittest.TestCase):
    """Owner-review exposure log must merge into the cross-day dedup read path
    alongside sent_news_log, without modifying run_sent_news_dedup_gate itself.
    """

    def setUp(self) -> None:
        self.sent_tmp = tempfile.TemporaryDirectory()
        self.exposure_tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(
            os.environ,
            {
                "GENIE_SENT_NEWS_LOG_PATH": str(Path(self.sent_tmp.name) / "sent_news_log.json"),
                "GENIE_OWNER_REVIEW_EXPOSURE_LOG_PATH": str(
                    Path(self.exposure_tmp.name) / "owner_review_exposure_log.json"
                ),
            },
            clear=False,
        )
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.sent_tmp.cleanup()
        self.exposure_tmp.cleanup()

    def test_surfaces_log_read_counters_when_both_logs_empty(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertEqual(result["sent_log_read_count"], 0)
        self.assertEqual(result["exposure_log_read_count"], 0)
        self.assertTrue(result["exposure_log_read_ok"])
        self.assertEqual(result["combined_recent_log_count"], 0)
        self.assertNotIn("exposure_log_read_error_code", result)

    def test_exposure_log_only_entry_is_soft_deduped_from_next_selection(self) -> None:
        """An item shown in yesterday's owner-review email is a soft duplicate."""
        pack = _load_pack("keysuri_global_sources.sample.json")
        baseline = build_keysuri_prompt_input("keysuri_global_tech", pack)
        first_item = baseline["top_5_news"]["items"][0]
        append_owner_review_exposure(
            run_id="prior-run",
            program_id="keysuri_global_tech",
            exposure_kind="owner_review_email",
            selected_items=[first_item],
        )
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertEqual(result["exposure_log_read_count"], 1)
        self.assertEqual(result["combined_recent_log_count"], result["sent_log_read_count"] + 1)
        selected_urls = {
            it.get("canonical_url") or it.get("url") for it in result["top_5_news"]["items"]
        }
        exposed_url = first_item.get("canonical_url") or first_item.get("url")
        funnel = result["candidate_funnel_summary"]
        # The exposure row IS consumed as a cross-day soft duplicate...
        self.assertGreater(funnel.get("dedup_removed_by_exposure_log_count"), 0)
        # ...but this sample pack is deliberately thin (7 claims), so honouring
        # the soft duplicate outright would drop the briefing below five. The
        # controlled backfill re-injects it and records that it did, rather than
        # collapsing the TOP5. Both halves of the layered contract are visible.
        self.assertTrue(result.get("exposure_dedup_backfill_used"))
        self.assertGreater(funnel.get("exposure_backfill_used_count"), 0)
        self.assertEqual(len(result["top_5_news"]["items"]), 5)
        self.assertIn(exposed_url, selected_urls)

    def test_combined_count_sums_both_logs(self) -> None:
        pack = _load_pack("keysuri_global_sources.sample.json")
        baseline = build_keysuri_prompt_input("keysuri_global_tech", pack)
        items = baseline["top_5_news"]["items"]
        append_owner_review_exposure(
            run_id="prior-run",
            program_id="keysuri_global_tech",
            exposure_kind="owner_review_email",
            selected_items=[items[0]],
        )
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertEqual(
            result["combined_recent_log_count"],
            result["sent_log_read_count"] + result["exposure_log_read_count"],
        )

    def test_read_failure_surfaces_error_code_but_does_not_crash(self) -> None:
        exposure_path = Path(os.environ["GENIE_OWNER_REVIEW_EXPOSURE_LOG_PATH"])
        exposure_path.parent.mkdir(parents=True, exist_ok=True)
        exposure_path.write_text("{not valid json", encoding="utf-8")
        pack = _load_pack("keysuri_global_sources.sample.json")
        result = build_keysuri_prompt_input("keysuri_global_tech", pack)
        self.assertFalse(result["exposure_log_read_ok"])
        self.assertEqual(result["exposure_log_read_error_code"], "JSONDecodeError")
        self.assertEqual(result["exposure_log_read_count"], 0)
        self.assertEqual(result["prompt_status"], "ready_for_generation")

    def test_korea_and_global_exposure_logs_do_not_cross_contaminate(self) -> None:
        global_pack = _load_pack("keysuri_global_sources.sample.json")
        global_items = build_keysuri_prompt_input("keysuri_global_tech", global_pack)["top_5_news"]["items"]
        append_owner_review_exposure(
            run_id="prior-global-run",
            program_id="keysuri_global_tech",
            exposure_kind="owner_review_email",
            selected_items=[global_items[0]],
        )
        korea_pack = _load_pack("keysuri_korea_sources.sample.json")
        korea_result = build_keysuri_prompt_input("keysuri_korea_tech", korea_pack)
        self.assertEqual(korea_result["exposure_log_read_count"], 0)

    def test_top_ranked_dup_in_sent_log_is_replaced_and_top5_stays_exactly_five(self) -> None:
        """A top-ranked selected candidate that matches the customer-sent log is
        removed from the FULL pool before selection and backfilled from candidate
        #6, so the TOP5 stays exactly 5 (regression for top_5_news_items_too_few=4)."""
        gate = GateResult(verdict="pass", issues=())
        pack = _distinct_global_pack(7)
        baseline = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)
        items = baseline["top_5_news"]["items"]
        self.assertEqual([it["news_id"] for it in items], ["c1", "c2", "c3", "c4", "c5"])

        append_or_upsert_sent_news(
            run_id="prior-sent-1",
            briefing_type="keysuri_global_tech",
            selected_items=[items[0]],  # c1 is now a customer-sent duplicate
        )
        result = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)

        self.assertEqual(result["prompt_status"], "ready_for_generation")
        out = result["top_5_news"]["items"]
        ids = [it["news_id"] for it in out]
        self.assertEqual(len(out), 5)
        self.assertNotIn("c1", ids)
        self.assertIn("c6", ids)  # 6th-ranked candidate pulled in as replacement
        funnel = result["candidate_funnel_summary"]
        self.assertEqual(funnel["candidate_count_before_dedup"], 7)
        self.assertEqual(funnel["cross_day_dedup_removed_count"], 1)
        self.assertEqual(funnel["candidate_count_after_dedup"], 6)
        self.assertEqual(funnel["post_diversity_selected_count"], 5)

    def test_two_top_dups_in_sent_log_replaced_from_candidate_six_and_seven(self) -> None:
        gate = GateResult(verdict="pass", issues=())
        pack = _distinct_global_pack(7)
        baseline = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)
        items = baseline["top_5_news"]["items"]

        append_or_upsert_sent_news(
            run_id="prior-sent-2a",
            briefing_type="keysuri_global_tech",
            selected_items=[items[0]],  # c1
        )
        append_or_upsert_sent_news(
            run_id="prior-sent-2b",
            briefing_type="keysuri_global_tech",
            selected_items=[items[1]],  # c2
        )
        result = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)

        self.assertEqual(result["prompt_status"], "ready_for_generation")
        out = result["top_5_news"]["items"]
        ids = [it["news_id"] for it in out]
        self.assertEqual(len(out), 5)
        self.assertNotIn("c1", ids)
        self.assertNotIn("c2", ids)
        self.assertIn("c6", ids)
        self.assertIn("c7", ids)
        self.assertEqual(result["candidate_funnel_summary"]["cross_day_dedup_removed_count"], 2)

    def test_insufficient_fresh_pool_after_sent_dedup_holds_without_prompting(self) -> None:
        """When hard sent-log dedup leaves fewer than 5 fresh candidates, the composer
        must hold (top_5_news=None, ready_for_generation NOT set) so the caller
        safe-fails before prompting Gemini — never emitting an under-count TOP5."""
        gate = GateResult(verdict="pass", issues=())
        pack = _distinct_global_pack(6)
        baseline = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)
        items = baseline["top_5_news"]["items"]

        append_or_upsert_sent_news(
            run_id="prior-sent-3a",
            briefing_type="keysuri_global_tech",
            selected_items=[items[0]],  # c1
        )
        append_or_upsert_sent_news(
            run_id="prior-sent-3b",
            briefing_type="keysuri_global_tech",
            selected_items=[items[1]],  # c2
        )
        result = build_keysuri_prompt_input("keysuri_global_tech", pack, gate_result=gate)

        self.assertEqual(result["prompt_status"], "hold_review_required")
        self.assertIsNone(result["top_5_news"])
        self.assertIn(
            "insufficient_fresh_candidates_after_dedup",
            result.get("prompt_hold_reason_codes", []),
        )
        self.assertEqual(result["candidate_funnel_summary"]["candidate_count_after_dedup"], 4)


class KeysuriKoreaScheduledExposureBackfillTests(unittest.TestCase):
    """Composer-level contract for layered cross-day memory.

    Owner-review exposure IS cross-day memory — it is the only exposure event
    the owner-review-first lifecycle normally produces. It is a SOFT duplicate:
    a scheduled run prefers genuinely fresh candidates, and may controlled-
    backfill exposed ones rather than collapsing below five. Customer-sent
    history stays a separate HARD block."""

    _SCHEDULED = "scheduled_service_full_run"

    def setUp(self) -> None:
        self.sent_tmp = tempfile.TemporaryDirectory()
        self.exposure_tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(
            os.environ,
            {
                "GENIE_SENT_NEWS_LOG_PATH": str(Path(self.sent_tmp.name) / "sent_news_log.json"),
                "GENIE_OWNER_REVIEW_EXPOSURE_LOG_PATH": str(
                    Path(self.exposure_tmp.name) / "owner_review_exposure_log.json"
                ),
            },
            clear=False,
        )
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.sent_tmp.cleanup()
        self.exposure_tmp.cleanup()

    def _claim(self, cid: str) -> dict:
        return {
            "claim_id": cid,
            "statement": f"Korea tech statement {cid}",
            "claim_type": "general",
            "source_ids": [f"s-{cid}"],
            "confidence_label": "reported",
            "primary_category": "korea_semiconductor",
            "category": "korea_semiconductor",
            "headline": f"Korea headline {cid}",
            "summary": f"Summary {cid}",
            "why_it_matters": f"Why {cid}",
            "business_implication": f"Biz impl {cid}",
        }

    def _source(self, cid: str) -> dict:
        return {
            "source_id": f"s-{cid}",
            "source_name": f"Outlet {cid}",
            "source_url": f"https://korea-{cid}.example.com/news/{cid}",
            "source_tier": "T2_TIER1_WIRE",
            "fetched_at": "2026-07-01T10:00:00+09:00",
        }

    def _pack(self, selected, backfill=()) -> dict:
        return {
            "program_id": "keysuri_korea_tech",
            "generated_at": "2026-07-01T10:00:00+09:00",
            "sources": [self._source(c) for c in selected],
            "claims": [self._claim(c) for c in selected],
            "backfill_sources": [self._source(c) for c in backfill],
            "backfill_claims": [self._claim(c) for c in backfill],
        }

    def _expose(self, items) -> None:
        append_owner_review_exposure(
            run_id="prior-korea-0251",
            program_id="keysuri_korea_tech",
            exposure_kind="owner_review_email",
            selected_items=items,
        )

    def test_scheduled_run_prefers_fresh_over_owner_review_exposed(self) -> None:
        """Yesterday's owner-review items lose to genuinely fresh candidates.

        This is the behaviour whose loss let Global re-converge on the same
        NVIDIA/OpenAI/IEEE ecosystem three days running: with exposure ignored,
        the same top-scoring articles won again every day.
        """
        gate = GateResult(verdict="pass", issues=())
        pack = self._pack(["a1", "a2", "a3", "a4", "a5"], backfill=["b1", "b2", "b3", "b4", "b5"])
        baseline = build_keysuri_prompt_input("keysuri_korea_tech", pack, gate_result=gate)
        exposed_ids = {it["news_id"] for it in baseline["top_5_news"]["items"]}
        self._expose(baseline["top_5_news"]["items"])

        result = build_keysuri_prompt_input(
            "keysuri_korea_tech", pack, gate_result=gate, trigger_source=self._SCHEDULED
        )
        self.assertEqual(result["prompt_status"], "ready_for_generation")
        self.assertEqual(len(result["top_5_news"]["items"]), 5)
        selected_ids = {it["news_id"] for it in result["top_5_news"]["items"]}
        self.assertEqual(selected_ids & exposed_ids, set())
        # A fresh pool that can fill five needs no backfill at all.
        self.assertFalse(result.get("exposure_dedup_backfill_used"))
        funnel = result["candidate_funnel_summary"]
        self.assertEqual(funnel["exposure_backfill_used_count"], 0)
        self.assertGreater(funnel["dedup_removed_by_exposure_log_count"], 0)

    def test_manual_run_still_dedupes_exposure_but_never_backfills(self) -> None:
        gate = GateResult(verdict="pass", issues=())
        pack = self._pack(["a1", "a2", "a3", "a4", "a5"], backfill=["b1", "b2", "b3", "b4", "b5"])
        baseline = build_keysuri_prompt_input("keysuri_korea_tech", pack, gate_result=gate)
        exposed_ids = {it["news_id"] for it in baseline["top_5_news"]["items"]}
        self._expose(baseline["top_5_news"]["items"])

        result = build_keysuri_prompt_input(
            "keysuri_korea_tech", pack, gate_result=gate, trigger_source="manual_admin_review"
        )
        self.assertEqual(result["prompt_status"], "ready_for_generation")
        selected_ids = {it["news_id"] for it in result["top_5_news"]["items"]}
        self.assertEqual(selected_ids & exposed_ids, set())
        # Controlled backfill is a scheduled-run affordance only.
        self.assertFalse(result.get("exposure_dedup_backfill_used"))
        self.assertEqual(
            result["candidate_funnel_summary"]["exposure_backfill_used_count"], 0
        )

    def test_scheduled_run_backfills_exposure_rather_than_dropping_below_five(self) -> None:
        """Soft must not become an unconditional hard block.

        When the genuinely fresh pool cannot fill five, a scheduled run
        re-injects owner-review-exposed items instead of recreating the historic
        "fewer than 5 candidates" hold — and records that it did so.
        """
        gate = GateResult(verdict="pass", issues=())
        pack = self._pack(["a1", "a2", "a3", "a4", "a5"])
        baseline = build_keysuri_prompt_input("keysuri_korea_tech", pack, gate_result=gate)
        self._expose(baseline["top_5_news"]["items"])

        result = build_keysuri_prompt_input(
            "keysuri_korea_tech", pack, gate_result=gate, trigger_source=self._SCHEDULED
        )
        self.assertEqual(result["prompt_status"], "ready_for_generation")
        self.assertEqual(len(result["top_5_news"]["items"]), 5)
        self.assertTrue(result.get("exposure_dedup_backfill_used"))
        self.assertGreater(
            result["candidate_funnel_summary"]["exposure_backfill_used_count"], 0
        )

    def test_scheduled_run_holds_when_customer_sent(self) -> None:
        gate = GateResult(verdict="pass", issues=())
        pack = self._pack(["a1", "a2", "a3", "a4", "a5"])
        baseline = build_keysuri_prompt_input("keysuri_korea_tech", pack, gate_result=gate)
        items = baseline["top_5_news"]["items"]
        append_or_upsert_sent_news(
            run_id="prior-customer-send",
            briefing_type="keysuri_korea_tech",
            selected_items=items,
        )
        result = build_keysuri_prompt_input(
            "keysuri_korea_tech", pack, gate_result=gate, trigger_source=self._SCHEDULED
        )
        self.assertEqual(result["prompt_status"], "hold_review_required")
        self.assertFalse(result.get("exposure_dedup_backfill_used"))


class KeysuriPromptInputFixtureShapeTests(unittest.TestCase):
    def _assert_fixture_shape(self, fixture_name: str, program_id: str) -> None:
        fixture = json.loads((_REPO / "ops" / "feeds" / fixture_name).read_text(encoding="utf-8"))
        pack_name = (
            "keysuri_global_sources.sample.json"
            if program_id == "keysuri_global_tech"
            else "keysuri_korea_sources.sample.json"
        )
        built = build_keysuri_prompt_input(program_id, _load_pack(pack_name))
        for key in (
            "prompt_status",
            "prompt_profile",
            "top_5_news",
            "source_gate_result",
            "fixed_section_labels",
            "forbidden_outputs",
            "generation_instructions",
        ):
            self.assertIn(key, fixture, msg=f"missing {key} in {fixture_name}")
            self.assertIn(key, built)
        self.assertEqual(fixture["prompt_status"], built["prompt_status"])
        self.assertEqual(fixture["prompt_profile"], built["prompt_profile"])
        self.assertEqual(fixture["news_scope"], built["news_scope"])

    def test_global_prompt_input_fixture_aligned(self) -> None:
        self._assert_fixture_shape("keysuri_global_prompt_input.sample.json", "keysuri_global_tech")

    def test_korea_prompt_input_fixture_aligned(self) -> None:
        self._assert_fixture_shape("keysuri_korea_prompt_input.sample.json", "keysuri_korea_tech")


if __name__ == "__main__":
    unittest.main()
