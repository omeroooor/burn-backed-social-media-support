"""Permanent creation slots and revocable hosting for the reported experiments.

Extends the shared accounting and state-transition core in social_protocol/model.py.
"""
from collections import Counter
from dataclasses import asdict, dataclass, field, fields
from fractions import Fraction
from typing import Any, Callable

from . import model as legacy

ProtocolError = legacy.ProtocolError
integer, floor_product = legacy.integer, legacy.floor_product
AdmissionAblation = legacy.AdmissionAblation
LocalMessenger, MessagePolicy = legacy.LocalMessenger, legacy.MessagePolicy


@dataclass(frozen=True)
class Parameters(legacy.Parameters):
    protocol_version: str = "0.4"
    allow_platform_locks: bool = False

    def __post_init__(self):
        if self.protocol_version != "0.4" or type(self.allow_platform_locks) is not bool:
            raise ProtocolError("invalid v0.4 version/optional lock setting")
        values = {f.name: getattr(self, f.name) for f in fields(legacy.Parameters)}
        values["protocol_version"] = "0.3"
        validated = legacy.Parameters(**values)
        for f in fields(legacy.Parameters):
            if f.name != "protocol_version":
                object.__setattr__(self, f.name, getattr(validated, f.name))


@dataclass
class Profile(legacy.Profile):
    creation_slots: int = 0
    consumed_slots: int = 0


@dataclass(frozen=True)
class CreationCommitment:
    profile_id: str
    creator_id: str
    creation_slots: int
    height: int
    content_hash: str


@dataclass
class State(legacy.State):
    commitments: dict[str, CreationCommitment] = field(default_factory=dict)


