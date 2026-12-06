"""Derived support history; no extra canonical RPs or payout changes."""
from collections import defaultdict
from fractions import Fraction

from .model import integer


def support_vector(protocol, profile_id, *, qualifying_burn=5, reputation_cap=5):
    integer(qualifying_burn, "qualifying support burn", 1)
    integer(reputation_cap, "reputation multiplier cap", 1)
    target = protocol._profile(protocol.state, profile_id, active=False)
    amounts = defaultdict(int)
    linear, capped, total = Fraction(), Fraction(), 0
    for event in protocol.state.events:
        if event["kind"] != "support" or event["target"] != profile_id:
            continue
        burn = event["burn"]
        multiplier = Fraction(event["sender_rp_before"], protocol.parameters.min_did_rp)
        amounts[event["sender"]] += burn
        total += burn
        linear += burn*multiplier
        capped += burn*min(multiplier, reputation_cap)
    hhi = sum((Fraction(b,total)**2 for b in amounts.values()),Fraction()) if total else None
    return {"profile_id":profile_id, "current_rp":protocol.effective_rp(profile_id),
        "support_burn":total, "unique_supporter_dids":len(amounts),
        "qualifying_unique_dids":sum(b >= qualifying_burn for b in amounts.values()),
        "weighted_support":str(linear), "capped_weighted_support":str(capped),
        "did_hhi":str(hhi) if hhi is not None else None,
        "effective_supporter_dids":str(1/hhi) if hhi else None,
        "creation_slots":getattr(target,"creation_slots",1),
        "burn_by_supporter":dict(sorted(amounts.items())), "qualifying_burn":qualifying_burn,
        "reputation_cap":reputation_cap,
        "interpretation":"DID breadth and funded standing, not independent people or verified quality"}
