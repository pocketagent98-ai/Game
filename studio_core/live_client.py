"""Hybrid Async Live API Client (WebSocket) with 55K TPM Throttle & REST Fallback.

Strictly scoped to:
1. Step-by-step UI/UX Screen-Flow observation (1 screenshot per screen transition).
2. Unlimited-RPD deep-reasoning fallback (`gemini-3.8-live-extended-thinking`)
   when 20-RPD Hydrogen/Flash daily quotas are exhausted.

Automatically falls back to REST `gemini-3.5-flash-lite` / `gemini-3.1-flash-lite`
if any WebSocket session errors or times out.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any

from google.genai import types

if TYPE_CHECKING:
    from studio_core.router import ModelRouter

logger = logging.getLogger("studio.live")


class LiveAPIClient:
    """Async WebSocket Live observer with strict 55K TPM sliding-window throttle."""

    SAFE_TPM_LIMIT = 55000

    def __init__(self, router: ModelRouter, timeout_seconds: float = 45.0) -> None:
        self.router = router
        self.timeout_seconds = timeout_seconds
        self._tpm_window: deque[tuple[float, int]] = deque()

    async def _throttle_tpm(self, est_tokens: int) -> None:
        for _ in range(8):
            now = time.monotonic()
            while self._tpm_window and (now - self._tpm_window[0][0]) >= 60.0:
                self._tpm_window.popleft()
            used = sum(tok for _, tok in self._tpm_window)
            if used + est_tokens <= self.SAFE_TPM_LIMIT or not self._tpm_window:
                self._tpm_window.append((now, est_tokens))
                return
            wait_s = max(1.0, min(60.5, 60.5 - (now - self._tpm_window[0][0])))
            logger.info("[LiveClient] 55K TPM guard sleeping %.1fs", wait_s)
            await asyncio.sleep(wait_s)

    async def _ws_single_turn(
        self,
        model_name: str,
        prompt: str,
        system_instruction: str = "",
        image_path: Path | None = None,
    ) -> str:
        if self.router.client is None:
            raise RuntimeError("Gemini client unavailable.")
        self.router.assert_not_blocked(model_name)

        est = self.router.estimate_tokens(prompt, system_instruction, media_items=1 if image_path else 0)
        await self._throttle_tpm(est)

        config: dict[str, Any] = {"response_modalities": ["TEXT"]}
        if system_instruction:
            config["system_instruction"] = types.Content(
                parts=[types.Part.from_text(text=system_instruction)]
            )

        async def _run_session() -> str:
            chunks: list[str] = []
            async with self.router.client.aio.live.connect(model=model_name, config=config) as session:
                if image_path and image_path.is_file():
                    img_bytes = image_path.read_bytes()
                    await session.send(
                        input={"data": img_bytes, "mime_type": "image/png"},
                        end_of_turn=False,
                    )
                await session.send(input=prompt, end_of_turn=True)
                async for response in session.receive():
                    text = getattr(response, "text", None)
                    if text:
                        chunks.append(text)
                    server_content = getattr(response, "server_content", None)
                    if server_content and getattr(server_content, "turn_complete", False):
                        break
            return "".join(chunks).strip()

        return await asyncio.wait_for(_run_session(), timeout=self.timeout_seconds)

    async def observe_screen_flow(
        self,
        screen_paths: list[Path],
        rubric_prompt: str,
        model_name: str = "gemini-3.8-live",
    ) -> dict[str, Any]:
        notes: list[dict[str, str]] = []
        used_fallback = False

        for screen_path in screen_paths:
            prompt = (
                f"Screen Transition: {screen_path.name}\n"
                f"{rubric_prompt}\n"
                'Return concise JSON: {"screen": "...", "issues": [...], "score": 0-10}'
            )
            try:
                text = await self._ws_single_turn(
                    model_name=model_name,
                    prompt=prompt,
                    image_path=screen_path,
                )
                notes.append({"screen": screen_path.name, "model": model_name, "feedback": text})
            except Exception as exc:
                logger.warning(
                    "[LiveClient] Live WS failed on %s (%s); falling back to REST flash-lite.",
                    screen_path.name,
                    exc,
                )
                used_fallback = True
                part = types.Part.from_bytes(data=screen_path.read_bytes(), mime_type="image/png")
                text, rest_model = self.router.generate_text(
                    pool_name="video_qa_critic",
                    prompt=prompt,
                    media_parts=[part],
                    json_mode=True,
                )
                notes.append({"screen": screen_path.name, "model": rest_model, "feedback": text})

        return {"screen_observations": notes, "used_rest_fallback": used_fallback}

    async def generate_reasoning_text(
        self,
        prompt: str,
        system_instruction: str = "",
        model_name: str = "gemini-3.8-live-extended-thinking",
    ) -> str:
        try:
            return await self._ws_single_turn(
                model_name=model_name,
                prompt=prompt,
                system_instruction=system_instruction,
            )
        except Exception as exc:
            logger.warning("[LiveClient] Extended-thinking WS failed (%s); falling back to REST.", exc)
            text, _ = self.router.generate_text(
                pool_name="video_qa_critic",
                prompt=prompt,
                system_instruction=system_instruction,
            )
            return text