class Protocol(legacy.Protocol):
    def __init__(self, parameters, balances, *, admission_ablation=None):
        if not isinstance(parameters, Parameters):
            raise ProtocolError("v0.4 Parameters required")
        super().__init__(parameters, balances, admission_ablation=admission_ablation)
        self.state = State(dict(balances))

    def _apply(self, height: int, kind: str, operation: Callable):
        def versioned_operation(state):
            result = operation(state)
            # Generic inherited DID/lifecycle operations use the v0.4 state schema.
            for key, profile in list(state.profiles.items()):
                if not isinstance(profile, Profile):
                    state.profiles[key] = Profile(**asdict(profile))
            return result
        return super()._apply(height, kind, versioned_operation)

    def _settings(self, state, platform_id, share, lock_until):
        result = super()._settings(state, platform_id, share, lock_until)
        if not self.parameters.allow_platform_locks and lock_until != state.height:
            raise ProtocolError("future platform locks are disabled in the v0.4 core")
        return result

    def create_post(self, *, height: int, signer: str, creator_id: str, profile_id: str,
                    content_hash: str, burn: int, platform_id: str, platform_share: Any,
                    creation_slots: int = 1, lock_until: int | None = None):
        integer(creation_slots, "creation slots", 1)
        integer(burn, "burn", 1 if self.admission_ablation.post_burn else 0)
        if not self.admission_ablation.post_burn and burn != 0:
            raise ProtocolError("post burn must be zero in this ablation")
        if not isinstance(content_hash, str) or len(content_hash) != 64 or any(c not in "0123456789abcdef" for c in content_hash):
            raise ProtocolError("content_hash must be lowercase SHA-256 hex")
        deadline = height if lock_until is None else lock_until
        def operation(state):
            self._new_id(state, profile_id)
            creator = self._profile(state, creator_id, did=True)
            self._owned(state, signer, creator)
            self._materialize(creator, height)
            capacity = floor_product(self.parameters.post_capacity_per_rp, creator.rp)
            if creator.rp < self.parameters.min_did_rp or (self.admission_ablation.capacity and creator.consumed_slots+creation_slots > capacity):
                raise ProtocolError("insufficient current standing or creation slots")
            rp = burn*self.parameters.rp_per_coin
            if self.admission_ablation.post_burn and rp < self.parameters.min_post_rp:
                raise ProtocolError("post RP threshold not met")
            share = self._settings(state, platform_id, platform_share, deadline)
            fee = self.parameters.transaction_fee
            self._settle(state, signer, burn+fee, burn, [(self.parameters.fee_account, fee)])
            creator.created_posts += 1
            creator.consumed_slots += creation_slots
            state.profiles[profile_id] = Profile(profile_id, "post", signer, creator_id, rp, rp, 0,
                height, height, platform_id, share, deadline, content_hash=content_hash, creation_slots=creation_slots)
            state.commitments[profile_id] = CreationCommitment(profile_id, creator_id, creation_slots, height, content_hash)
            return {"profile":profile_id, "creator":creator_id, "signer":signer, "content_hash":content_hash,
                    "creation_slots":creation_slots, "burn":burn, "fee":fee}
        return self._apply(height, "create_post", operation)

    def configure_platform(self, *, height, signer, profile_id, platform_id, platform_share, lock_until=None):
        return super().configure_platform(height=height, signer=signer, profile_id=profile_id,
            platform_id=platform_id, platform_share=platform_share,
            lock_until=height if lock_until is None else lock_until)

    def assert_invariants(self, state=None):
        state = self.state if state is None else state
        super().assert_invariants(state)
        slots, counts = Counter(), Counter()
        posts = {key for key,p in state.profiles.items() if p.kind == "post"}
        if posts != set(state.commitments):
            raise AssertionError("post/creation commitment inventory differs")
        for key, commitment in state.commitments.items():
            p = state.profiles[key]
            if (p.id, p.creator, p.creation_slots, p.content_hash) != (commitment.profile_id, commitment.creator_id, commitment.creation_slots, commitment.content_hash):
                raise AssertionError("immutable creation commitment changed")
            if type(commitment.creation_slots) is not int or commitment.creation_slots < 1:
                raise AssertionError("invalid slot commitment")
            if not 0 <= commitment.height <= state.height:
                raise AssertionError("invalid creation height")
            creator = state.profiles.get(commitment.creator_id)
            if creator is None or creator.kind != "did":
                raise AssertionError("invalid original creator")
            slots[commitment.creator_id] += commitment.creation_slots
            counts[commitment.creator_id] += 1
        for key,p in state.profiles.items():
            if not isinstance(p, Profile):
                raise AssertionError("incorrect profile schema")
            if type(p.consumed_slots) is not int or type(p.created_posts) is not int:
                raise AssertionError("noninteger slot/object counter")
            if p.kind == "did" and (p.creation_slots != 0 or p.consumed_slots != slots[key] or p.created_posts != counts[key]):
                raise AssertionError("DID slot/object accounting differs from commitments")
            if p.kind == "post" and (p.consumed_slots != 0 or p.created_posts != 0):
                raise AssertionError("post cannot own a DID creation counter")

    def snapshot(self):
        result = super().snapshot()
        result["creation_commitments"] = {k:asdict(v) for k,v in sorted(self.state.commitments.items())}
        return result


def purchase_profile(protocol, *, height, buyer, seller, profile_id, price):
    """Assumed sale adapter; preserves cumulative slot commitments and standing."""
    integer(price, "purchase price")
    def operation(state):
        target = protocol._profile(state, profile_id)
        protocol._owned(state, seller, target)
        protocol._account(state, buyer)
        inherited_rp = protocol._rp_at(target, height)
        fee = protocol.parameters.transaction_fee
        protocol._settle(state,buyer,price+fee,0,[(seller,price),(protocol.parameters.fee_account,fee)])
        target.owner = buyer
        return {"profile":profile_id,"signer":buyer,"buyer":buyer,"seller":seller,"price":price,"fee":fee,
            "inherited_effective_rp":inherited_rp,"inherited_created_posts":target.created_posts,
            "inherited_consumed_slots":target.consumed_slots}
    return protocol._apply(height,"experimental_profile_purchase",operation)
