"""Per-turn cost estimate and one structured log line per turn.

Prices come from env vars because they change and differ per model; without them the cost is
``None`` rather than a guess. The log line carries ids, counts and timings only: never the user's
text, the answer, tool arguments or keys.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

TRACE_LOGGER = logging.getLogger("airport_agent.trace")

PRICE_INPUT = "OPENAI_PRICE_INPUT_PER_MTOK"
PRICE_OUTPUT = "OPENAI_PRICE_OUTPUT_PER_MTOK"
PRICE_CACHED_INPUT = "OPENAI_PRICE_CACHED_INPUT_PER_MTOK"


class PricingError(ValueError):
    pass


@dataclass(frozen=True)
class Pricing:
    """USD per million tokens."""

    input_per_mtok: float
    output_per_mtok: float
    cached_input_per_mtok: float | None = None  # defaults to the input price

    def cost(self, input_tokens: int, cached_input_tokens: int, output_tokens: int) -> float:
        cached = min(cached_input_tokens, input_tokens)
        cached_price = (
            self.input_per_mtok
            if self.cached_input_per_mtok is None
            else self.cached_input_per_mtok
        )
        usd = (
            (input_tokens - cached) * self.input_per_mtok
            + cached * cached_price
            + output_tokens * self.output_per_mtok
        ) / 1_000_000
        return round(usd, 6)


def _price(env: Mapping[str, str], name: str) -> float | None:
    raw = env.get(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise PricingError(f"{name} must be a number") from None
    if value < 0:
        raise PricingError(f"{name} must not be negative")
    return value


def pricing_from_env(env: Mapping[str, str]) -> Pricing | None:
    """Pricing when both the input and output prices are set, else ``None``."""
    input_price, output_price = _price(env, PRICE_INPUT), _price(env, PRICE_OUTPUT)
    if input_price is None or output_price is None:
        return None
    return Pricing(input_price, output_price, _price(env, PRICE_CACHED_INPUT))


def log_turn(record: dict[str, Any]) -> None:
    """Emit one JSON line on the ``airport_agent.trace`` logger."""
    TRACE_LOGGER.info(json.dumps({"event": "agent_turn", **record}, separators=(",", ":")))
