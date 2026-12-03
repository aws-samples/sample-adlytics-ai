# SPDX-License-Identifier: MIT-0
"""`validate_saturation_policy()`: the spend-response policy through its strict typed loader.

The loader refuses an unknown or missing key and the typed policy every value rule
(`domain.saturation.policy`), so the loader is the whole check.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from adapters.outbound.saturation_policy import POLICY_PATH, PolicyError, load_policy
from domain.data_contracts.validation import Finding, Severity

if TYPE_CHECKING:  # pragma: no cover
    from pathlib import Path

CONTRACT_ID = "campaign-spend-response-policy"


def validate_saturation_policy(root: Path) -> tuple[Finding, ...]:
    """Every finding for the policy file; empty when it loads."""
    try:
        load_policy(root / POLICY_PATH)
    except (PolicyError, OSError) as error:
        return (Finding("saturation_policy_value", Severity.ERROR, CONTRACT_ID, str(error)),)
    return ()
