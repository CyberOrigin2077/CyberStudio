"""Practice backends: where a practice run actually happens, and what its numbers are evidence of."""

from typing import Dict, List, Optional, Tuple

from ..engine import PracticeReport


class BackendUnavailable(RuntimeError):
    """The backend cannot run here. The message says what is missing and what to do instead."""


class PracticeBackend:
    name = ""
    evidence = ""   # one of skillpack.EVIDENCE_LEVELS: what a number from this backend may be reported as
    summary = ""

    def available(self) -> Tuple[bool, str]:
        return True, ""

    def estimate(self, skill_id: str, rounds: int, trials_per_round: int) -> dict:
        raise NotImplementedError

    def run(self, skill_id: str, body_name: str, rounds: int, trials_per_round: int, budget_usd: float,
            human_demo_boost: float, seed: Optional[int]) -> PracticeReport:
        raise NotImplementedError

    def plan(self, skill_id: str) -> dict:
        """The exact steps this backend takes for a skill, for backends that do not run on this machine."""
        return {}

    def describe(self) -> dict:
        ok, reason = self.available()
        return {"name": self.name, "evidence": self.evidence, "summary": self.summary, "available": ok, "reason": reason}


_REGISTRY: Dict[str, PracticeBackend] = {}


def register(backend: PracticeBackend) -> PracticeBackend:
    _REGISTRY[backend.name] = backend
    return backend


def get_backend(name: Optional[str] = None) -> PracticeBackend:
    key = (name or "surrogate").strip().lower()
    if key not in _REGISTRY:
        raise ValueError(f"Unknown practice backend '{name}'. Available: {sorted(_REGISTRY)}")
    return _REGISTRY[key]


def list_backends() -> List[dict]:
    return [b.describe() for b in _REGISTRY.values()]
