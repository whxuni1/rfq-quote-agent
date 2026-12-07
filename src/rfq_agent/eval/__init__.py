"""Offline evaluation of QuoteDraft JSON. No model client and no network."""

from rfq_agent.eval.score import score_quote

__all__ = ["score_quote"]
