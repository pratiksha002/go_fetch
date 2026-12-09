"""Standalone matching engine. No FastAPI or database imports here."""
from .eligibility import evaluate_eligibility
from .ranking import rank_opportunities, score_opportunity
from .taxonomy import extract_skills, normalize_skill

__all__ = ["evaluate_eligibility", "rank_opportunities", "score_opportunity", "extract_skills", "normalize_skill"]
