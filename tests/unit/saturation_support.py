# SPDX-License-Identifier: MIT-0
"""Shared builders for the spend-response tests: the committed policy and synthetic weeks."""

from __future__ import annotations

import hashlib
import math
from datetime import date
from pathlib import Path

from adapters.outbound.saturation_policy import POLICY_PATH, load_policy
from domain.saturation.policy import SpendResponsePolicy
from domain.saturation.weekly import CampaignWeeklySeries, SpendResponseSpan

ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = ROOT / POLICY_PATH
SPAN = SpendResponseSpan(date(2025, 11, 3), date(2026, 11, 1))
"""52 complete ISO weeks, Monday to Sunday."""
STEPS = (0.6, 1.0, 1.5, 0.8)


def policy() -> SpendResponsePolicy:
    """Load the committed policy."""
    return load_policy(POLICY_FILE).policy


def _unit(seed: int, week: int, stream: str) -> float:
    """Return a fixed value in [-1, 1) per seed, week and stream: deterministic, not random."""
    digest = hashlib.sha256(f"{seed}|{week}|{stream}".encode()).digest()[:8]
    return int.from_bytes(digest, "big") / 2**63 - 1


def stepped_series(  # noqa: PLR0913 -- a test builder: each knob is one shape of history
    *,
    b: float = 0.6,
    campaign: str = "campaign:shaped",
    seed: int = 7,
    noise: float = 0.08,
    base: float = 1000.0,
    span: SpendResponseSpan = SPAN,
) -> CampaignWeeklySeries:
    """Weekly spend stepping 0.6/1.0/1.5/0.8 every 2 weeks; sales = 3 x spend^b x e^noise."""
    spend = tuple(
        round(base * STEPS[(week // 2) % len(STEPS)] * (1 + 0.02 * _unit(seed, week, "s")), 2)
        for week in range(span.weeks)
    )
    sales = tuple(
        round(3 * s**b * math.exp(noise * _unit(seed, week, "r")), 2)
        for week, s in enumerate(spend)
    )
    return CampaignWeeklySeries(campaign, "US", span, spend, sales, "USD")


def series_of(
    spend: tuple[float, ...], sales: tuple[float, ...], campaign: str = "campaign:x"
) -> CampaignWeeklySeries:
    """Return a series over SPAN with the spend and sales given."""
    return CampaignWeeklySeries(campaign, "US", SPAN, spend, sales, "USD")
