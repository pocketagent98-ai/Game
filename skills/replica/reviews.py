"""Replica Entrepreneur Review & Play Store Metadata Analyzer (`skills/replica/reviews.py`).

Gathers real, verifiable Google Play Store app metadata and user reviews
(zero fabricated quotes) using `google-play-scraper`, clusters pain points and praise
into `feedback.md`, and generates concrete product upgrades in `fixes.md`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.replica.reviews")


def fetch_play_store_app_details(package_id: str, lang: str = "en", country: str = "us") -> dict[str, Any]:
    """Fetch real Google Play Store listing metadata via google-play-scraper (ZERO fallback)."""
    from google_play_scraper import app as gp_app  # type: ignore[import-not-found]

    raw = gp_app(package_id, lang=lang, country=country)
    if not isinstance(raw, dict) or not raw.get("title"):
        raise RuntimeError(f"[ReplicaReviews] Empty Play Store app metadata for '{package_id}'")

    return {
        "package_id": str(raw.get("appId") or package_id),
        "title": str(raw.get("title") or ""),
        "developer": str(raw.get("developer") or ""),
        "genre": str(raw.get("genre") or ""),
        "genre_id": str(raw.get("genreId") or ""),
        "score": round(float(raw.get("score") or 0.0), 2),
        "ratings_count": int(raw.get("ratings") or 0),
        "reviews_count": int(raw.get("reviews") or 0),
        "installs": str(raw.get("installs") or ""),
        "min_installs": int(raw.get("minInstalls") or 0),
        "free": bool(raw.get("free", True)),
        "price": float(raw.get("price") or 0.0),
        "offers_iap": bool(raw.get("offersIAP", False)),
        "in_app_product_price": str(raw.get("inAppProductPrice") or ""),
        "contains_ads": bool(raw.get("containsAds", False)),
        "version": str(raw.get("version") or ""),
        "content_rating": str(raw.get("contentRating") or ""),
        "histogram": raw.get("histogram") or [],
        "summary": str(raw.get("summary") or "")[:300],
        "description_excerpt": str(raw.get("description") or "")[:1500],
    }


def fetch_play_store_reviews(
    package_id: str,
    count: int = 60,
    *,
    strict: bool = True,
) -> list[dict[str, Any]]:
    """Fetch real positive (5-star) and negative (1-star) Google Play Store user reviews."""
    try:
        from google_play_scraper import Sort, reviews  # type: ignore[import-not-found]

        half = max(10, count // 2)
        positive, _ = reviews(
            package_id,
            lang="en",
            country="us",
            sort=Sort.MOST_RELEVANT,
            count=half,
            filter_score_with=5,
        )
        negative, _ = reviews(
            package_id,
            lang="en",
            country="us",
            sort=Sort.MOST_RELEVANT,
            count=half,
            filter_score_with=1,
        )
        combined: list[dict[str, Any]] = []
        for item in list(positive or []) + list(negative or []):
            content = str(item.get("content", "")).strip()
            if content:
                at_val = item.get("at")
                combined.append(
                    {
                        "score": int(item.get("score", 0)),
                        "thumbs_up": int(item.get("thumbsUpCount", 0)),
                        "version": str(item.get("reviewCreatedVersion") or ""),
                        "at": at_val.isoformat() if hasattr(at_val, "isoformat") else str(at_val or ""),
                        "text": content[:400],
                    }
                )
        if not combined and strict:
            raise RuntimeError(f"[ReplicaReviews STRICT FAIL] 0 real Play Store reviews returned for '{package_id}'")
        logger.info("[ReplicaReviews] Fetched %d real Play Store reviews for %s.", len(combined), package_id)
        return combined
    except Exception as exc:
        if strict:
            raise RuntimeError(f"[ReplicaReviews STRICT FAIL] Could not fetch real reviews for '{package_id}': {exc}") from exc
        logger.warning("[ReplicaReviews] google-play-scraper unavailable or blocked (%s).", exc)
        return []


def _call_router_text(router: Any, prompt: str) -> str:
    """Support both StudioRouterV6 (`generate_decision`) and legacy router (`generate_text`)."""
    if hasattr(router, "generate_decision"):
        text, _ = router.generate_decision(prompt, max_tokens=2048, expect_json=False)
        return str(text)
    if hasattr(router, "generate_text"):
        text, _ = router.generate_text(pool_name="auto_researcher", prompt=prompt, temperature=0.25)
        return str(text)
    raise RuntimeError("Unsupported router object passed to synthesize_feedback_and_fixes")


def synthesize_feedback_and_fixes(
    router: Any,
    package_id: str,
    out_dir: str | Path = "replica",
    *,
    strict: bool = True,
) -> dict[str, Any]:
    """Fetch real reviews + app metadata, synthesize feedback.md & fixes.md, return full data."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    app_details = fetch_play_store_app_details(package_id)
    real_reviews = fetch_play_store_reviews(package_id, count=60, strict=strict)

    sample_block = "\n".join(
        f"- [{r['score']}/5 | {r['thumbs_up']} likes] {r['text']}" for r in real_reviews[:45]
    )
    prompt = (
        "You are a Mobile Game Product Strategist.\n"
        "Analyze ONLY the real user reviews below (DO NOT invent or fabricate any quotes).\n"
        "Do NOT include any trademarked competitor game titles, publisher names, or package IDs in your output.\n"
        "Output Markdown with 3 sections:\n"
        "1. ## What Players Love\n"
        "2. ## What Players Hate\n"
        "3. ## What Is Missing\n\n"
        f"Real Reviews:\n{sample_block}"
    )
    feedback_md = _call_router_text(router, prompt)
    feedback_path = out / "feedback.md"
    feedback_path.write_text(feedback_md, encoding="utf-8")

    fixes_prompt = (
        "Based on this player feedback analysis, write `fixes.md` listing concrete engineering "
        "upgrades for our 100% original Godot 4.8 3D arcade car racing game.\n"
        "Every item MUST be tagged `original: no` and include: Problem Solved, Concrete Godot 4.8 Implementation, "
        "and Play Store Fairness Impact (e.g., ZERO forced mid-race pop-up ads, responsive one-finger steering, "
        "smooth 60 FPS mobile lock, fair coin-earnable garage progression).\n"
        "STRICT RULE: Output ZERO competitor names, publisher names, or package IDs.\n\n"
        f"Feedback:\n{feedback_md[:6000]}"
    )
    fixes_md = _call_router_text(router, fixes_prompt)
    fixes_path = out / "fixes.md"
    fixes_path.write_text(fixes_md, encoding="utf-8")

    return {
        "app_details": app_details,
        "reviews": real_reviews,
        "reviews_count": len(real_reviews),
        "positive_reviews_count": sum(1 for r in real_reviews if r["score"] >= 4),
        "negative_reviews_count": sum(1 for r in real_reviews if r["score"] <= 2),
        "feedback": feedback_path,
        "fixes": fixes_path,
        "feedback_excerpt": feedback_md[:1200],
        "fixes_excerpt": fixes_md[:1200],
    }
