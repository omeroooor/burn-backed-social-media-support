"""Shared accounting and atomic state transitions for the experimental protocol.

The experiment implementation in social_protocol/model_v0_4.py inherits this
accounting core and extends it with permanent creation slots and revocable hosting.

Accounts/signers are abstract identifiers, not verified cryptographic signatures.
Transactions copy the state before committing: suitable for correctness studies,
not for claims about production throughput. All economic arithmetic is exact.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from fractions import Fraction
import threading
from typing import Any, Callable


class ProtocolError(ValueError):
    """A rejected transition; committed state is unchanged."""


def integer(value: Any, name: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ProtocolError(f"{name} must be an integer >= {minimum}")
    return value


def identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError(f"{name} must be a nonempty string")
    return value


def ratio(value: Any, name: str, maximum: Fraction | None = None) -> Fraction:
    # Decimal JSON floats are rejected, so experiments cannot silently round money.
    if type(value) not in (str, int, Fraction):
        raise ProtocolError(f"{name} must be an exact integer or rational string")
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ProtocolError(f"invalid {name}") from exc
    if result < 0 or (maximum is not None and result > maximum):
        raise ProtocolError(f"{name} is outside its allowed range")
    return result


def floor_product(fraction: Fraction, value: int) -> int:
    return fraction.numerator * value // fraction.denominator


def ceil_product(fraction: Fraction, value: int) -> int:
    return -(-fraction.numerator * value // fraction.denominator)


@dataclass(frozen=True)
class Parameters:
    rp_per_coin: int
    burn_fraction: Fraction
    min_did_rp: int
    min_post_rp: int
    min_support: int
    transaction_fee: int
    fee_account: str
    post_capacity_per_rp: Fraction
    refresh_window: int
    refresh_policy: str
    refresh_min_rp: int
    refresh_fraction: Fraction
    third_party_refresh: bool
    decay_kind: str
    decay_per_block: int
    decay_fraction: Fraction
    max_lock_duration: int
    protocol_version: str = "0.3"

    def __post_init__(self) -> None:
        for name in ("rp_per_coin", "min_did_rp", "min_post_rp", "min_support",
                     "refresh_min_rp", "max_lock_duration"):
            integer(getattr(self, name), name, 1)
        for name in ("transaction_fee", "refresh_window", "decay_per_block"):
            integer(getattr(self, name), name)
        for name in ("burn_fraction", "refresh_fraction", "decay_fraction"):
            object.__setattr__(self, name, ratio(getattr(self, name), name, Fraction(1)))
        object.__setattr__(self, "post_capacity_per_rp",
                           ratio(self.post_capacity_per_rp, "post_capacity_per_rp"))
        if self.burn_fraction <= 0:
            raise ProtocolError("burn_fraction must be positive")
        if type(self.third_party_refresh) is not bool:
            raise ProtocolError("third_party_refresh must be boolean")
        if self.refresh_policy not in ("any_positive", "fixed", "proportional"):
            raise ProtocolError("unknown refresh policy")
        if self.decay_kind not in ("linear", "percentage", "none"):
            raise ProtocolError("unknown decay kind")
        if self.protocol_version != "0.3":
            raise ProtocolError("unsupported reference protocol version")
        identifier(self.fee_account, "fee account")

    def to_dict(self) -> dict[str, Any]:
        return {key: str(value) if isinstance(value, Fraction) else value
                for key, value in asdict(self).items()}


@dataclass
class Profile:
    id: str
    kind: str
    owner: str
    creator: str
    rp: int
    issued_rp: int
    decayed_rp: int
    last_refresh: int
    accounted_height: int
    platform_id: str
    platform_share: Fraction
    lock_until: int
    created_posts: int = 0
    content_hash: str | None = None
    tombstoned: bool = False


@dataclass
class State:
    balances: dict[str, int]
    height: int = 0
    burned: int = 0
    profiles: dict[str, Profile] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class AdmissionAblation:
    """Counterfactual post-admission rules used only for controlled comparisons."""

    capacity: bool = True
    post_burn: bool = True

    def __post_init__(self) -> None:
        if type(self.capacity) is not bool or type(self.post_burn) is not bool:
            raise ProtocolError("admission ablation flags must be boolean")


class Protocol:
    def __init__(self, parameters: Parameters, balances: dict[str, int], *,
                 admission_ablation: AdmissionAblation | None = None):
        self.parameters = parameters
        self.admission_ablation = admission_ablation or AdmissionAblation()
        for account, balance in balances.items():
            identifier(account, "account")
            integer(balance, "initial balance")
        if parameters.fee_account not in balances:
            raise ProtocolError("fee account must exist at initialization")
        self.state = State(dict(balances))
        self.initial_supply = sum(balances.values())

    def _account(self, state: State, account: str) -> str:
        if account not in state.balances:
            raise ProtocolError(f"unknown account: {account}")
        return account

    def _profile(self, state: State, profile_id: str, *, active: bool = True,
                 did: bool = False) -> Profile:
        if profile_id not in state.profiles:
            raise ProtocolError(f"unknown profile: {profile_id}")
        profile = state.profiles[profile_id]
        if active and profile.tombstoned:
            raise ProtocolError("profile is tombstoned")
        if did and profile.kind != "did":
            raise ProtocolError("operation requires a DID profile")
        return profile

    def _owned(self, state: State, signer: str, profile: Profile) -> None:
        self._account(state, signer)
        if profile.owner != signer:
            raise ProtocolError("current owner authorization required")

    def _rp_at(self, profile: Profile, height: int) -> int:
        if height < profile.accounted_height:
            raise ProtocolError("cannot query reputation backwards in time")
        params = self.parameters
        due = profile.last_refresh + params.refresh_window
        blocks = max(0, height - due) - max(0, profile.accounted_height - due)
        if params.decay_kind == "none":
            return profile.rp
        if params.decay_kind == "linear":
            return max(0, profile.rp - blocks * params.decay_per_block)
        current = profile.rp
        for _ in range(blocks):
            updated = floor_product(1 - params.decay_fraction, current)
            if updated == current:
                break
            current = updated
        return current

    def effective_rp(self, profile_id: str) -> int:
        return self._rp_at(self._profile(self.state, profile_id, active=False),
                           self.state.height)

    def _materialize(self, profile: Profile, height: int) -> None:
        current = self._rp_at(profile, height)
        profile.decayed_rp += profile.rp - current
        profile.rp = current
        profile.accounted_height = height

    def _issue(self, profile: Profile, burn: int, signer: str, height: int) -> bool:
        self._materialize(profile, height)
        params = self.parameters
        addition = params.rp_per_coin * burn
        threshold = 1
        if params.refresh_policy == "fixed":
            threshold = params.refresh_min_rp
        elif params.refresh_policy == "proportional":
            threshold = max(1, ceil_product(params.refresh_fraction, profile.rp))
        qualifies = (addition >= threshold and
                     (params.third_party_refresh or signer == profile.owner))
        profile.rp += addition
        profile.issued_rp += addition
        if qualifies:
            profile.last_refresh = height
        return qualifies

    def _settle(self, state: State, signer: str, debit: int, burn: int,
                credits: list[tuple[str, int]]) -> None:
        self._account(state, signer)
        if state.balances[signer] < debit:
            raise ProtocolError("insufficient pre-transaction balance")
        if debit != burn + sum(amount for _, amount in credits):
            raise AssertionError("settlement does not conserve coins")
        state.balances[signer] -= debit
        for account, amount in credits:
            self._account(state, account)
            state.balances[account] += amount
        state.burned += burn

    def _fee(self, state: State, signer: str) -> None:
        fee = self.parameters.transaction_fee
        self._settle(state, signer, fee, 0, [(self.parameters.fee_account, fee)])

    def _new_id(self, state: State, profile_id: str) -> None:
        identifier(profile_id, "profile id")
        if profile_id in state.profiles:
            raise ProtocolError("profile id already exists")

    def _settings(self, state: State, platform_id: str, share: Any,
                  lock_until: int) -> Fraction:
        self._profile(state, platform_id, did=True)
        integer(lock_until, "lock_until")
        if not state.height <= lock_until <= state.height + self.parameters.max_lock_duration:
            raise ProtocolError("lock deadline outside configured bounds")
        return ratio(share, "platform share", Fraction(1))

    def _apply(self, height: int, kind: str,
               operation: Callable[[State], dict[str, Any]]) -> dict[str, Any]:
        integer(height, "height")
        if height < self.state.height:
            raise ProtocolError("height cannot decrease")
        draft = deepcopy(self.state)
        draft.height = height
        details = operation(draft)
        event = {"sequence": len(draft.events), "height": height,
                 "kind": kind, **details}
        draft.events.append(event)
        self.assert_invariants(draft)
        self.state = draft
        return deepcopy(event)

    def advance(self, height: int) -> dict[str, Any]:
        """Advance finalized model time; not a paid on-chain transaction."""
        return self._apply(height, "advance", lambda state: {})

    def initialize_did(self, *, height: int, signer: str, profile_id: str,
                       burn: int) -> dict[str, Any]:
        integer(burn, "burn", 1)
        def operation(state: State) -> dict[str, Any]:
            self._new_id(state, profile_id)
            rp = burn * self.parameters.rp_per_coin
            if rp < self.parameters.min_did_rp:
                raise ProtocolError("DID admission RP threshold not met")
            fee = self.parameters.transaction_fee
            self._settle(state, signer, burn + fee, burn,
                         [(self.parameters.fee_account, fee)])
            state.profiles[profile_id] = Profile(
                profile_id, "did", signer, profile_id, rp, rp, 0,
                height, height, profile_id, Fraction(0), height)
            return {"profile": profile_id, "signer": signer, "burn": burn, "fee": fee}
        return self._apply(height, "initialize_did", operation)

    def create_post(self, *, height: int, signer: str, creator_id: str,
                    profile_id: str, content_hash: str, burn: int,
                    platform_id: str, platform_share: Any,
                    lock_until: int) -> dict[str, Any]:
        integer(burn, "burn", 1 if self.admission_ablation.post_burn else 0)
        if not self.admission_ablation.post_burn and burn != 0:
            raise ProtocolError("post burn must be zero in the no-post-burn ablation")
        if (not isinstance(content_hash, str) or len(content_hash) != 64 or
                any(character not in "0123456789abcdef" for character in content_hash)):
            raise ProtocolError("content_hash must be lowercase SHA-256 hex")
        def operation(state: State) -> dict[str, Any]:
            self._new_id(state, profile_id)
            creator = self._profile(state, creator_id, did=True)
            self._owned(state, signer, creator)
            self._materialize(creator, height)
            capacity = floor_product(self.parameters.post_capacity_per_rp, creator.rp)
            if (creator.rp < self.parameters.min_did_rp or
                    (self.admission_ablation.capacity and creator.created_posts >= capacity)):
                raise ProtocolError("insufficient current DID standing or creation capacity")
            rp = burn * self.parameters.rp_per_coin
            if self.admission_ablation.post_burn and rp < self.parameters.min_post_rp:
                raise ProtocolError("post RP threshold not met")
            share = self._settings(state, platform_id, platform_share, lock_until)
            fee = self.parameters.transaction_fee
            self._settle(state, signer, burn + fee, burn,
                         [(self.parameters.fee_account, fee)])
            creator.created_posts += 1
            state.profiles[profile_id] = Profile(
                profile_id, "post", signer, creator_id, rp, rp, 0,
                height, height, platform_id, share, lock_until,
                content_hash=content_hash)
            return {"profile": profile_id, "creator": creator_id, "signer": signer,
                    "content_hash": content_hash, "burn": burn, "fee": fee}
        return self._apply(height, "create_post", operation)

    def support(self, *, height: int, signer: str, sender_id: str,
                target_id: str, amount: int) -> dict[str, Any]:
        integer(amount, "support amount", self.parameters.min_support)
        def operation(state: State) -> dict[str, Any]:
            sender = self._profile(state, sender_id, did=True)
            self._owned(state, signer, sender)
            self._materialize(sender, height)
            snapshot = sender.rp
            if snapshot < self.parameters.min_did_rp:
                raise ProtocolError("supporter below account RP threshold")
            target = self._profile(state, target_id)
            platform = self._profile(state, target.platform_id, did=True)
            burn = floor_product(self.parameters.burn_fraction, amount)
            if burn < 1:
                raise ProtocolError("support must produce nonzero burn")
            reward = amount - burn
            owner_reward = floor_product(1 - target.platform_share, reward)
            platform_reward = reward - owner_reward
            fee = self.parameters.transaction_fee
            self._settle(state, signer, amount + fee, burn,
                         [(target.owner, owner_reward), (platform.owner, platform_reward),
                          (self.parameters.fee_account, fee)])
            refreshed = self._issue(target, burn, signer, height)
            return {"sender": sender_id, "signer": signer, "target": target_id,
                    "amount": amount, "burn": burn, "owner_account": target.owner,
                    "owner_reward": owner_reward, "platform_id": platform.id,
                    "platform_account": platform.owner, "platform_reward": platform_reward,
                    "platform_share": str(target.platform_share),
                    "fee_account": self.parameters.fee_account, "fee": fee,
                    "issued_rp": burn * self.parameters.rp_per_coin,
                    "sender_rp_before": snapshot, "target_refreshed": refreshed}
        return self._apply(height, "support", operation)

    def add_reputation(self, *, height: int, signer: str, target_id: str,
                       burn: int) -> dict[str, Any]:
        """Wallet-funded direct top-up: an explicit reference transition."""
        integer(burn, "burn", 1)
        def operation(state: State) -> dict[str, Any]:
            target = self._profile(state, target_id)
            fee = self.parameters.transaction_fee
            self._settle(state, signer, burn + fee, burn,
                         [(self.parameters.fee_account, fee)])
            refreshed = self._issue(target, burn, signer, height)
            return {"signer": signer, "target": target_id, "burn": burn, "fee": fee,
                    "issued_rp": burn * self.parameters.rp_per_coin,
                    "target_refreshed": refreshed}
        return self._apply(height, "add_reputation", operation)

    def configure_platform(self, *, height: int, signer: str, profile_id: str,
                           platform_id: str, platform_share: Any,
                           lock_until: int) -> dict[str, Any]:
        def operation(state: State) -> dict[str, Any]:
            target = self._profile(state, profile_id)
            self._owned(state, signer, target)
            share = self._settings(state, platform_id, platform_share, lock_until)
            if height < target.lock_until:
                if platform_id != target.platform_id or share != target.platform_share:
                    raise ProtocolError("platform destination/share are locked")
                if lock_until < target.lock_until:
                    raise ProtocolError("active lock cannot be shortened")
            self._fee(state, signer)
            target.platform_id = platform_id
            target.platform_share = share
            target.lock_until = lock_until
            return {"profile": profile_id, "signer": signer, "platform_id": platform_id,
                    "platform_share": str(share), "lock_until": lock_until,
                    "fee": self.parameters.transaction_fee}
        return self._apply(height, "configure_platform", operation)

    def transfer_profile(self, *, height: int, signer: str, profile_id: str,
                         new_owner: str) -> dict[str, Any]:
        def operation(state: State) -> dict[str, Any]:
            target = self._profile(state, profile_id, active=False)
            self._owned(state, signer, target)
            self._account(state, new_owner)
            self._fee(state, signer)
            old_owner = target.owner
            target.owner = new_owner
            return {"profile": profile_id, "old_owner": old_owner,
                    "new_owner": new_owner, "fee": self.parameters.transaction_fee}
        return self._apply(height, "transfer_profile", operation)

    def tombstone(self, *, height: int, signer: str,
                  profile_id: str) -> dict[str, Any]:
        def operation(state: State) -> dict[str, Any]:
            target = self._profile(state, profile_id)
            self._owned(state, signer, target)
            if target.kind != "post":
                raise ProtocolError("only posts may be tombstoned in the reference model")
            self._fee(state, signer)
            target.tombstoned = True
            return {"profile": profile_id, "signer": signer,
                    "fee": self.parameters.transaction_fee}
        return self._apply(height, "tombstone", operation)

    def assert_invariants(self, state: State | None = None) -> None:
        state = self.state if state is None else state
        if any(type(balance) is not int or balance < 0 for balance in state.balances.values()):
            raise AssertionError("negative/noninteger account balance")
        if sum(state.balances.values()) + state.burned != self.initial_supply:
            raise AssertionError("global coin conservation failed")
        if sum(profile.issued_rp for profile in state.profiles.values()) != (
                self.parameters.rp_per_coin * state.burned):
            raise AssertionError("burn/issuance accounting failed")
        for key, profile in state.profiles.items():
            if key != profile.id or profile.owner not in state.balances:
                raise AssertionError("invalid profile identity/owner")
            if profile.rp < 0 or profile.rp != profile.issued_rp - profile.decayed_rp:
                raise AssertionError("RP accounting failed")
            if not 0 <= profile.last_refresh <= profile.accounted_height <= state.height:
                raise AssertionError("RP timestamps inconsistent")
            if profile.created_posts < 0:
                raise AssertionError("negative creation counter")
            platform = state.profiles.get(profile.platform_id)
            if platform is None or platform.kind != "did" or platform.tombstoned:
                raise AssertionError("invalid platform reference")
            if not 0 <= profile.platform_share <= 1:
                raise AssertionError("invalid platform share")

    def snapshot(self) -> dict[str, Any]:
        profiles = {}
        for key, profile in sorted(self.state.profiles.items()):
            values = asdict(profile)
            values["platform_share"] = str(profile.platform_share)
            values["effective_rp"] = self.effective_rp(key)
            profiles[key] = values
        return {"protocol_version": self.parameters.protocol_version,
                "experimental_admission_ablation": asdict(self.admission_ablation),
                "parameters": self.parameters.to_dict(), "height": self.state.height,
                "initial_supply": self.initial_supply, "burned": self.state.burned,
                "balances": dict(sorted(self.state.balances.items())),
                "profiles": profiles, "events": deepcopy(self.state.events)}


@dataclass(frozen=True)
class MessagePolicy:
    window: int
    capacity_per_rp: Fraction
    receiver_threshold: int = 0

    def __post_init__(self) -> None:
        integer(self.window, "message window", 1)
        integer(self.receiver_threshold, "receiver threshold")
        object.__setattr__(self, "capacity_per_rp",
                           ratio(self.capacity_per_rp, "message capacity"))


class LocalMessenger:
    """Single-platform atomic quota enforcement on current finalized RP reads.

    Platform operations are off-chain and do not burn coins or charge chain fees.
    The chain is advanced sequentially by the orchestrator, not concurrently here.
    """

    def __init__(self, protocol: Protocol, platform_id: str, policy: MessagePolicy):
        protocol._profile(protocol.state, platform_id, did=True)
        self.protocol = protocol
        self.platform_id = platform_id
        self.policy = policy
        self.messages: list[dict[str, Any]] = []
        self._sent: dict[str, list[int]] = {}
        self._lock = threading.Lock()

    def send(self, *, signer: str, sender_id: str, receiver_id: str) -> dict[str, Any]:
        with self._lock:
            state = self.protocol.state
            sender = self.protocol._profile(state, sender_id, did=True)
            self.protocol._owned(state, signer, sender)
            self.protocol._profile(state, receiver_id, did=True)
            rp = self.protocol.effective_rp(sender_id)
            if rp < max(self.protocol.parameters.min_did_rp, self.policy.receiver_threshold):
                raise ProtocolError("sender below messaging threshold")
            recent = [height for height in self._sent.get(sender_id, [])
                      if height > state.height - self.policy.window]
            capacity = floor_product(self.policy.capacity_per_rp, rp)
            if len(recent) >= capacity:
                raise ProtocolError("platform message capacity exhausted")
            event = {"platform": self.platform_id, "height": state.height,
                     "sender": sender_id, "receiver": receiver_id}
            self._sent[sender_id] = recent + [state.height]
            self.messages.append(event)
            return dict(event)
