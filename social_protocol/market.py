"""Explicit experimental market/funding adapters; not deployed chain features."""

from .model import Protocol, State, integer


def purchase_profile(protocol: Protocol, *, height: int, buyer: str, seller: str,
                     profile_id: str, price: int) -> dict:
    """Atomically settle an assumed mutually authorized sale, preserving state.

    Signer strings abstract consent/signatures. The price is a scenario input,
    not an estimated market price. No RPs or quota counters are created/reset.
    """
    integer(price, "purchase price")
    def operation(state: State) -> dict:
        target = protocol._profile(state, profile_id)
        protocol._owned(state, seller, target)
        protocol._account(state, buyer)
        inherited = protocol._rp_at(target, height)
        fee = protocol.parameters.transaction_fee
        protocol._settle(state, buyer, price + fee, 0,
                         [(seller, price), (protocol.parameters.fee_account, fee)])
        target.owner = buyer
        return {"profile": profile_id, "signer": buyer, "buyer": buyer,
                "seller": seller, "price": price, "fee": fee,
                "inherited_effective_rp": inherited,
                "inherited_created_posts": target.created_posts}
    return protocol._apply(height, "experimental_profile_purchase", operation)


def fund_wallet(protocol: Protocol, *, height: int, funder: str,
                recipient: str, amount: int) -> dict:
    """Transfer an explicitly budgeted outside gift; fees are paid by the funder."""
    integer(amount, "funding amount", 1)
    def operation(state: State) -> dict:
        protocol._account(state, recipient)
        fee = protocol.parameters.transaction_fee
        protocol._settle(state, funder, amount + fee, 0,
                         [(recipient, amount), (protocol.parameters.fee_account, fee)])
        return {"signer": funder, "recipient": recipient, "amount": amount,
                "fee": fee, "classification": "external gift, not borrowing"}
    return protocol._apply(height, "experimental_external_funding", operation)
