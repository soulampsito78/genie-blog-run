"""Korea 18:30 longform visible structure — deep-dive blocks and evening memo."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from keysuri_visible_text import (
    coerce_visible_lines,
    dedupe_sentences_in_paragraph,
    normalize_visible_text,
    repair_korea_adjacent_token_duplication,
    repair_obvious_korean_quality_artifacts,
    sanitize_visible_impact_line,
    strip_watch_arrow_prefixes,
)
from keysuri_korea_signal_scoring import (
    canonical_korea_category,
    is_weak_startup_support_signal,
)
from keysuri_korean_particles import CONJUNCTION, OBJECT, SUBJECT, TOPIC, attach_or

KOREA_DEEP_MAX_PARAGRAPH_CHARS = 220
KOREA_CLOSING_PARAGRAPH_MAX_CHARS = 220
KOREA_MEMO_ACTION_MAX_CHARS = 180
KOREA_EVENING_MEMO_HEADING = "퇴근 전 메모"
KOREA_DEEP_SUBFRAME = "한국 기업·정책으로 읽으면"
KOREA_CHECKPOINT_SUBFRAME = "한국 시장 관찰 포인트"
KOREA_DEEP_DIVE_REQUIRED_LABELS: tuple[str, ...] = (
    "글로벌 영향",
    "국내 산업 영향",
    "기회 요인",
    "위험 요인",
    "키수리 판단",
)
KOREA_DEEP_DIVE_FORBIDDEN_LABELS: tuple[str, ...] = (
    "오늘의 핵심 흐름",
    "국내 적용",
    "내일 볼 지점",
    "아직 불확실한 점",
)
KOREA_WARM_FAREWELL_LINES: tuple[str, ...] = (
    "오늘도 수고 많으셨습니다.",
    "내일 아침에 다시 볼 흐름만 남겨두겠습니다.",
)

FORBIDDEN_KOREA_VISIBLE_LABELS: tuple[str, ...] = (
    "국내 18:30 따뜻한 마무리",
    "오늘의 정리와 퇴근 전 메모",
    "warm ending",
    "evening close",
    "domestic evening close",
)

# Korea Tech market-signal-briefing lenses. A briefing item/body should bridge to
# at least 3 of these axes so it reads as a market briefing, not a tech news recap.
KOREA_MARKET_LENS_AXIS_KEYWORDS: Dict[str, tuple[str, ...]] = {
    "stock_market": ("주식", "증시", "코스피", "코스닥", "주가"),
    "bond_market": ("채권", "국채", "회사채"),
    "fx": ("환율", "원달러", "원화 가치", "달러 강세", "달러 약세"),
    "rate": ("금리", "기준금리", "한국은행"),
    "corporate_investment": ("대기업 투자", "설비 투자", "투자 계획"),
    "gov_policy": ("정부 정책", "정책 발표", "정책 일정", "규제"),
    "industry_ecosystem": ("산업 생태계", "공급망", "밸류체인"),
    "sme_worker_impact": ("중소기업", "자영업자", "직장인", "일자리"),
    "ai_adoption": ("AI 도입", "AI 전환", "업종 변화"),
    "market_reaction": ("내일 시장", "시장 반응", "2차 반응"),
}

# Press-release / wire-summary cliches. A single use is normal Korean prose; the
# problem the owner flagged is *repetition* making the briefing read like an
# auto-summarized news digest instead of a judgment briefing.
KOREA_NEWS_SUMMARY_CLICHE_PHRASES: tuple[str, ...] = (
    "의미 있는 신호",
    "영향을 줄 수 있습니다",
    "중요합니다",
    "검토해야 합니다",
    "주목해야 합니다",
    "발표했습니다",
    "밝혔습니다",
    "추진합니다",
)

KOREA_RISK_HOLD_CRITERIA_MARKERS: tuple[str, ...] = (
    "보류",
    "단정",
    "확인 전",
    "확정되지 않은",
    "아직",
)

# Korea Tech market-signal-briefing visible labels (renderer copy — Korea only).
# Display title only: the generated-JSON contract heading stays SECTION_DEEP_DIVE
# ("키수리의 딥-다이브"); Korea renderers override what the reader sees.
KOREA_DEEP_DIVE_DISPLAY_TITLE = "키수리의 시장 판단"
KOREA_MARKET_LENS_LABEL = "시장 렌즈"
KOREA_MARKET_LENS_FALLBACK = "시장 신호"
KOREA_MARKET_IMPACT_LABEL = "시장 영향"
KOREA_MARKET_FRAME_HEADING = "오늘의 시장 구조"
KOREA_MARKET_SUMMARY_HEADING = "내일 실제로 확인할 전달 경로"
KOREA_FOLLOW_BLOCK_HEADING = "바로 볼 것"
KOREA_HOLD_BLOCK_HEADING = "보류할 것"
KOREA_TOMORROW_CONFIRM_LABEL = "내일 먼저 볼 것"
KOREA_TOMORROW_HOLD_LABEL = "아직 단정하지 말 것"

KOREA_EVERYDAY_IMPACT_TERMS: tuple[str, ...] = (
    "소부장",
    "협력사",
    "장비",
    "소재",
    "부품",
    "패키징",
    "테스트",
    "전력",
    "냉각",
    "데이터센터",
    "지역",
    "일자리",
    "채용",
    "외주",
    "유지보수",
    "교육",
    "비용 구조",
    "도입 일정",
    "자영업",
    "프리랜서",
    "중소기업",
)

KOREA_UPPER_LAYER_MARKET_TERMS: tuple[str, ...] = (
    "M&A",
    "인수합병",
    "투자유치",
    "정책금융",
    "외국인 자금",
    "조달",
    "발주",
    "수혜주",
)

KOREA_DEFENSIVE_MARKET_PHRASES: tuple[str, ...] = (
    "직접 영향은 제한적",
    "직접 영향이 제한적",
    "참고 축",
    "기준금리 일정만",
    "발주·계약이 확인되는 축의 2차 반응",
)

# Priority-ordered lens inference rules: first matches win, max 3 lenses shown.
_KOREA_MARKET_LENS_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("정책", ("정책", "정부", "규제", "인허가", "가이드라인", "국토부", "과기정통부", "지자체", "예산")),
    ("대기업 투자", ("삼성", "SK하이닉스", "LG", "현대차", "대기업", "설비 투자", "투자 계획")),
    ("주식", ("주가", "증시", "코스피", "코스닥", "상장", "수혜주", "공모", "주식시장")),
    ("채권/금리", ("금리", "채권", "기준금리", "한국은행")),
    ("환율", ("환율", "원달러", "원화", "달러")),
    ("조달", ("조달", "발주", "입찰", "공공기관", "공공 부문")),
    ("인프라", ("데이터센터", "전력", "GPU", "인프라", "클라우드", "온프레미스")),
    ("산업", ("반도체", "파운드리", "HBM", "공급망", "장비", "소재", "로봇", "배터리", "제조", "스마트팩토리", "통신")),
    ("AI", ("AI", "인공지능", "에이전트", "LLM", "생성형")),
    ("중소기업", ("중소기업", "스타트업", "벤처", "시리즈 A", "시리즈A")),
    ("일자리", ("일자리", "고용", "채용", "직장인")),
    ("자영업", ("자영업", "소상공인")),
)

# Lens → market-impact sentence pools. Variants rotate by rank so five cards with
# the same dominant lens do not repeat one sentence five times (auto-summary feel).
_KOREA_MARKET_IMPACT_POOLS: Dict[str, tuple[str, ...]] = {
    "정책": (
        "정책 뉴스는 예산표보다 지역 일자리, 공사·자재·설계·감리, 유지보수 수요로 내려오는 속도를 보겠습니다.",
        "발표 문안보다 중소기업 지원 요건, 교육 일정, 외주 발주가 열리는 순서가 체감 변수입니다.",
        "정책 기대감은 지역 사업자와 협력사에 실제 공고·교육·도입 일정이 닿을 때 힘이 생깁니다.",
    ),
    "대기업 투자": (
        "투자 규모 숫자보다 장비·소재·부품 협력사와 지역 채용 일정으로 온기가 내려오는지 보겠습니다.",
        "수혜주를 단정하기보다 장비·소재·부품·전력·냉각처럼 주변 업종으로 번지는 순서가 먼저입니다.",
    ),
    "주식": (
        "종목 기대감보다 관련 업종의 계약, 협력사 물량, 비용 구조 변화가 먼저 확인돼야 합니다.",
        "개인 투자자는 수혜주 이름보다 장비·소재·부품·전력 같은 주변 업종의 실적 단서를 보겠습니다.",
    ),
    "채권/금리": (
        "금리 부담은 스타트업·중소기업의 채용, 외주, 장비 도입 일정으로 먼저 내려올 수 있습니다.",
        "자금 조달 비용이 올라가면 데이터센터·장비·유지보수 투자의 속도 조절부터 확인해야 합니다.",
    ),
    "환율": (
        "환율 부담이 이어지면 수입 장비·부품 비용 구조부터 다시 봐야 합니다.",
        "원화 약세 구간에서는 해외 장비·소재·부품 비중이 큰 사업자의 견적과 납기부터 흔들릴 수 있습니다.",
    ),
    "조달": (
        "공고 시점보다 지역 업체, SI 협력사, 유지보수 외주가 실제 계약으로 이어지는지가 핵심입니다.",
        "이 뉴스는 숫자보다 발주 일정이 교육·장비·현장 인력 수요로 내려오는지가 먼저입니다.",
    ),
    "인프라": (
        "인프라 투자는 데이터센터·전력·냉각·공사·유지보수와 주변 상권까지 같이 봐야 합니다.",
        "데이터센터·전력 축은 착공·계약 뒤 지역 채용과 협력사 물량으로 내려올 때 실체가 생깁니다.",
    ),
    "산업": (
        "산업 뉴스는 완제품보다 장비·소재·부품·패키징·테스트 구간의 실제 물량으로 번지는지 보겠습니다.",
        "공급망에서는 대기업 발표보다 협력사와 소부장 업체의 납품 일정이 체감 신호입니다.",
    ),
    "AI": (
        "AI 뉴스는 주가보다 업무 자동화, 교육, 보안, SaaS 도입 비용 변화로 먼저 체감될 수 있습니다.",
        "사업자와 프리랜서는 AI 도입 발표보다 외주 단가, 교육 수요, 업무 방식 변화가 실질 변수입니다.",
    ),
    "중소기업": (
        "중소기업·스타트업에는 지원 공고보다 도입 비용, 교육 요건, 외주 기회가 실제로 열리는지가 먼저입니다.",
        "투자유치 뉴스라도 채용, 장비 구매, 협력사 계약으로 이어지는지 확인해야 합니다.",
    ),
    "일자리": (
        "고용 신호는 실제 채용 공고와 지역 교육·전환 배치 수요가 열리는 시점을 기준으로 봐야 합니다.",
    ),
    "자영업": (
        "자영업·소상공인에게는 투자 뉴스보다 SaaS 요금, 결제 수수료, 교육·자동화 비용 변화가 실질 변수입니다.",
    ),
    KOREA_MARKET_LENS_FALLBACK: (
        "오늘 신호는 관련 업종, 비용 구조, 도입 일정 중 어디로 내려오는지부터 확인하겠습니다.",
    ),
}

_TRUNCATED_GLUE_RE = re.compile(
    r"오늘 눈에 띄는 점은[^.!?…]*[가-힣A-Za-z0-9]{1,3}…[^.!?…]*"
    r"(?:동시에 보인다는 것입니다|이슈가 동시에 보인다는 것입니다)\.?\s*",
    flags=re.DOTALL,
)
_GENERIC_AXIS_RE = re.compile(
    r"한쪽은 산업·인프라 쪽이고,\s*다른 쪽은 소프트웨어·운영 쪽입니다\.?\s*"
)
_TRUNCATED_TOKEN_RE = re.compile(
    r"(?:^|[\s,·])[\uac00-\ud7a3A-Za-z0-9]{1,3}…"
)
_INCOMPLETE_KOREAN_TAIL_RE = re.compile(
    r"(?:"
    r"[가-힣]{1,4}합$|"
    r"[가-힣]{0,3}입니$|"
    r"[가-힣]{0,3}습니$|"
    r"[가-힣]{0,3}됩니$|"
    r"[가-힣]{0,3}했습$|"
    r"수립에$|"
    r"중요한 흐름$|"
    r"중요하여 글로벌$|"
    r"국내 로봇$|"
    r"국내 스타트업/투$|"
    r"국내 대기업 테크 전략$|"
    r"/투$|"
    r"주인님의 투$|"
    r"[가-힣]\s*내$|"
    r"조명합$|"
    r"작용합$|"
    r"제공합니$"
    r")"
)
_KOREA_VISIBLE_FIELD_MAX_CHARS = 220
_THIN_CLOSING_ONLY_RE = re.compile(
    r"^(?:오늘도 수고하셨습니다\.?\s*)?(?:내일 다시 뵙겠습니다\.?\s*)?$"
)
_DUPLICATE_KOREAN_MORPHEME_RE = re.compile(r"(?<![가-힣])([가-힣]{1,3})\s+\1(?=[가-힣])")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _has_duplicate_korean_morpheme(text: str) -> bool:
    return bool(_DUPLICATE_KOREAN_MORPHEME_RE.search(_text(text)))


def _split_sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?…])\s+", _text(text)) if s.strip()]


def _first_sentences(text: str, count: int) -> str:
    parts = _split_sentences(text)
    return " ".join(parts[:count])


def clamp_action_line(text: str, *, max_chars: int = KOREA_MEMO_ACTION_MAX_CHARS) -> str:
    out = sanitize_korea_customer_prose(remove_truncated_headline_fragments(_text(text)))
    if not out:
        return ""
    if len(out) <= max_chars:
        return out.rstrip(".")
    suffix = " 등"
    budget = max_chars - len(suffix)
    cut = out[:budget].rstrip()
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(",·")
    if not cut:
        cut = out[:budget].rstrip()
    return (cut + suffix)[:max_chars]


def clamp_korea_block(text: str, *, max_chars: int = KOREA_DEEP_MAX_PARAGRAPH_CHARS, max_sentences: int = 2) -> str:
    out = dedupe_sentences_in_paragraph(_text(text))
    if not out:
        return ""
    out = _first_sentences(out, max_sentences)
    if len(out) > max_chars:
        cut = out[:max_chars].rstrip()
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        out = cut.rstrip(" ,·.")
    return out


def remove_truncated_headline_fragments(text: str) -> str:
    out = _text(text)
    if not out:
        return ""
    out = _TRUNCATED_GLUE_RE.sub("", out)
    out = _GENERIC_AXIS_RE.sub("", out)
    out = re.sub(r"[가-힣A-Za-z0-9]{1,2}…", "", out)
    out = re.sub(r"\s+", " ", out).strip()
    return repair_obvious_korean_quality_artifacts(out)


def contains_truncated_headline_fragment(text: str) -> bool:
    blob = _text(text)
    if not blob:
        return False
    if _TRUNCATED_TOKEN_RE.search(blob):
        return True
    if re.search(r"[H][가-힣A-Za-z0-9]{0,2}…", blob):
        return True
    if re.search(r"[가-힣]{1,2}…", blob):
        return True
    return "동시에 보인다는 것입니다" in blob and "…" in blob


def _last_visible_sentence(text: str) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", _text(text)) if s.strip()]
    return sentences[-1] if sentences else _text(text)


def _sentence_ends_complete_korean(sentence: str) -> bool:
    sent = _text(sentence)
    if not sent:
        return True
    if re.search(r"[.!?]$", sent):
        return True
    if re.search(
        r"(습니다|입니다|니다|세요|요|다|함|음|겠습니다|되었습니다|할 수 있습니다|있습니다|됩니다)\.?$",
        sent,
    ):
        return True
    return False


def has_incomplete_korean_sentence_ending(text: str) -> bool:
    blob = _text(text)
    if not blob:
        return False
    if contains_truncated_headline_fragment(blob):
        return True
    if _has_duplicate_korean_morpheme(blob):
        return True
    last = _last_visible_sentence(blob)
    if _sentence_ends_complete_korean(last):
        return False
    if _INCOMPLETE_KOREAN_TAIL_RE.search(last):
        return True
    if re.search(r"[가-힣]{2,}(?:합|입니|습니|됩니|했습)$", last):
        return True
    if len(last) >= 10 and not re.search(r"[.!?]$", last):
        if re.search(r"(?:에|의|를|을|와|과|로|에서|으로|및|등)$", last):
            return True
    return False


def clamp_korea_visible_field_at_sentence(text: str, *, max_chars: int = _KOREA_VISIBLE_FIELD_MAX_CHARS) -> str:
    out = dedupe_sentences_in_paragraph(_text(text))
    if not out:
        return ""
    if len(out) <= max_chars:
        return out
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", out) if s.strip()]
    kept: List[str] = []
    total = 0
    for sent in sentences:
        extra = len(sent) + (1 if kept else 0)
        if total + extra > max_chars and kept:
            break
        kept.append(sent)
        total += extra
    if kept:
        return " ".join(kept)
    cut = out[:max_chars].rstrip()
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,·.")


def repair_incomplete_korean_visible_text(text: str, *, fallback: str = "") -> str:
    blob = remove_truncated_headline_fragments(repair_obvious_korean_quality_artifacts(_text(text)))
    if not blob:
        return remove_truncated_headline_fragments(_text(fallback))
    if not has_incomplete_korean_sentence_ending(blob):
        return blob
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", blob) if s.strip()]
    while sentences and has_incomplete_korean_sentence_ending(sentences[-1]):
        sentences.pop()
    if sentences:
        repaired = " ".join(sentences)
        if not has_incomplete_korean_sentence_ending(repaired):
            return remove_truncated_headline_fragments(repaired)
    repaired = re.sub(
        r"(?:\s*[가-힣A-Za-z0-9·,]{0,48}(?:합|입니|습니|됩니|했습|수립에|중요한 흐름|국내 로봇|주인님의 투))\s*$",
        "",
        blob,
    ).strip()
    if repaired and has_incomplete_korean_sentence_ending(repaired):
        clauses = [c.strip() for c in re.split(r"[,，]", repaired) if c.strip()]
        complete = [c for c in clauses if not has_incomplete_korean_sentence_ending(c)]
        if complete:
            repaired = ". ".join(f"{clause.rstrip('.')}." for clause in complete)
    if repaired and not has_incomplete_korean_sentence_ending(repaired):
        return remove_truncated_headline_fragments(repaired)
    fb = remove_truncated_headline_fragments(_text(fallback))
    if fb and not has_incomplete_korean_sentence_ending(fb):
        return fb
    return remove_truncated_headline_fragments(repaired or fb)


def finalize_korea_visible_field(text: str, *, fallback: str = "") -> str:
    clamped = clamp_korea_visible_field_at_sentence(text)
    repaired = repair_incomplete_korean_visible_text(clamped, fallback=fallback)
    return sanitize_korea_customer_prose(repaired)


def _short_title(title: str, *, max_len: int = 42) -> str:
    clean = remove_truncated_headline_fragments(title)
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean.rstrip(".")
    cut = clean[:max_len].rstrip()
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    if cut:
        return cut.rstrip(",·") + " 등"
    return clean[: max_len - 1].rstrip()


def _item_watch_lines(item: Mapping[str, Any]) -> List[str]:
    raw = item.get("next_watch") or item.get("next_check_point") or ""
    lines = coerce_visible_lines(raw)
    if not lines:
        text = strip_watch_arrow_prefixes(_text(raw))
        if text:
            lines = [p.strip() for p in re.split(r"[;；]", text) if p.strip()]
    out: List[str] = []
    for line in lines:
        for part in re.split(r"[;；]", strip_watch_arrow_prefixes(line)):
            part = re.sub(r"^내일 볼 지점:\s*", "", part.strip())
            if part and part not in out:
                out.append(part.rstrip("."))
    return out


def _expand_action_candidates(lines: Sequence[str], *, max_chars: int) -> List[str]:
    out: List[str] = []
    for line in lines:
        parts = re.split(r"[;；]", line) if re.search(r"[;；]", line) else [line]
        for part in parts:
            cleaned = clamp_action_line(part, max_chars=max_chars)
            if cleaned and cleaned not in out:
                out.append(cleaned)
            if len(out) >= 3:
                return out[:3]
    return out


def _theme_phrase(items: Sequence[Mapping[str, Any]]) -> str:
    """Topic phrase derived ONLY from what today's headlines actually mention.

    Never names an event (방한/협력/수주 등) the input articles may not contain —
    a keyword hit like "엔비디아" or "삼성" says the TOPIC moved today, not that
    a visit or partnership happened. Phrases end in "이슈" so the 를/가 particles
    at every call site stay grammatical.
    """
    blob = " ".join(_text(i.get("korean_title") or i.get("headline")) for i in items if isinstance(i, dict))
    if any(k in blob for k in ("젠슨 황", "엔비디아", "NVIDIA", "nvidia")):
        return "AI 반도체·GPU 이슈"
    if any(k in blob for k in ("HBM", "반도체", "삼성", "SK하이닉스")):
        return "반도체 산업 이슈"
    if any(k in blob for k in ("딥테크", "원자력")):
        return "국내 투자·딥테크 이슈"
    if any(k in blob for k in ("스타트업", "투자", "아토믹", "IPO", "상장")):
        return "국내 투자 이슈"
    return "국내 테크 핵심 이슈"


def _format_bullets(lines: Sequence[str]) -> str:
    cleaned = [remove_truncated_headline_fragments(_text(line)) for line in lines]
    cleaned = [line for line in cleaned if line]
    if not cleaned:
        return ""
    return "\n".join(f"• {line}" for line in cleaned)


def _item_judgment(item: Mapping[str, Any]) -> tuple[str, str]:
    nested = item.get("keysuri_judgment")
    if isinstance(nested, dict):
        label = _text(nested.get("label"))
        explanation = _text(nested.get("explanation") or nested.get("text"))
        if label or explanation:
            return label, explanation
    label = _text(item.get("keysuri_judgment_label") or item.get("judgment_label"))
    text = _text(
        item.get("keysuri_judgment")
        if isinstance(item.get("keysuri_judgment"), str)
        else item.get("keysuri_judgment_text") or item.get("judgment_explanation")
    )
    return label, text


_OPPORTUNITY_LABELS = frozenset({"기회", "활용 후보", "사업 신호"})
_RISK_LABELS = frozenset({"경계", "리스크 신호", "과장 주의", "추가 확인 필요"})
_GLOBAL_MARKERS = (
    "엔비디아",
    "NVIDIA",
    "nvidia",
    "OpenAI",
    "구글",
    "Google",
    "Microsoft",
    "미국",
    "글로벌",
    "해외",
    "빅테크",
    "AWS",
)


def _item_blob(item: Mapping[str, Any]) -> str:
    return " ".join(
        _text(item.get(key))
        for key in (
            "korean_title",
            "headline",
            "what_happened",
            "why_now",
            "why_it_matters",
            "owner_angle",
            "selection_reason",
        )
    )


def _is_global_signal_item(item: Mapping[str, Any]) -> bool:
    if item.get("global_duplicate_detected") or item.get("global_overlap"):
        return True
    blob = _item_blob(item)
    return any(marker in blob for marker in _GLOBAL_MARKERS)


_GLOBAL_BRIDGE_MARKERS: tuple[str, ...] = (
    "글로벌 AI 인프라",
    "플랫폼 경쟁",
    "반도체 공급망",
    "로봇",
    "에이전트 AI",
    "한국 기업",
    "국내 산업",
)
_KOREA_INDUSTRY_LABELS: Dict[str, str] = {
    "korea_ai_enterprise": "기업 AI 도입",
    "korea_semiconductor": "반도체·장비·소재",
    "korea_robotics_manufacturing": "로봇 자동화",
    "korea_battery_energy": "배터리·에너지",
    "korea_platform_cloud_saas": "플랫폼·클라우드",
    "korea_policy_regulation": "정책·공공 인프라",
    "korea_startup_investment": "스타트업 투자",
    "korea_big_company_strategy": "대기업 기술 전략",
    "korea_consumer_mobility": "소비자 테크·모빌리티",
    "korea_domestic_impact": "기업·산업 동향",
}

# Slash taxonomy display labels (scoring/enricher) → customer-facing prose labels.
# Longform/card output only — does not change scoring or enricher structures.
_KOREA_SLASH_LABEL_TO_PROSE: Dict[str, str] = {
    "국내 AI / 기업 AI 도입": "기업 AI 도입",
    "국내 반도체 / 장비 / 소재": "반도체·장비·소재",
    "국내 로보틱스 / 스마트팩토리": "로봇 자동화",
    "국내 배터리 / EV / 에너지": "배터리·에너지",
    "국내 플랫폼 / 클라우드 / SaaS": "플랫폼·클라우드",
    "국내 정책 / 규제 / 공공": "정책·공공 인프라",
    "국내 스타트업 / 투자 / M&A": "스타트업 투자",
    "국내 대기업 테크 전략": "대기업 기술 전략",
    "국내 소비자 테크 / 디바이스 / 모빌리티": "소비자 테크·모빌리티",
    "국내 기업·산업 동향": "기업·산업 동향",
    # Already-prose / partial forms that still leak into card copy.
    "국내 AI·기업 도입": "기업 AI 도입",
    "국내 반도체·장비·소재": "반도체·장비·소재",
    "국내 로보틱스·스마트팩토리": "로봇 자동화",
    "국내 정책·규제": "정책·공공 인프라",
    "국내 스타트업·투자": "스타트업 투자",
    "국내 플랫폼·클라우드": "플랫폼·클라우드",
    "국내 배터리·에너지": "배터리·에너지",
    "국내 소비자 테크·모빌리티": "소비자 테크·모빌리티",
}

# Compact customer-facing slash labels (no spaces around /) that still leak
# into market-summary axes and deep-dive copy. Longest keys first at apply time.
_KOREA_INLINE_SLASH_TO_PROSE: Dict[str, str] = {
    "파트너/고객/입찰": "파트너·고객·입찰",
    "협력사/소부장": "소부장 협력사",
    "로봇/에이전트 AI": "로봇과 AI 에이전트",
    "로봇/에이전트": "로봇과 AI 에이전트",
    "로봇/AI": "로봇과 AI",
    "AI/로봇": "AI와 로봇",
    "정책/공공": "정책·공공",
    "투자/지원": "투자와 지원",
    "장비/소재": "장비와 소재",
    "일자리/지역": "일자리·지역",
}

_WEAK_STARTUP_OVERPROMOTE_MARKERS: Tuple[str, ...] = (
    "사업 신호",
    "활용 후보",
    "좋은 기회",
    "핵심 신호",
    "강한 신호",
    "핵심 사업",
    "성장 동력",
    "국내 테크 시장의 중심",
    "유망 기술",
    "협력 기회를 모색",
    "실질적인 사업 기회",
    "투자 심리 자극",
)

_WEAK_STARTUP_OBSERVATION_JUDGMENT = (
    "기술 분야가 특정되지 않은 지역 스타트업 지원사업이므로, "
    "참고 신호로만 두는 편이 안전합니다."
)
_WEAK_STARTUP_OBSERVATION_WATCH = (
    "직접 수혜보다 참가 자격, 선정 분야, 실제 투자 집행 여부가 다음 확인 지점입니다."
)

# Awkward memo fragments that must never reach customer follow/checkpoint text.
_KOREA_AWKWARD_MEMO_REPLACEMENTS: Tuple[Tuple[str, str], ...] = (
    ("주시하여 선례 여부", "후속 발표 여부"),
    ("주시하여 선례", "후속 발표 여부"),
    ("선례를 주시", "후속 발표를 확인"),
    ("선례 여부", "후속 발표 여부"),
    ("확인하여 선례", "실제 선정 사례"),
    ("주시하여", "이어서 보면"),
)

# Imperative / homework closings → observational secretary tone.
_KOREA_IMPERATIVE_SOFTEN_RES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"내일\s+(?P<sub>.+?)\s*관련\s*파트너·고객·입찰·정책\s*일정을\s*점검하세요[.!]?"
        ),
        r"내일은 \g<sub> 관련 파트너·고객·입찰 움직임만 좁혀 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*확인해야\s*합니다[.!]?$"),
        r"\g<sub>이 다음 확인 지점입니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*확인해야\s*합니다[.!]?$"),
        r"\g<sub>가 다음 확인 지점입니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*주시(?:해야\s*합니다|하십시오)[.!]?$"),
        r"\g<sub>만 이어서 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*주시(?:해야\s*합니다|하십시오)[.!]?$"),
        r"\g<sub>만 이어서 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*검토해야\s*합니다[.!]?$"),
        r"\g<sub>을 함께 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*검토해야\s*합니다[.!]?$"),
        r"\g<sub>를 함께 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*점검하세요[.!]?$"),
        r"\g<sub>만 좁혀 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*점검하세요[.!]?$"),
        r"\g<sub>만 좁혀 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*확인하세요[.!]?$"),
        r"\g<sub>이 다음 확인 지점입니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*확인하세요[.!]?$"),
        r"\g<sub>가 다음 확인 지점입니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*관찰해야\s*합니다[.!]?$"),
        r"\g<sub>만 이어서 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*관찰해야\s*합니다[.!]?$"),
        r"\g<sub>만 이어서 보면 됩니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)을\s*가늠해야\s*합니다[.!]?$"),
        r"\g<sub>가 다음 확인 지점입니다.",
    ),
    (
        re.compile(r"(?P<sub>.+?)를\s*가늠해야\s*합니다[.!]?$"),
        r"\g<sub>가 다음 확인 지점입니다.",
    ),
)


def _soften_korea_imperative_prose(text: str) -> str:
    """Rewrite homework-style closings into observational secretary tone."""
    out = _text(text)
    if not out:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", out)
    softened: List[str] = []
    for part in parts:
        piece = part
        for pattern, repl in _KOREA_IMPERATIVE_SOFTEN_RES:
            updated = pattern.sub(repl, piece)
            if updated != piece:
                piece = updated
                break
        softened.append(piece)
    return " ".join(p for p in softened if p)


def _apply_inline_slash_prose(text: str) -> str:
    """Replace compact slash labels while protecting URL schemes."""
    out = _text(text)
    if not out:
        return ""
    placeholders: List[str] = []

    def _stash(match: re.Match[str]) -> str:
        placeholders.append(match.group(0))
        return f"\x00URL{len(placeholders) - 1}\x00"

    protected = re.sub(r"https?://[^\s<>\"']+", _stash, out)
    for src, dst in sorted(
        _KOREA_INLINE_SLASH_TO_PROSE.items(), key=lambda kv: len(kv[0]), reverse=True
    ):
        if src in protected:
            protected = protected.replace(src, dst)
    for idx, url in enumerate(placeholders):
        protected = protected.replace(f"\x00URL{idx}\x00", url)
    return protected


def is_weak_startup_support_item(text: str) -> bool:
    """Regional contest / recruitment / generic equity-support without tech focus."""
    return is_weak_startup_support_signal(text)


def soften_weak_startup_support_prose(text: str, *, force: bool = False) -> str:
    """Keep weak regional support items observational — never core-business tone."""
    out = _text(text)
    if not out:
        return out
    if not force and not is_weak_startup_support_item(out):
        return repair_korea_adjacent_token_duplication(out)
    replacements = (
        ("활용 후보", "참고 일정"),
        ("좋은 기회", "참고할 지원사업 일정"),
        ("사업 신호", "참고 일정"),
        ("강한 신호", "참고 일정"),
        ("핵심 신호", "참고 일정"),
        ("핵심 사업 신호", "참고 일정"),
        ("실질적인 사업 기회", "모집 요건 확인 포인트"),
        ("투자 심리 자극", "지원사업 일정 확인"),
        ("국내 경제 성장 동력 확보에 중요합니다", "모집 요건과 선정 분야만 확인하면 됩니다"),
        ("성장 동력 확보에 중요", "모집 요건과 선정 분야 확인이 우선"),
        ("성장에 실질적인 동력이 될 수 있어", "모집 요건 확인이 우선이므로"),
        ("중요한 기회가 됩니다", "모집 요건과 선정 분야만 확인하면 됩니다"),
        (
            "유망 기술 및 사업 모델을 가진 스타트업과의 협력 기회를 모색할 수 있습니다",
            "AI·딥테크 기업이 실제 선정되는지 확인되기 전까지는 참고 일정으로 보는 편이 안전합니다",
        ),
        ("협력 기회를 모색할 수 있습니다", "모집 요건과 선정 분야만 확인하면 됩니다"),
        ("긍정적인 신호입니다", "지원사업 일정 확인이 우선입니다"),
        ("좋은 기회이나", "참고할 지원사업이나"),
        (
            "적극적으로 참여하여 투자 유치 기회를 확보해야 합니다",
            "참가 자격과 선정 분야만 확인하면 됩니다",
        ),
        ("참고할 수 있는 참고", "참고할"),
        ("새로운 사업 기회를 제공하는 기회", "확인할 지원사업"),
        ("기회를 제공하는 기회", "확인할"),
    )
    for src, dst in replacements:
        if src in out:
            out = out.replace(src, dst)
    return repair_korea_adjacent_token_duplication(out)


def _scrub_awkward_korea_memo_phrases(text: str) -> str:
    out = _text(text)
    if not out:
        return ""
    for src, dst in _KOREA_AWKWARD_MEMO_REPLACEMENTS:
        if src in out:
            out = out.replace(src, dst)
    return out


def polish_weak_startup_support_item_fields(item: Mapping[str, Any]) -> Dict[str, Any]:
    """Downgrade judgment/watch tone for weak regional startup-support cards."""
    if not isinstance(item, dict):
        return {}
    blob = " ".join(
        _text(item.get(key))
        for key in (
            "korean_title",
            "headline",
            "what_happened",
            "why_now",
            "why_it_matters",
            "owner_angle",
            "selection_reason",
            "keysuri_judgment_text",
            "keysuri_judgment",
            "keysuri_judgment_label",
            "judgment_label",
        )
    )
    if not is_weak_startup_support_item(blob):
        return dict(item)
    out = dict(item)
    # Always force observational label — never 활용 후보 / 사업 신호 / 기회.
    out["keysuri_judgment_label"] = "관찰"
    nested = out.get("keysuri_judgment")
    if isinstance(nested, dict):
        nested = dict(nested)
        nested["label"] = "관찰"
        explanation = _text(nested.get("explanation") or nested.get("text"))
        nested["explanation"] = soften_weak_startup_support_prose(
            explanation or _WEAK_STARTUP_OBSERVATION_JUDGMENT,
            force=True,
        )
        nested["text"] = nested["explanation"]
        out["keysuri_judgment"] = nested
    _label, explanation = _item_judgment(item)
    out["keysuri_judgment_text"] = soften_weak_startup_support_prose(
        explanation or _WEAK_STARTUP_OBSERVATION_JUDGMENT,
        force=True,
    )
    for key in (
        "why_it_matters",
        "owner_angle",
        "selection_reason",
        "what_happened",
        "why_now",
        "market_impact",
    ):
        if _text(out.get(key)):
            out[key] = soften_weak_startup_support_prose(_text(out.get(key)), force=True)
    watch = _text(out.get("next_watch") or out.get("next_check_point"))
    out["next_watch"] = _scrub_awkward_korea_memo_phrases(
        soften_weak_startup_support_prose(watch, force=True)
        if watch
        else _WEAK_STARTUP_OBSERVATION_WATCH
    ) or _WEAK_STARTUP_OBSERVATION_WATCH
    return out


def sanitize_korea_customer_prose(text: str) -> str:
    """Customer-facing Korea prose: no slash taxonomy, fewer imperative closings.

    Replaces known slash taxonomy labels and residual " / " separators in prose.
    Protects URL schemes (https://) before compact slash-label rewrites.
    """
    out = _text(text)
    if not out:
        return ""
    for src, dst in sorted(
        _KOREA_SLASH_LABEL_TO_PROSE.items(), key=lambda kv: len(kv[0]), reverse=True
    ):
        if src in out:
            out = out.replace(src, dst)
    out = out.replace(" / ", "·")
    out = _apply_inline_slash_prose(out)
    out = re.sub(r"·+", "·", out)
    out = soften_weak_startup_support_prose(out)
    out = repair_korea_adjacent_token_duplication(out)
    out = _scrub_awkward_korea_memo_phrases(out)
    out = _soften_korea_imperative_prose(out)
    return re.sub(r"\s+", " ", out).strip()


def _korea_top_axis(items: Sequence[Mapping[str, Any]]) -> str:
    titles = [
        _short_title(_text(item.get("korean_title") or item.get("headline")))
        for item in items
        if isinstance(item, dict)
    ]
    titles = [title for title in titles if title]
    if len(titles) >= 2:
        return "·".join(titles[:2])
    if titles:
        return titles[0]
    return _theme_phrase(items)


def _korea_industry_label(value: str) -> str:
    """Map a category slug or taxonomy display label to approved customer prose.

    Reader-facing industry axes are an **allowlist**: a value that is not an
    approved customer label yields "" and is dropped from the copy.  There is
    deliberately no passthrough.  On 2026-09-07 a retired internal category
    ("global_to_korea_translation" / "글로벌→한국 번역 신호") mapped to itself and
    rendered verbatim as an industry axis beside "스타트업 투자" and "로봇 자동화",
    telling customers KeeSuri Korea is translated Global.  A label this layer has
    not explicitly approved must never reach the customer surface again.
    """
    raw = _text(value)
    if not raw:
        return ""
    canonical = canonical_korea_category(raw)
    if canonical in _KOREA_INDUSTRY_LABELS:
        return _KOREA_INDUSTRY_LABELS[canonical]
    if raw in _KOREA_SLASH_LABEL_TO_PROSE:
        return _KOREA_SLASH_LABEL_TO_PROSE[raw]
    if raw in _KOREA_INLINE_SLASH_TO_PROSE:
        return _KOREA_INLINE_SLASH_TO_PROSE[raw]
    return ""


def _korea_item_industry_label(item: Mapping[str, Any]) -> str:
    """Avoid expanding a combined selection category into unsupported topics."""
    label = _korea_industry_label(_text(item.get("category_label_ko") or item.get("primary_category")))
    evidence = " ".join(_text(item.get(k)) for k in (
        "korean_title", "headline", "summary", "what_happened",
    )).lower()
    if label == "배터리·에너지":
        battery = any(x in evidence for x in ("배터리", "이차전지", "2차전지", "전기차", "battery"))
        energy = any(x in evidence for x in ("에너지", "전력", "원전", "발전", "전기본", "송전"))
        if battery and energy:
            return label
        return "배터리" if battery else "에너지" if energy else ""
    if label == "스타트업 투자":
        if any(x in evidence for x in ("스타트업", "창업", "벤처", "startup")):
            return label
        return "기업 투자" if any(x in evidence for x in ("투자", "증자", "지분", "자금", "인수")) else ""
    return label


def _join_korea_industry_phrase(industries: Sequence[str], *, sep: str = "·") -> str:
    """Join industry labels without repeating the leading '국내 ' after the first item.

    Prevents artifacts like "공공·국내" when "국내 정책·규제" · "국내 반도체…" are joined.
    """
    cleaned: List[str] = []
    for idx, label in enumerate(industries):
        text = _text(label)
        if not text:
            continue
        if idx > 0 and text.startswith("국내 "):
            text = text[len("국내 ") :]
        if text and text not in cleaned:
            cleaned.append(text)
    return sep.join(cleaned)


def _strip_keysuri_judgment_label_prefix(text: str) -> str:
    out = _text(text)
    out = re.sub(r"^키수리\s*판단\s*[:：]\s*", "", out)
    return out.strip()


def _declarative_risk_statement(line: str) -> str:
    out = finalize_korea_visible_field(line)
    if not out:
        return ""
    stripped = re.sub(r"[?？]+\s*$", "", out).strip()
    if not stripped:
        return ""
    question_markers = (
        "무엇일까요",
        "무엇일까",
        "무엇인가",
        "무엇인지",
        "어떨까요",
        "될까요",
        "있을까요",
        "얼마나",
        "이어질 것인가",
        "어떻게",
        "무엇을",
        "몇 ",
        "인가",
    )
    if "?" in out or any(marker in stripped for marker in question_markers):
        topic = re.sub(r"[?？].*$", "", stripped).strip()
        topic = re.sub(
            r"\s*(?:무엇일까요|무엇일까|무엇인가|무엇인지|어떨까요|될까요|있을까요)\s*$",
            "",
            topic,
        ).strip()
        topic = re.sub(r"(?:구체적인\s*)?영향은\s*$", "영향", topic).strip()
        topic = re.sub(r"(?:은|는|이|가|을|를|에|의)\s*$", "", topic).strip()
        if any(marker in topic for marker in question_markers):
            topic = ""
        if len(topic) >= 8:
            return f"{topic}에 대한 불확실성과 검증 공백이 리스크로 남아 있습니다."
        return "세부 방향·규모·일정에 대한 불확실성이 리스크로 남아 있습니다."
    if not _sentence_ends_complete_korean(stripped):
        stripped = finalize_korea_visible_field(stripped)
    if stripped and not stripped.endswith((".", "!")):
        stripped += "."
    return stripped


def _build_global_impact_block(
    items: Sequence[Mapping[str, Any]],
    cleaned_body: str,
) -> str:
    items = [item for item in items if isinstance(item, dict)]
    global_pressure: List[str] = []
    if any(_is_global_signal_item(item) for item in items):
        global_pressure.append("해외 빅테크·플랫폼 일정")
    blob = " ".join(_item_blob(item) for item in items)
    if any(marker in blob for marker in _GLOBAL_MARKERS):
        global_pressure.append("글로벌 공급망·인프라 변화")
    pressure = "·".join(global_pressure[:2]) if global_pressure else "글로벌 AI 인프라·플랫폼 경쟁"
    body = (
        f"글로벌 AI 인프라·플랫폼 경쟁과 반도체 공급망·로봇과 AI 에이전트 축은 "
        f"{attach_or(pressure, CONJUNCTION, pressure + ' 축과')} 맞물려 한국 기업·스타트업·공급망과 정책·자본시장에 압력을 전달합니다. "
        f"한국 쪽에서는 해외 인프라·조달 구조 변화에 맞춰 투자·조달·파트너십 우선순위를 "
        f"재배치해야 하는 단계입니다."
    )
    return clamp_korea_block(finalize_korea_visible_field(body))


def _build_domestic_industry_block(items: Sequence[Mapping[str, Any]]) -> str:
    items = [item for item in items if isinstance(item, dict)]
    industries: List[str] = []
    for item in items:
        cat = _korea_item_industry_label(item)
        if cat and cat not in industries:
            industries.append(cat)
    industry_phrase = _join_korea_industry_phrase(industries[:3], sep=", ") or "국내 테크"
    body = (
        f"국내 TOP5는 {industry_phrase} 관련 소식을 다룹니다. "
        f"개별 사업의 일정과 조달·투자 단계는 각 기사의 확인된 내용을 따릅니다."
    )
    return clamp_korea_block(finalize_korea_visible_field(body))


def _build_opportunity_block(items: Sequence[Mapping[str, Any]]) -> str:
    lines: List[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        polished = polish_weak_startup_support_item_fields(item)
        label, explanation = _item_judgment(polished)
        # Weak regional support contests are observation-only — never opportunity bullets.
        if is_weak_startup_support_item(
            " ".join(
                _text(polished.get(k))
                for k in ("korean_title", "headline", "what_happened", "why_now")
            )
        ):
            continue
        if label in _OPPORTUNITY_LABELS:
            line = explanation or _first_sentences(
                _text(polished.get("owner_angle") or polished.get("next_day_impact_line")), 1
            )
            line = remove_truncated_headline_fragments(line)
            if line and line not in lines:
                lines.append(line)
    if not lines:
        for item in items[:2]:
            if not isinstance(item, dict):
                continue
            if is_weak_startup_support_item(
                " ".join(_text(item.get(k)) for k in ("korean_title", "headline", "what_happened"))
            ):
                continue
            impact = sanitize_visible_impact_line(
                _text(item.get("next_day_impact_line") or item.get("owner_action_line")),
                category=str(item.get("primary_category") or ""),
            )
            if impact and impact not in lines:
                lines.append(impact)
    if not lines:
        lines = [
            "국내 파트너십·투자 후속 일정이 열리면 실행 속도를 앞당길 여지가 있습니다.",
            "정책·조달 신호가 맞물리면 밸류체인 내 협력 포인트가 분명해질 수 있습니다.",
        ]
    return _format_bullets(lines[:3])


def _build_risk_block(
    items: Sequence[Mapping[str, Any]],
    uncertainty: str,
) -> str:
    lines: List[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        label, explanation = _item_judgment(item)
        hype = _text(item.get("hype_caution"))
        if label in _RISK_LABELS and explanation:
            line = _declarative_risk_statement(explanation)
            if line and line not in lines:
                lines.append(line)
        elif hype:
            line = _declarative_risk_statement(hype)
            if line and line not in lines:
                lines.append(line)
        if item.get("detail_insufficient"):
            line = "세부 수치·일정은 공개 요약만으로는 아직 제한적입니다."
            if line not in lines:
                lines.append(line)
    unc_lines = [
        _declarative_risk_statement(line)
        for line in coerce_visible_lines(uncertainty)
        if _text(line)
    ]
    for line in unc_lines[:2]:
        if line and line not in lines:
            lines.append(line)
    if not lines:
        lines = [
            "과장된 해석이나 보도자료 톤은 아직 단정하지 않고 분리해서 보겠습니다.",
            "세부 일정·수치가 공식 확인되기 전까지는 판단을 보류하는 편이 안전합니다.",
        ]
    return _format_bullets(lines[:3])


def _build_keysuri_judgment_block(items: Sequence[Mapping[str, Any]]) -> str:
    labels: List[str] = []
    explanations: List[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        label, explanation = _item_judgment(item)
        if label and label not in labels:
            labels.append(label)
        if explanation and explanation not in explanations:
            explanations.append(_strip_keysuri_judgment_label_prefix(explanation))
    if explanations:
        core = " ".join(explanations[:2])
    elif labels:
        core = f"오늘 신호는 {', '.join(labels[:3])} 관점에서 균형 있게 관찰하는 편이 안전합니다."
    else:
        core = (
            "오늘 신호는 단기 과장과 구조 변화를 구분해 보는 것이 중요합니다. "
            "확인 가능한 범위 안에서만 실행 포인트를 좁혀 가겠습니다."
        )
    return clamp_korea_block(
        f"{finalize_korea_visible_field(core)} "
        f"주인님께서는 협력·조달·투자 우선순위를 내일 의사결정 기준에 맞춰 점검하시면 됩니다."
    )


def build_korea_one_line_checkpoint(
    top5_items: Sequence[Mapping[str, Any]],
    *,
    existing: str = "",
) -> str:
    """Synthesize a Korea-market observation from global+domestic TOP5 (not item recap).

    Model-authored checkpoints are kept when they are substantive, but they are
    customer-visible prose and must clear the same normalizer as every other
    Korea visible field: 2026-08-14 shipped a model checkpoint containing the
    compact label "AI/로봇", which post-render QA correctly blocked
    (korea_visible_text_customer_slash_label_artifact) because this passthrough
    returned the raw text unnormalized.
    """
    existing = remove_truncated_headline_fragments(_text(existing))
    thin_markers = (
        "먼저 보시면 됩니다",
        "내일 영향을 줄",
        "한 가지",
        "사업 전략을 구체화",
        "사업 전략을 점검",
        "사업 전략을 재점검",
    )
    if existing and not any(marker in existing for marker in thin_markers):
        if "한국" in existing or "국내" in existing or "글로벌" in existing:
            if len(existing) >= 28:
                return sanitize_korea_customer_prose(existing)

    items = [i for i in top5_items if isinstance(i, dict)][:5]
    theme = _theme_phrase(items)
    axis = theme

    opportunity = False
    risk = False
    for item in items:
        label, _ = _item_judgment(item)
        if label in _OPPORTUNITY_LABELS:
            opportunity = True
        if label in _RISK_LABELS or item.get("hype_caution") or item.get("detail_insufficient"):
            risk = True

    if opportunity and risk:
        move = "기회와 리스크가 동시에 이동"
    elif opportunity:
        move = "실행·협력 기회 신호가 앞으로 이동"
    elif risk:
        move = "일정·수치 불확실성과 리스크 관리 압력이 앞으로 이동"
    else:
        move = "구조 변화 판단 압력이 앞으로 이동"

    return sanitize_korea_customer_prose(
        f"글로벌·국내 TOP5를 종합하면, {axis} 축에서 한국 시장의 관건은 {move}하고 있습니다. "
        f"내일은 관련 지표부터 먼저 확인하고, 숫자가 확정되기 전까지는 판단을 보류하시면 됩니다."
    )


def structure_korea_deep_dive(
    body: str,
    top5_items: Sequence[Mapping[str, Any]],
    *,
    uncertainty: str = "",
) -> List[Dict[str, str]]:
    """Return five Korea deep-dive contract blocks for visible rendering."""
    items = [i for i in top5_items if isinstance(i, dict)][:5]
    cleaned_body = remove_truncated_headline_fragments(
        dedupe_sentences_in_paragraph(remove_internal_glue(_text(body)))
    )

    sections: List[Dict[str, str]] = [
        {"label": "글로벌 영향", "body": _build_global_impact_block(items, cleaned_body)},
        {"label": "국내 산업 영향", "body": _build_domestic_industry_block(items)},
        {"label": "기회 요인", "body": _build_opportunity_block(items)},
        {"label": "위험 요인", "body": _build_risk_block(items, uncertainty)},
        {"label": "키수리 판단", "body": _build_keysuri_judgment_block(items)},
    ]
    return [s for s in sections if _text(s.get("body")) and _text(s.get("label"))]


def korea_market_lens_axis_hits(text: str) -> List[str]:
    """Return which market-signal lenses (stock/bond/FX/rate/policy/...) a text touches."""
    blob = _text(text)
    if not blob:
        return []
    return [
        axis
        for axis, keywords in KOREA_MARKET_LENS_AXIS_KEYWORDS.items()
        if any(keyword in blob for keyword in keywords)
    ]


def korea_market_lens_axis_count(text: str) -> int:
    return len(korea_market_lens_axis_hits(text))


def korea_market_lens_insufficient(text: str, *, minimum: int = 3) -> bool:
    """True when a Korea briefing body connects to fewer than ``minimum`` market lenses."""
    return korea_market_lens_axis_count(text) < minimum


def korea_everyday_impact_term_hits(text: str) -> List[str]:
    """Return reader-facing impact terms that make market news tangible."""
    blob = _text(text)
    if not blob:
        return []
    return [term for term in KOREA_EVERYDAY_IMPACT_TERMS if term in blob]


def korea_everyday_impact_lens_insufficient(text: str, *, minimum: int = 4) -> bool:
    """True when Korea Tech stays abstract instead of translating impact downward."""
    return len(korea_everyday_impact_term_hits(text)) < minimum


def korea_upper_layer_only_without_everyday_lens(
    text: str,
    *,
    upper_minimum: int = 3,
    everyday_minimum: int = 3,
) -> bool:
    """True when capital/procurement language appears without everyday impact translation."""
    blob = _text(text)
    if not blob:
        return False
    upper_hits = sum(blob.count(term) for term in KOREA_UPPER_LAYER_MARKET_TERMS)
    everyday_hits = len(korea_everyday_impact_term_hits(blob))
    return upper_hits >= upper_minimum and everyday_hits < everyday_minimum


def korea_defensive_market_phrase_overused(text: str, *, limit: int = 2) -> bool:
    """True when Korea Tech repeatedly hides behind 'limited direct impact' phrasing."""
    blob = _text(text)
    if not blob:
        return False
    return sum(blob.count(phrase) for phrase in KOREA_DEFENSIVE_MARKET_PHRASES) >= limit


def korea_cliche_phrase_counts(text: str) -> Dict[str, int]:
    blob = _text(text)
    if not blob:
        return {}
    return {
        phrase: blob.count(phrase)
        for phrase in KOREA_NEWS_SUMMARY_CLICHE_PHRASES
        if blob.count(phrase)
    }


def korea_cliche_phrase_overused(text: str, *, per_phrase_limit: int = 3, total_limit: int = 5) -> bool:
    """True when press-release cliches repeat enough to read like an auto-summary."""
    counts = korea_cliche_phrase_counts(text)
    if any(count >= per_phrase_limit for count in counts.values()):
        return True
    return sum(counts.values()) >= total_limit


def korea_risk_lacks_hold_criteria(text: str) -> bool:
    """True when a risk block never states what to hold off on / not assume yet."""
    blob = _text(text)
    if not blob:
        return True
    return not any(marker in blob for marker in KOREA_RISK_HOLD_CRITERIA_MARKERS)


def korea_checkpoint_lacks_confirm_and_hold(text: str) -> bool:
    """True unless checkpoint states both what to confirm first and what to hold off on."""
    blob = _text(text)
    if not blob:
        return True
    has_confirm = any(marker in blob for marker in ("확인", "체크포인트", "먼저"))
    has_hold = any(marker in blob for marker in ("보류", "단정", "아직"))
    return not (has_confirm and has_hold)


def korea_deep_dive_repeats_top5_headline(
    sections: Sequence[Mapping[str, str]],
    top5_items: Sequence[Mapping[str, Any]],
    *,
    min_len: int = 8,
) -> bool:
    """True when a deep-dive block simply restates a TOP5 headline verbatim.

    Deep-dive must synthesize a market-structure judgment across the five items,
    not recap them one by one, so a literal headline match is a regression signal.
    """
    titles = [
        _text(item.get("korean_title") or item.get("headline"))
        for item in top5_items
        if isinstance(item, dict)
    ]
    titles = [title for title in titles if len(title) >= min_len]
    if not titles:
        return False
    for section in sections:
        body = _text(section.get("body")) if isinstance(section, Mapping) else ""
        if not body:
            continue
        if any(title in body for title in titles):
            return True
    return False


def infer_korea_market_lenses(item: Mapping[str, Any], *, max_lenses: int = 3) -> List[str]:
    """Resolve market lenses for a Korea TOP5 card: explicit field first, then keyword inference."""
    explicit = item.get("market_lens") or item.get("signal_type")
    if isinstance(explicit, (list, tuple)):
        lenses = [_text(x) for x in explicit if _text(x)]
        if lenses:
            return lenses[:max_lenses]
    elif _text(explicit):
        # Split on '·' and ',' only — '/' is part of the label 채권/금리.
        parts = [p.strip() for p in re.split(r"[·,]", _text(explicit)) if p.strip()]
        if parts:
            return parts[:max_lenses]

    blob = " ".join(
        (
            _item_blob(item),
            _text(item.get("keysuri_judgment") if isinstance(item.get("keysuri_judgment"), str) else ""),
            _text(item.get("next_day_impact_line")),
        )
    )
    lenses = [
        label
        for label, keywords in _KOREA_MARKET_LENS_RULES
        if any(keyword in blob for keyword in keywords)
    ]
    return lenses[:max_lenses] if lenses else [KOREA_MARKET_LENS_FALLBACK]


def build_korea_market_impact_line(item: Mapping[str, Any], *, rank: int = 0) -> str:
    """Market-impact line for a Korea card: explicit market_impact field wins, else lens-based."""
    explicit = _text(item.get("market_impact") or item.get("market_impact_line"))
    if explicit:
        return finalize_korea_visible_field(explicit)
    lenses = infer_korea_market_lenses(item)
    pool = _KOREA_MARKET_IMPACT_POOLS.get(
        lenses[0], _KOREA_MARKET_IMPACT_POOLS[KOREA_MARKET_LENS_FALLBACK]
    )
    return pool[max(rank - 1, 0) % len(pool)]


def build_korea_tomorrow_checkpoint_parts(item: Mapping[str, Any]) -> tuple[str, str]:
    """Return (confirm-first, hold-off) phrases for a Korea card's tomorrow checkpoint."""
    watch = _item_watch_lines(item)
    confirm = clamp_action_line(watch[0], max_chars=90) if watch else ""
    if not confirm:
        title = _short_title(_text(item.get("korean_title") or item.get("headline"))) or "핵심 신호"
        confirm = f"{title} 후속 발표·일정"
    confirm = _finalize_follow_check_item(
        compress_to_follow_check_item(sanitize_korea_customer_prose(confirm)),
        memo_lines=set(),
    )

    # The hold field names what is NOT yet confirmed (숫자/일정/계약/실행) —
    # never a verbatim reuse of the card's "키수리 판단" explanation (that
    # copy-paste rendered the same risk sentence twice in one card).
    hold = ""
    if _text(item.get("hype_caution")):
        hold = clamp_action_line(_text(item.get("hype_caution")), max_chars=90)
    if not hold:
        label, _explanation = _item_judgment(item)
        if label in _RISK_LABELS:
            hold = "실제 파급 범위와 일정 — 아직 숫자로 확인되지 않았습니다"
        elif label in _OPPORTUNITY_LABELS:
            hold = "계약·수주·실적 숫자가 따라오는지는 아직 확인되지 않았습니다"
    if not hold:
        hold = "숫자·일정이 확인되지 않은 기대감"
    return confirm, hold


_KOREA_PROPAGATION_GENERIC_AXES: frozenset[str] = frozenset(
    {
        "관련 업종",
        "소부장 협력사",
        "개인 투자자",
        "시장 참여자",
        "국내 기업",
        "관련 기업",
    }
)

_KOREA_PROPAGATION_ENTITY_RE = re.compile(
    r"("
    r"[가-힣A-Za-z0-9&]{2,}(?:전자|바이오|화학|에너지|모터스|중공업|건설|증권|은행|통신|소프트|하이닉스)?"
    r"|삼성(?:전자)?|SK(?:하이닉스|온|이노베이션)?|LG(?:에너지솔루션|전자)?|현대(?:차|자동차)?"
    r"|포스코(?:퓨처엠|홀딩스)?|네이버|카카오|한화(?:에어로스페이스|시스템)?"
    r"|한국은행|산업통상자원부|과기정통부|공정위|금감원|기재부"
    r"|NVIDIA|OpenAI|TSMC|ASML|Intel|AMD|Google|Microsoft|Apple|Tesla"
    r")"
)

_LAST_KOREA_MARKET_IMPACT_DIAGNOSTICS: Dict[str, Any] = {
    "section_included": False,
    "grounding_article_ranks": [],
    "grounding_news_ids": [],
    "concrete_entities": [],
    "omission_reason": "not_evaluated",
    "generic_template_rejection_count": 0,
    "item_count": 0,
}


def last_korea_market_impact_diagnostics() -> Dict[str, Any]:
    """Diagnostics from the most recent build_korea_market_impact_summary call."""
    return dict(_LAST_KOREA_MARKET_IMPACT_DIAGNOSTICS)


def _korea_propagation_concrete_entity(item: Mapping[str, Any]) -> str:
    """Pull a concrete entity/event token from an article — never a generic audience bucket."""
    blobs = (
        _text(item.get("korean_title") or item.get("headline")),
        _text(item.get("what_happened") or item.get("summary")),
        _text(item.get("owner_angle") or item.get("business_implication")),
        _text(item.get("market_impact")),
        _text(item.get("selection_reason")),
    )
    for blob in blobs:
        if not blob:
            continue
        # Prefer a quoted proper name or leading company phrase before a comma.
        quoted = re.search(r"[『「\"']([^』」\"']{2,40})[』」\"']", blob)
        if quoted:
            cand = quoted.group(1).strip()
            if cand and cand not in _KOREA_PROPAGATION_GENERIC_AXES:
                return cand
        head = blob.split(",")[0].split("，")[0].strip()
        match = _KOREA_PROPAGATION_ENTITY_RE.search(head) or _KOREA_PROPAGATION_ENTITY_RE.search(blob)
        if match:
            return match.group(1).strip()
        # Numeric/schedule hooks count as concrete grounding.
        amount = re.search(r"\d+(?:\.\d+)?\s*(?:조|억|만|달러|원|%|건)", blob)
        if amount and head:
            short = _short_title(head, max_len=28)
            if short:
                return short
    title = _short_title(_text(item.get("korean_title") or item.get("headline")), max_len=28)
    if title and title not in _KOREA_PROPAGATION_GENERIC_AXES:
        # Reject titles that are only thematic without a concrete noun.
        if re.search(r"[가-힣A-Za-z0-9]{2,}", title):
            return title
    return ""


def _korea_propagation_check_hook(item: Mapping[str, Any], entity: str) -> str:
    """Concrete observation hook grounded in the article fields."""
    for key in ("next_day_impact_line", "owner_action_line", "market_impact", "next_watch"):
        raw = _text(item.get(key))
        if not raw:
            continue
        # Prefer a clause that mentions a decision number/schedule/contract.
        if any(tok in raw for tok in ("계약", "일정", "수주", "발주", "도입", "규제", "금액", "물량", "공급")):
            return clamp_action_line(raw, max_chars=90)
    what = _text(item.get("what_happened") or item.get("summary"))
    if any(tok in what for tok in ("계약", "투자", "정책", "규제", "공급", "IPO", "수주")):
        return f"{entity} 관련 계약·일정·금액이 숫자로 따라오는지"
    return f"{entity} 후속 공식 발표·도입 일정"


def build_korea_market_impact_summary(items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Article-grounded propagation paths (0–3). Omit when fewer than two concrete paths.

    Generic audience-bucket axes are rejected. Each retained row must name a
    concrete entity derived from a TOP5 article and map back to rank/news_id.
    """
    global _LAST_KOREA_MARKET_IMPACT_DIAGNOSTICS
    items = [i for i in items if isinstance(i, dict)]
    generic_rejects = 0
    grounded: List[Dict[str, Any]] = []
    seen_entities: set[str] = set()

    for idx, item in enumerate(items[:5], start=1):
        rank = int(item.get("rank") or idx)
        news_id = str(
            item.get("news_id")
            or item.get("source_id")
            or item.get("id")
            or ""
        ).strip()
        entity = _korea_propagation_concrete_entity(item)
        if not entity:
            generic_rejects += 1
            continue
        entity_key = entity.lower()
        if entity_key in seen_entities:
            continue
        if entity in _KOREA_PROPAGATION_GENERIC_AXES:
            generic_rejects += 1
            continue
        axis = entity if len(entity) <= 24 else _short_title(entity, max_len=24)
        if axis in _KOREA_PROPAGATION_GENERIC_AXES:
            generic_rejects += 1
            continue
        check = _korea_propagation_check_hook(item, entity)
        body = (
            f"{entity} 신호가 실제 계약·발주·도입 일정으로 이어지는 경로를 보면 됩니다. "
            f"확인 기준: {check}."
        )
        # Avoid duplicating evening-memo / 바로 볼 것 tone.
        if any(tok in body for tok in ("바로 볼 것", "기회 요인", "위험 요인", "퇴근 전 메모")):
            generic_rejects += 1
            continue
        seen_entities.add(entity_key)
        grounded.append(
            {
                "axis": axis,
                "body": body,
                "rank": rank,
                "news_id": news_id,
                "entities": [entity],
            }
        )
        if len(grounded) >= 3:
            break

    if len(grounded) < 2:
        reason = "fewer_than_two_grounded_paths"
        if not items:
            reason = "no_top5_items"
        elif not grounded:
            reason = "no_concrete_entities"
        _LAST_KOREA_MARKET_IMPACT_DIAGNOSTICS = {
            "section_included": False,
            "grounding_article_ranks": [r["rank"] for r in grounded],
            "grounding_news_ids": [r["news_id"] for r in grounded if r.get("news_id")],
            "concrete_entities": [e for r in grounded for e in (r.get("entities") or [])],
            "omission_reason": reason,
            "generic_template_rejection_count": generic_rejects,
            "item_count": len(grounded),
        }
        return []

    _LAST_KOREA_MARKET_IMPACT_DIAGNOSTICS = {
        "section_included": True,
        "grounding_article_ranks": [r["rank"] for r in grounded],
        "grounding_news_ids": [r["news_id"] for r in grounded if r.get("news_id")],
        "concrete_entities": [e for r in grounded for e in (r.get("entities") or [])],
        "omission_reason": "",
        "generic_template_rejection_count": generic_rejects,
        "item_count": len(grounded),
    }
    return grounded


# Note: "여부를" is NOT in the particle group — "…공개 여부를 확인하세요" must
# compress to "…공개 여부" (the 여부 IS the observation point), not "…공개".
_FOLLOW_VERB_TAIL_RE = re.compile(
    r"\s*(?:을|를)?\s*(?:먼저\s*)?"
    r"(?:[가-힣]+(?:하세요|하십시오)|확인해\s*보세요|보세요|보시면 됩니다|하시면 됩니다)"
    r"[.!]?$"
)

# Declarative closings that must also compress to observation stems.
# Without this, "…확인해야 합니다" survived compression and then got " 여부"
# glued on → "확인해야 합니다 여부".
_FOLLOW_DECLARATIVE_TAIL_RE = re.compile(
    r"\s*(?:을|를)?\s*(?:먼저\s*)?"
    r"(?:"
    r"확인해야\s*합니다|주시해야\s*합니다|점검해야\s*합니다|"
    r"살펴봐야\s*합니다|봐야\s*합니다|"
    r"필요합니다|중요합니다|"
    r"[가-힣]+해야\s*합니다"
    r")"
    r"[.!]?$"
)

# Safety net: a follow item must never end in an imperative — "…비교 분석하세요
# 확인" was the production double-ending artifact.
_TRAILING_IMPERATIVE_RE = re.compile(r"(?:하세요|하십시오)[.!]?$")

# Complete-sentence endings that must never receive a glued " 여부".
_COMPLETE_SENTENCE_TAIL_RE = re.compile(
    r"(?:"
    r"합니다|해야\s*합니다|필요합니다|중요합니다|"
    r"입니다|됩니다|있습니다|보겠습니다|"
    r"보면\s*됩니다|좁혀\s*보면\s*됩니다|이어서\s*보면\s*됩니다|"
    r"함께\s*보면\s*됩니다|확인\s*지점입니다|"
    r"하세요|하십시오"
    r")[.!]?$"
)

# Finished clause + glued "여부" — never allowed in customer follow/checkpoint text.
_FORBIDDEN_YEUBU_GLUE_RE = re.compile(
    r"(?:"
    r"합니다|해야\s*합니다|필요합니다|중요합니다|"
    r"입니다|됩니다|있습니다|보겠습니다|"
    r"보면\s*됩니다|확인\s*지점입니다"
    r")\s+여부"
)

# Incomplete clause tails that must not reach the customer follow list.
_INCOMPLETE_FOLLOW_TAIL_RE = re.compile(
    r"(?:지속적으로|계속|관련|중심으로|통해|따라|이어지는|변화|동향)$"
)

_FOLLOW_FALLBACK = "후속 일정은 아직 확인되지 않았습니다."


def compress_to_follow_check_item(line: str) -> str:
    """Compress a memo-style action sentence into a noun/observation phrase.

    바로 볼 것 entries are observation points, not commands: the memo keeps the
    full "…를 확인하세요" closing sentence, the follow block gets the bare
    subject ("협력사·소부장 물량으로 번지는지", "후속 공시 일정"). Nothing is
    glued onto the stem — the old "{stem} 확인" suffix produced the
    "…하세요 확인" artifact whenever the verb tail wasn't recognized.
    Declarative tails ("…해야 합니다" / "…필요합니다") are stripped the same way
    so build_korea_follow_hold_blocks never glues " 여부" onto a finished clause.

    Finished observational closings ("…입니다" / "…보면 됩니다") are kept intact —
    they must not be compressed into stems that then receive a glued "여부".
    """
    out = _strip_glued_yeobu(_text(line)).rstrip(".")
    if re.search(
        r"(?:입니다|됩니다|있습니다|보겠습니다|보면\s*됩니다|확인\s*지점입니다)[.!]?$",
        out,
    ):
        return out
    for pattern in (_FOLLOW_VERB_TAIL_RE, _FOLLOW_DECLARATIVE_TAIL_RE):
        match = pattern.search(out)
        if match:
            prefix = out[: match.start()].rstrip(" ,·")
            prefix = re.sub(r"(?:을|를|이|가|은|는|에)$", "", prefix).rstrip(" ,·")
            if prefix:
                return prefix
    stripped = _TRAILING_IMPERATIVE_RE.sub("", out).rstrip(" ,·")
    return stripped or out


def _follow_item_may_receive_yeobu(short: str) -> bool:
    """Only bare noun/observation stems may get a trailing '여부' marker."""
    text = _text(short)
    if not text:
        return False
    if text.endswith("여부"):
        return False
    if _COMPLETE_SENTENCE_TAIL_RE.search(text):
        return False
    if _FORBIDDEN_YEUBU_GLUE_RE.search(text):
        return False
    if _INCOMPLETE_FOLLOW_TAIL_RE.search(text):
        return False
    if has_incomplete_korean_sentence_ending(text):
        return False
    return True


def _strip_glued_yeobu(text: str) -> str:
    """Remove '여부' glued onto a finished clause; keep legitimate noun-phrase 여부."""
    out = _text(text)
    if not out:
        return ""
    return _FORBIDDEN_YEUBU_GLUE_RE.sub(
        lambda m: m.group(0)[: -len("여부")].rstrip(),
        out,
    ).rstrip(" ,·")


def _ensure_follow_sentence_period(text: str) -> str:
    out = _text(text)
    if not out:
        return ""
    if out.endswith((".", "!", "?")):
        return out
    if _COMPLETE_SENTENCE_TAIL_RE.search(out):
        return f"{out}."
    return out


def _complete_incomplete_follow_stem(text: str) -> str:
    """Turn a truncated follow stem into a safe observational sentence."""
    out = _text(text).rstrip(" ,·")
    if not out:
        return _FOLLOW_FALLBACK

    if out.endswith("지속적으로"):
        stem = out[: -len("지속적으로")].rstrip(" ,·")
        if not stem:
            return _FOLLOW_FALLBACK
        return _ensure_follow_sentence_period(f"{stem} 이어서 보면 됩니다")

    if out.endswith(("통해", "따라", "중심으로", "관련", "계속")):
        return _ensure_follow_sentence_period(f"{out} 후속 일정을 이어서 보면 됩니다")

    if out.endswith(("이어지는", "변화", "동향")):
        return _ensure_follow_sentence_period(f"{out}만 이어서 보면 됩니다")

    if has_incomplete_korean_sentence_ending(out) or _INCOMPLETE_FOLLOW_TAIL_RE.search(out):
        return _FOLLOW_FALLBACK

    return out


def _finalize_follow_check_item(short: str, *, memo_lines: set[str]) -> str:
    """Turn a compressed stem into a complete follow-list entry (no 여부 glue)."""
    text = _strip_glued_yeobu(_text(short))
    if not text:
        return _FOLLOW_FALLBACK

    # Already a finished sentence (…입니다 / …됩니다 / …보면 됩니다) — keep it.
    if _COMPLETE_SENTENCE_TAIL_RE.search(text):
        # Imperative leftovers should not reach the customer list.
        if re.search(r"(?:하세요|하십시오)[.!]?$", text):
            return _FOLLOW_FALLBACK
        if re.search(
            r"(?:해야\s*합니다|확인해야\s*합니다|주시해야\s*합니다|"
            r"점검해야\s*합니다|필요합니다|중요합니다)[.!]?$",
            text,
        ) and not re.search(
            r"(?:입니다|됩니다|있습니다|보겠습니다|보면\s*됩니다|확인\s*지점입니다)[.!]?$",
            text,
        ):
            return _FOLLOW_FALLBACK
        return _ensure_follow_sentence_period(text)

    if _INCOMPLETE_FOLLOW_TAIL_RE.search(text) or has_incomplete_korean_sentence_ending(text):
        return _complete_incomplete_follow_stem(text)

    if text in memo_lines and _follow_item_may_receive_yeobu(text):
        candidate = f"{text} 여부"
        if _FORBIDDEN_YEUBU_GLUE_RE.search(candidate):
            return _FOLLOW_FALLBACK
        return candidate

    if len(text) < 4:
        return _FOLLOW_FALLBACK
    return text


def build_korea_follow_hold_blocks(items: Sequence[Mapping[str, Any]]) -> Dict[str, List[str]]:
    """Follow-now vs hold-off lists — the core split from a plain news summary."""
    items = [i for i in items if isinstance(i, dict)]
    memo_lines = set(_collect_memo_action_lines(items))
    follow: List[str] = []
    for line in _collect_memo_action_lines(items):
        short = compress_to_follow_check_item(line)
        short = _finalize_follow_check_item(short, memo_lines=memo_lines)
        if short and short not in follow:
            follow.append(short)
        if len(follow) >= 3:
            break
    if not follow:
        follow = ["오늘 신호의 후속 발표·일정 확인"]

    hold: List[str] = []
    for item in items:
        # The hold list states what is NOT yet confirmed — never a verbatim
        # copy of the card's "키수리 판단" risk sentence (the same sentence
        # would then appear three times in one briefing: judgment, 위험 요인,
        # 보류할 것).
        label, _explanation = _item_judgment(item)
        line = ""
        if label in _RISK_LABELS:
            subject = _short_title(_text(item.get("korean_title") or item.get("headline")))
            if subject:
                line = f"{subject} — 실제 파급 규모는 아직 숫자로 확인되지 않았습니다."
        elif _text(item.get("hype_caution")):
            line = _declarative_risk_statement(_text(item.get("hype_caution")))
        if line and line not in hold:
            hold.append(line)
        if len(hold) >= 3:
            break
    for default in (
        "숫자·일정이 확인되지 않은 기대감은 아직 단정하지 않겠습니다.",
        "정책 발표와 실제 예산·조달 집행은 분리해서 보겠습니다.",
    ):
        if len(hold) >= 2:
            break
        if default not in hold:
            hold.append(default)
    return {"follow": follow[:3], "hold": hold[:3]}


def build_korea_market_frame_line(items: Sequence[Mapping[str, Any]]) -> str:
    """One market-structure frame connecting today's five signals (not a TOP5 recap)."""
    items = [i for i in items if isinstance(i, dict)]
    theme = _theme_phrase(items)
    industries: List[str] = []
    for item in items:
        cat = _korea_item_industry_label(item)
        if cat and cat not in industries:
            industries.append(cat)
    industry_phrase = _join_korea_industry_phrase(industries[:3], sep=", ") or "국내 테크"
    return (
        f"오늘은 {industry_phrase} 관련 신호를 살펴봅니다. "
        f"각 소식의 발주·일정·정책 단계는 개별 근거에 따라 확인합니다."
    )


def remove_internal_glue(text: str) -> str:
    out = _text(text)
    out = _TRUNCATED_GLUE_RE.sub("", out)
    out = _GENERIC_AXIS_RE.sub("", out)
    opener = "한국 기업·정책으로 읽으면, 오늘 선정된 신호는 국내 적용과 내일 영향이 겹치는 흐름입니다."
    out = out.replace(opener, "").strip()
    return re.sub(r"\n\s*\n+", "\n\n", out).strip()


def _collect_memo_action_lines(items: Sequence[Mapping[str, Any]]) -> List[str]:
    action_lines: List[str] = []
    for item in items:
        for line in _item_watch_lines(item):
            cleaned = clamp_action_line(remove_truncated_headline_fragments(line))
            cleaned = _finalize_follow_check_item(
                compress_to_follow_check_item(cleaned),
                memo_lines=set(),
            )
            if cleaned and cleaned not in action_lines:
                action_lines.append(cleaned)
            if len(action_lines) >= 3:
                return action_lines[:3]
    while len(action_lines) < 2 and items:
        idx = len(action_lines)
        item = items[min(idx, len(items) - 1)]
        title = _short_title(_text(item.get("korean_title") or item.get("headline"))) or "핵심 신호"
        fallback = _finalize_follow_check_item(
            compress_to_follow_check_item(clamp_action_line(f"{title} 관련 후속 확인")),
            memo_lines=set(),
        )
        if fallback and fallback not in action_lines:
            action_lines.append(fallback)
        else:
            # Same fallback already collected (e.g. a single item with no watch
            # lines) — no further progress is possible; do not spin forever.
            break
    return action_lines[:3]


def _memo_summary_line(items: Sequence[Mapping[str, Any]], theme: str) -> str:
    """Evening-memo opener anchored to TODAY's industries — never a fixed
    'HBM·파운드리·국내 AI 투자' recitation that ignores what actually ran."""
    industries: List[str] = []
    for item in items:
        cat = _korea_item_industry_label(item)
        if cat and cat not in industries:
            industries.append(cat)
    industry_phrase = _join_korea_industry_phrase(industries[:3], sep="·") or "국내 테크"
    return f"오늘은 {industry_phrase} 관련 소식의 확인된 내용과 후속 일정을 살펴봤습니다."


def build_korea_evening_memo(
    top5_items: Sequence[Mapping[str, Any]],
    *,
    closing_message: str = "",
) -> Dict[str, Any]:
    items = [i for i in top5_items if isinstance(i, dict)][:5]
    theme = _theme_phrase(items)
    action_lines = _collect_memo_action_lines(items)
    memo: Dict[str, Any] = {
        "summary": _memo_summary_line(items, theme),
        "action_intro": "내일은 세 가지만 확인하시면 됩니다.",
        "action_lines": action_lines,
        "caution": "확정되지 않은 수치와 일정은 아직 조심해서 보겠습니다.",
        "warm_lines": list(KOREA_WARM_FAREWELL_LINES),
    }

    closing = remove_truncated_headline_fragments(_text(closing_message))
    if any(label in closing for label in FORBIDDEN_KOREA_VISIBLE_LABELS):
        return memo
    return memo


def memo_plain_text(memo: Mapping[str, Any]) -> str:
    lines = [
        _text(memo.get("summary")),
        _text(memo.get("action_intro")),
        *[
            f"{idx + 1}. {line}"
            for idx, line in enumerate(memo.get("action_lines") or [])
            if _text(line)
        ],
        _text(memo.get("caution")),
        *[_text(line) for line in memo.get("warm_lines") or [] if _text(line)],
    ]
    return "\n".join(line for line in lines if line)


def count_korea_memo_action_lines(text: str) -> int:
    blob = _text(text)
    numbered = len(re.findall(r"^\s*\d+\.\s+", blob, flags=re.MULTILINE))
    bullets = len(re.findall(r"^\s*•\s+", blob, flags=re.MULTILINE))
    explicit = len(
        re.findall(
            r"(?:확인|점검|추적|검토|후속|일정|공급|투자|협력|우선순위)",
            blob,
        )
    )
    return max(numbered, bullets, explicit // 2)


def extract_korea_memo_action_lines_from_html(html: str) -> List[str]:
    section = _text(html)
    if not section:
        return []
    action_block = re.search(
        r'<ol[^>]*class="evening-memo-actions"[^>]*>(.*?)</ol>',
        section,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not action_block:
        return []
    return [
        remove_truncated_headline_fragments(re.sub(r"<[^>]+>", "", match).strip())
        for match in re.findall(r"<li>(.*?)</li>", action_block.group(1), flags=re.DOTALL | re.IGNORECASE)
        if re.sub(r"<[^>]+>", "", match).strip()
    ]


def count_korea_memo_action_lines_in_closing(html: str, *, plain_fallback: str = "") -> int:
    html_lines = extract_korea_memo_action_lines_from_html(html)
    if html_lines:
        return len(html_lines)
    return count_korea_memo_action_lines(plain_fallback)


def korea_evening_memo_too_thin(memo: Any) -> bool:
    if isinstance(memo, dict):
        return len([line for line in memo.get("action_lines") or [] if _text(line)]) < 2
    blob = _text(memo)
    if not blob:
        return True
    if _THIN_CLOSING_ONLY_RE.match(blob):
        return True
    if "오늘도 수고하셨습니다" in blob and count_korea_memo_action_lines(blob) < 2:
        return True
    return count_korea_memo_action_lines(blob) < 2


def korea_warm_farewell_missing(text: str) -> bool:
    blob = _text(text)
    return not all(line in blob for line in KOREA_WARM_FAREWELL_LINES)


def _visible_closing_line_length(fragment: str) -> int:
    import html as html_module

    plain = html_module.unescape(re.sub(r"<[^>]+>", " ", _text(fragment)))
    return len(re.sub(r"\s+", " ", plain).strip())


def korea_closing_paragraph_too_long(text: str) -> bool:
    """True when any visible closing <p> or <li> exceeds the paragraph threshold."""
    for pattern in (r"<p[^>]*>(.*?)</p>", r"<li[^>]*>(.*?)</li>"):
        for match in re.finditer(pattern, text, flags=re.DOTALL | re.IGNORECASE):
            if _visible_closing_line_length(match.group(1)) > KOREA_CLOSING_PARAGRAPH_MAX_CHARS:
                return True
    return False


def korea_memo_action_line_too_long(lines: Sequence[str]) -> bool:
    for line in lines:
        plain = _text(line)
        if plain and len(plain) > KOREA_MEMO_ACTION_MAX_CHARS:
            return True
    return False


def korea_deep_block_too_long(sections: Sequence[Mapping[str, str]]) -> bool:
    for section in sections:
        body = _text(section.get("body"))
        if not body:
            continue
        for block in body.split("\n"):
            block = block.lstrip("• ").strip()
            if block and len(block) > KOREA_DEEP_MAX_PARAGRAPH_CHARS:
                return True
    return False


def korea_closing_structure_incomplete(memo: Mapping[str, Any]) -> bool:
    if not _text(memo.get("summary")):
        return True
    if len([line for line in memo.get("action_lines") or [] if _text(line)]) < 2:
        return True
    if not _text(memo.get("caution")):
        return True
    warm = [line for line in memo.get("warm_lines") or [] if _text(line)]
    return len(warm) < 1


def max_paragraph_length(text: str) -> int:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", _text(text)) if b.strip()]
    if not blocks:
        blocks = [_text(text)]
    return max((len(b) for b in blocks), default=0)


def korea_deep_dive_wall_text(sections: Sequence[Mapping[str, str]]) -> bool:
    return korea_deep_block_too_long(sections)


def korea_deep_dive_missing_blocks(sections: Sequence[Mapping[str, str]]) -> bool:
    visible = {str(s.get("label") or "").strip() for s in sections if _text(s.get("body"))}
    return not all(label in visible for label in KOREA_DEEP_DIVE_REQUIRED_LABELS)


def korea_deep_dive_uses_forbidden_labels(sections: Sequence[Mapping[str, str]]) -> bool:
    labels = {str(s.get("label") or "").strip() for s in sections}
    return any(label in labels for label in KOREA_DEEP_DIVE_FORBIDDEN_LABELS)


def korea_closing_internal_label_leak(text: str) -> bool:
    blob = _text(text)
    return any(label in blob for label in FORBIDDEN_KOREA_VISIBLE_LABELS)


def korea_section_label_not_user_facing(text: str) -> bool:
    blob = _text(text)
    if not blob:
        return False
    forbidden = (
        "warm ending",
        "evening close",
        "domestic evening close",
    )
    return any(token in blob for token in forbidden) or korea_closing_internal_label_leak(blob)


def korea_closing_repeats_title_only(text: str) -> bool:
    blob = _text(text).replace(KOREA_EVENING_MEMO_HEADING, "").strip()
    if not blob:
        return True
    if _THIN_CLOSING_ONLY_RE.match(blob):
        return True
    return (
        blob.count("\n") < 1
        and count_korea_memo_action_lines(blob) < 2
        and "오늘도 수고하셨습니다" in blob
    )
