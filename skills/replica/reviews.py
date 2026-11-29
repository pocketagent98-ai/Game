"""Replica Entrepreneur Review Analyzer (`skills/replica/reviews.py`).

Gathers real, verifiable Google Play Store user reviews (zero fabricated quotes)
using `google-play-scraper` when available, clusters pain points and praise into
`replica/feedback.md`, and generates concrete product upgrades in `replica/fixes.md`
tagged `original: no`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from studio_core.router import ModelRouter

logger = logging.getLogger("studio.replica.reviews")


def fetch_play_store_reviews(package_id: str, count: int = 60) -> list[dict[str, Any]]:
    try:
        from google_play_scraper import Sort, reviews  # type: ignore[import-not-found]

        positive, _ = reviews(
            package_id,
            lang="en",
            country="us",
            sort=Sort.MOST_RELEVANT,
            count=count // 2,
            filter_score_with=5,
        )
        negative, _ = reviews(
            package_id,
            lang="en",
            country="us",
            sort=Sort.MOST_RELEVANT,
            count=count // 2,
            filter_score_with=1,
        )
        combined = []
        for item in positive + negative:
            content = str(item.get("content", "")).strip()
            if content:
                combined.append(
                    {
                        "score": int(item.get("score", 0)),
                        "thumbs_up": int(item.get("thumbsUpCount", 0)),
                        "text": content[:400],
                    }
                )
        logger.info("[ReplicaReviews] Fetched %d real Play Store reviews.", len(combined))
        return combined
    except Exception as exc:
        logger.warning("[ReplicaReviews] google-play-scraper unavailable or blocked (%s).", exc)
        return []


def synthesize_feedback_and_fixes(
    router: ModelRouter,
    package_id: str,
    out_dir: str | Path = "replica",
) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    real_reviews = fetch_play_store_reviews(package_id, count=60)

    if real_reviews:
        sample_block = "\n".join(
            f"- [{r['score']}/5 | {r['thumbs_up']} likes] {r['text']}" for r in real_reviews[:45]
        )
        prompt = (
            "You are a Mobile Game Product Strategist.\n"
            "Analyze ONLY the real user reviews below (DO NOT invent or fabricate any quotes).\n"
            "Do NOT include any trademarked competitor game titles or package IDs in your output.\n"
            "Output Markdown with 3 sections:\n"
            "1. ## What Players Love\n"
            "2. ## What Players Hate\n"
            "3. ## What Is Missing\n\n"
            f"Real Reviews:\n{sample_block}"
        )
        feedback_md, _ = router.generate_text(
            pool_name="auto_researcher",
            prompt=prompt,
            temperature=0.25,
        )
    else:
        prompt = (
            "Using Google Search Grounding, research verified public player sentiment for top "
            "offline 3D highway traffic arcade racing games on Google Play.\n"
            "Do NOT fabricate quotes and do NOT mention competitor trademarks or package IDs.\n"
            "Write Markdown with 3 sections: ## What Players Love, ## What Players Hate, ## What Is Missing."
        )
        feedback_md, _ = router.generate_text(
            pool_name="auto_researcher",
            prompt=prompt,
            use_search=True,
            temperature=0.25,
        )

    feedback_path = out / "feedback.md"
    feedback_path.write_text(feedback_md, encoding="utf-8")

    fixes_prompt = (
        "Based on this player feedback analysis, write `fixes.md` listing concrete engineering "
        "upgrades for our original Godot 4.8 3D highway racing game.\n"
        "Every item MUST be tagged `original: no` and include: Problem Solved, Concrete Godot 4.8 Implementation, "
        "and Play Store Fairness Impact (e.g., ZERO mid-race pop-up ads, 4-wheel shocker/suspension animation, "
        "45 balanced cars with 38 coin-earnable + 7 exclusive collector hypercars + 1-race free Test Drive).\n\n"
        f"Feedback:\n{feedback_md[:6000]}"
    )
    fixes_md, _ = router.generate_text(
        pool_name="auto_researcher",
        prompt=fixes_prompt,
        temperature=0.25,
    )
    fixes_path = out / "fixes.md"
    fixes_path.write_text(fixes_md, encoding="utf-8")
    return {"feedback": feedback_path, "fixes": fixes_path}
