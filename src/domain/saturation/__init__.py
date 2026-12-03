# SPDX-License-Identifier: MIT-0
"""Campaign spend response (ADR-164): a gated power curve per campaign over settled weeks.

Pure arithmetic: the span, the weekly sums, the fit and its gates, deterministic draws, the
stored records, the readout and the one-campaign simulation. No clock and no AWS.
"""
