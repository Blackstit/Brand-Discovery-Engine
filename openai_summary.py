"""
Итоговое саммари по списку BrandVerdict через OpenAI Chat Completions (REST, stdlib).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from main import BrandVerdict


def verdicts_to_table_prompt(verdicts: Sequence["BrandVerdict"]) -> str:
    lines = [
        "brand\tscore\ttier\tprimary_geo\tads_src\tfb_pages\tlinks_anchors\tlinks_donors\tdr_score\trisks",
    ]
    for v in verdicts:
        lines.append(
            "\t".join(
                [
                    v.brand,
                    str(v.score),
                    v.tier,
                    v.primary_geo,
                    v.ad_spy.data_source,
                    str(v.ad_spy.fb_pages_count),
                    str(v.links.total_anchors),
                    str(v.links.unique_donors),
                    str(v.links.dr_weighted_sum),
                    " | ".join(v.risk_flags) if v.risk_flags else "—",
                ]
            )
        )
    return "\n".join(lines)


def summarize_verdicts_local(verdicts: Sequence["BrandVerdict"]) -> str:
    """Fallback без API: краткая сводка по скору."""
    if not verdicts:
        return "Нет данных для саммари."
    top = verdicts[:5]
    parts = [
        f"Проанализировано брендов: {len(verdicts)}. Топ по скору:",
        "",
    ]
    for i, v in enumerate(top, 1):
        parts.append(
            f"{i}. {v.brand} — {v.score}/100, {v.tier}, GEO {v.primary_geo}. {v.recommendation}"
        )
    return "\n".join(parts)


def summarize_verdicts_openai(
    verdicts: Sequence["BrandVerdict"],
    *,
    api_key: str,
    model: str,
    base_url: str,
    system_prompt: str,
    timeout_sec: float = 120.0,
) -> str:
    if not api_key.strip():
        return summarize_verdicts_local(verdicts)
    table = verdicts_to_table_prompt(verdicts)
    user_msg = (
        "Ниже таблица результатов Brand Discovery (таб-разделитель). "
        "Сделай executive summary для команды: кого брать в монобренд в первую очередь, кого отложить, ключевые риски.\n\n"
        f"{table}"
    )
    url = f"{base_url.rstrip('/')}/chat/completions"
    body = {
        "model": model,
        "temperature": 0.35,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ],
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw)
        choices = payload.get("choices") or []
        if not choices:
            return summarize_verdicts_local(verdicts) + "\n\n(OpenAI: пустой choices.)"
        msg = (choices[0].get("message") or {}).get("content") or ""
        if not str(msg).strip():
            return summarize_verdicts_local(verdicts) + "\n\n(OpenAI: пустой ответ.)"
        return str(msg).strip()
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return (
            summarize_verdicts_local(verdicts)
            + f"\n\n(OpenAI HTTP {e.code}: {err_body[:500]})"
        )
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
        return summarize_verdicts_local(verdicts) + f"\n\n(OpenAI ошибка: {e})"


def maybe_openai_summary(
    verdicts: Sequence["BrandVerdict"],
    *,
    enabled: bool,
    api_key: str,
    model: str,
    base_url: str,
    system_prompt: str,
    timeout_sec: float,
) -> str:
    if enabled and api_key.strip():
        return summarize_verdicts_openai(
            verdicts,
            api_key=api_key,
            model=model,
            base_url=base_url,
            system_prompt=system_prompt,
            timeout_sec=timeout_sec,
        )
    return summarize_verdicts_local(verdicts)
