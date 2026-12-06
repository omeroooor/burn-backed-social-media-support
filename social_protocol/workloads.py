"""Mechanism-independent synthetic workloads for paired experimental comparisons."""

from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import json
import random

from .model import integer


@dataclass(frozen=True)
class Request:
    height: int
    actor: str
    sequence: int


@dataclass(frozen=True)
class Workload:
    seed: int
    wealth_family: str
    legitimate_balances: dict[str, int]
    requests: tuple[Request, ...]

    def to_dict(self) -> dict:
        return {"seed": self.seed, "wealth_family": self.wealth_family,
                "legitimate_balances": self.legitimate_balances,
                "requests": [request.__dict__ for request in self.requests]}

    @property
    def digest(self) -> str:
        return sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()


def generate_workload(*, seed: int, wealth_family: str, legitimate_users: int,
                      horizon: int, legitimate_request_probability: float,
                      attacker_attempts_per_block: int,
                      equal_balance: int, pareto_scale: int, pareto_shape: float,
                      max_balance: int, normalize_wealth_total: bool = False,
                      independent_order_rng: bool = False) -> Workload:
    integer(seed, "seed")
    integer(legitimate_users, "legitimate users", 1)
    integer(horizon, "horizon", 1)
    integer(attacker_attempts_per_block, "attacker attempts per block")
    for value, name in ((equal_balance, "equal balance"), (pareto_scale, "Pareto scale"),
                        (max_balance, "maximum balance")):
        integer(value, name, 1)
    if wealth_family not in ("equal", "heavy_tailed"):
        raise ValueError("unknown wealth family")
    if not 0 <= legitimate_request_probability <= 1 or pareto_shape <= 0:
        raise ValueError("invalid activity or Pareto parameter")
    if type(normalize_wealth_total) is not bool:
        raise ValueError("normalization flag must be boolean")
    if type(independent_order_rng) is not bool:
        raise ValueError("independent-order flag must be boolean")
    if normalize_wealth_total and equal_balance > max_balance:
        raise ValueError("matched total wealth exceeds the per-actor cap")
    # Separate RNG streams keep event order unchanged when only wealth varies.
    wealth_rng = random.Random(seed)
    activity_rng = random.Random(seed + 1000003)
    order_rng = random.Random(seed + 3000003) if independent_order_rng else activity_rng
    balances = {}
    for index in range(legitimate_users):
        balance = equal_balance if wealth_family == "equal" else min(
            max_balance, int(pareto_scale * wealth_rng.paretovariate(pareto_shape)))
        balances[f"user_{index}"] = balance
    if normalize_wealth_total:
        # Exact capped proportional allocation, with largest-remainder rounding.
        # No extra RNG consumption: activity remains paired across wealth settings.
        target = equal_balance * legitimate_users
        active = list(balances)
        weights = dict(balances)
        allocated = {}
        while active:
            weight_sum = sum(weights[actor] for actor in active)
            shares = {actor: Fraction(target * weights[actor], weight_sum) for actor in active}
            saturated = [actor for actor in active if shares[actor] >= max_balance]
            if saturated:
                for actor in saturated:
                    allocated[actor] = max_balance
                    target -= max_balance
                    active.remove(actor)
                continue
            for actor in active:
                allocated[actor] = shares[actor].numerator // shares[actor].denominator
            remainder = target - sum(allocated[actor] for actor in active)
            ranking = sorted(active, key=lambda actor: (-(shares[actor] - allocated[actor]), actor))
            for actor in ranking[:remainder]:
                allocated[actor] += 1
            break
        balances = {actor: allocated[actor] for actor in balances}
        assert sum(balances.values()) == equal_balance * legitimate_users
        assert all(0 <= value <= max_balance for value in balances.values())
    requests = []
    for height in range(1, horizon + 1):
        actors = [actor for actor in balances
                  if activity_rng.random() < legitimate_request_probability]
        actors.extend(["attacker"] * attacker_attempts_per_block)
        order_rng.shuffle(actors)
        for actor in actors:
            requests.append(Request(height, actor, len(requests)))
    return Workload(seed, wealth_family, balances, tuple(requests))
