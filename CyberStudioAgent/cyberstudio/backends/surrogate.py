"""Surrogate backend: the parametric practice model in engine.py. Runs anywhere, proves nothing about physics."""

from typing import Optional

from ..engine import PracticeReport, estimate_practice, run_cem_practice
from .base import PracticeBackend, register


class SurrogateBackend(PracticeBackend):
    name = "surrogate"
    evidence = "surrogate"
    summary = "Parametric practice model, standard library only. Shows the loop; its numbers are synthetic."

    def estimate(self, skill_id: str, rounds: int, trials_per_round: int) -> dict:
        return estimate_practice(skill_id, rounds, trials_per_round)

    def run(self, skill_id: str, body_name: str, rounds: int, trials_per_round: int, budget_usd: float,
            human_demo_boost: float, seed: Optional[int]) -> PracticeReport:
        report = run_cem_practice(skill_id=skill_id, body_name=body_name, rounds=rounds, trials_per_round=trials_per_round,
                                  budget_usd=budget_usd, human_demo_boost=human_demo_boost, seed=seed)
        report.backend, report.evidence = self.name, self.evidence
        return report


register(SurrogateBackend())
