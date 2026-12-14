"""Selected RSS text remains evidence, not a new network fetch or article body."""
from keysuri_live_source_smoke import FetchedFeedItem, _preserve_selected_rss_evidence, _source_id_for_link
from keysuri_generation_prompt import build_keysuri_generation_prompt
from source_claim_scope import selected_source_evidence


def make_item(n, summary):
    return FetchedFeedItem(feed_id=f"feed-{n}", feed_name=f"Publisher {n}",
        feed_url=f"https://news{n}.test/rss", source_tier="T3_QUALITY_PRESS",
        default_category="market_signal", title=f"AI report {n}",
        link=f"https://news{n}.test/report", published_at="2026-12-14T10:00:00+09:00", summary=summary)


def test_selected_feed_tail_reaches_actual_prompt_without_changing_ranking_or_other_sources():
    selected = make_item(1, "A" * 530 + " Megaspeed denied the allegations of illegal export.")
    other = make_item(2, "B" * 550 + " Another unrelated denial.")
    sid = _source_id_for_link(selected.feed_id, selected.link)
    oid = _source_id_for_link(other.feed_id, other.link)
    pack = {"program_id": "keysuri_global_tech", "sources": [
        {"source_id": sid, "source_url": selected.link, "title": selected.title, "snippet": selected.summary[:500]},
        {"source_id": oid, "source_url": other.link, "title": other.title, "snippet": other.summary[:500]}], "claims": []}
    prompt_input = {"program_id": "keysuri_global_tech", "news_scope": "global",
        "source_pack": pack, "top_5_news": {"items": [{"news_id": "selected", "source_ids": [sid]}]}}
    assert _preserve_selected_rss_evidence(pack, prompt_input, [selected, other]) == 1
    assert "denied the allegations" in pack["sources"][0]["snippet"]
    assert len(pack["sources"][1]["snippet"]) == 500
    assert "denied the allegations" in selected_source_evidence(prompt_input)[0]["snippet"]
    prompt = build_keysuri_generation_prompt(prompt_input)
    assert "denied the allegations" in prompt
    assert "RSS_METADATA_ONLY" in prompt


def test_selected_text_is_bounded_and_identity_mismatch_never_hydrates():
    selected = make_item(1, "A" * 10000)
    sid = _source_id_for_link(selected.feed_id, selected.link)
    pack = {"sources": [{"source_id": sid, "source_url": selected.link, "snippet": "A" * 500}]}
    pi = {"top_5_news": {"items": [{"source_ids": [sid]}]}}
    assert _preserve_selected_rss_evidence(pack, pi, [selected]) == 1
    assert len(pack["sources"][0]["snippet"]) == 4000
    pack["sources"][0] = {"source_id": sid, "source_url": "https://wrong.test", "snippet": "original"}
    assert _preserve_selected_rss_evidence(pack, pi, [selected]) == 0
    assert pack["sources"][0]["snippet"] == "original"


def test_normal_korea_source_run_persists_selected_feed_tail(tmp_path):
    import json
    from unittest.mock import patch
    from keysuri_live_source_smoke import run_keysuri_live_source_smoke
    items = []
    for idx in range(15):
        item = make_item(idx, f"삼성전자 SK하이닉스 국내 반도체 HBM 투자 수주 입찰 일정 {idx}. " + "가" * 530 + " 회사는 의혹을 부인했습니다.")
        item.feed_id = f"korea-feed-{idx % 3 + 1}"
        item.feed_name = f"Korea Publisher {idx % 3 + 1}"
        item.link = f"https://news.korea-publisher{idx % 3 + 1}.co.kr/articles/live-{idx}"
        item.title = f"국내 테크 신호 {idx}: 반도체·AI·정책 움직임"
        item.default_category = "korea_semiconductor"
        items.append(item)
    cursor = {"i": 0}
    def fetch(_feed, **kwargs):
        start = cursor["i"]
        cursor["i"] += kwargs.get("max_items", 3)
        return items[start:cursor["i"]]
    from keysuri_prompt_input import build_keysuri_prompt_input as actual_builder
    def controlled_selection(program_id, pack, **kwargs):
        value = actual_builder(program_id, pack, **kwargs)
        value["top_5_news"] = {"items": [{"source_ids": [row["source_id"]]} for row in pack["sources"][:5]]}
        return value
    with patch("keysuri_live_source_smoke.fetch_feed_items", side_effect=fetch), \
         patch("keysuri_live_source_smoke.build_keysuri_prompt_input", side_effect=controlled_selection):
        result = run_keysuri_live_source_smoke(program_id="keysuri_korea_tech", max_items=5,
            allow_network=True, use_gemini=False, out_dir=tmp_path / "out")
    pack = json.loads(__import__("pathlib").Path(result.source_pack_path).read_text())
    assert any("회사는 의혹을 부인했습니다" in src.get("snippet", "") for src in pack["sources"])
