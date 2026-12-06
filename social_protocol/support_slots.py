"""Shared ranking strategies, workloads and transaction-based signal calculations."""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass
from fractions import Fraction
from hashlib import sha256
import itertools
import random

from .market import fund_wallet
from .model_v0_4 import Protocol, ProtocolError, floor_product, purchase_profile
from .pilot import digest
from .support_signals import support_vector
from .workloads import generate_workload

RULES = ("burn", "breadth", "qualified_breadth", "weighted", "weighted_capped", "slots", "support_composite", "full_composite")
COALITION = ("attacker", "attack_0", "attack_1", "attack_2", "attack_3")


@dataclass(frozen=True)
class Strategy:
    name: str
    supporters: int = 1
    rp: int = 10
    posts: int = 1
    slots: int = 1
    chunk: int = 20
    late_topup: int = 0
    acquisition: bool = False
    separate_wallets: bool = False


STRATEGIES = (
    Strategy("owner_only"), Strategy("split2",supporters=2),
    Strategy("split4",supporters=4,chunk=10), Strategy("dust8",supporters=8,chunk=3),
    Strategy("high_owner",rp=60), Strategy("high_split2",supporters=2,rp=30,chunk=10),
    Strategy("multi3",posts=3,chunk=10), Strategy("slots4",slots=4),
    Strategy("slots8",slots=8), Strategy("late_topup",late_topup=20),
    Strategy("acquire2",supporters=2,acquisition=True),
    Strategy("coordinated_wallets",supporters=4,chunk=10,separate_wallets=True))


def conditions(manifest):
    return [{"id":f"s{i:03d}","budget":budget,"wealth_family":wealth,"market":market,"slot_mode":slots}
        for i,(budget,wealth,market,slots) in enumerate(itertools.product(manifest["budgets"],manifest["wealth_families"],manifest["markets"],manifest["slot_modes"]))]


def score(vector,rule,anchors):
    values={"burn":Fraction(vector["support_burn"]),"breadth":Fraction(vector["unique_supporter_dids"]),
        "qualified_breadth":Fraction(vector["qualifying_unique_dids"]),"weighted":Fraction(vector["weighted_support"]),
        "weighted_capped":Fraction(vector["capped_weighted_support"]),"slots":Fraction(vector["creation_slots"])}
    if rule in values:return values[rule]
    terms=[Fraction(vector[field])/denominator for field,denominator in anchors.items()
           if field!='creation_slots' or rule=='full_composite']
    return sum(terms,Fraction())/len(terms)


def exposure(vectors,rule,manifest):
    scores={p:score(v,rule,manifest['score_anchors']) for p,v in vectors.items()}
    remaining=Fraction(manifest['top_k']); allocation={p:Fraction() for p in scores}
    for value in sorted(set(scores.values()),reverse=True):
        tied=[p for p,s in scores.items() if s==value]
        share=min(remaining,Fraction(len(tied)))/len(tied)
        for p in tied:allocation[p]=share
        remaining-=share*len(tied)
        if not remaining:break
    return {'attacker_exposure':str(sum((v for p,v in allocation.items() if p.startswith('attack_post_')),Fraction())),
        'newcomer_exposure':str(sum((allocation.get('legit_post_'+str(i),Fraction()) for i in (0,1)),Fraction())),
        'allocation':{p:str(v) for p,v in sorted(allocation.items())},'scores':{p:str(v) for p,v in sorted(scores.items())}}


def legitimate_world(params,condition,seed):
    wealth=generate_workload(seed=seed,wealth_family=condition['wealth_family'],legitimate_users=18,horizon=1,
        legitimate_request_probability=0,attacker_attempts_per_block=0,equal_balance=100,pareto_scale=20,
        pareto_shape=1.5,max_balance=200,normalize_wealth_total=True,independent_order_rng=True)
    names=[f'creator_{i}' for i in range(6)]+[f'supporter_{i}' for i in range(12)]
    balances={name:wealth.legitimate_balances[f'user_{i}'] for i,name in enumerate(names)}
    balances.update({'host':1000,'seller':2000,'funding_bank':100000,'validator':0,**{a:0 for a in COALITION}})
    p=Protocol(params,balances)
    failures=Counter()
    p.initialize_did(height=0,signer='host',profile_id='host_did',burn=10)
    for i in range(2):
        did=f'sale_{i}';p.initialize_did(height=0,signer='seller',profile_id=did,burn=40)
        if condition['market']=='cheap_used':
            p.create_post(height=0,signer='seller',creator_id=did,profile_id=f'seller_old_{i}',burn=2,
                content_hash=sha256(f'seller {i}'.encode()).hexdigest(),platform_id=did,platform_share='0',creation_slots=3)
    rng=random.Random(seed+7000003)
    desired_slots=[rng.choice([1,2]) for _ in range(6)]
    schedule=[(j,i,rng.choice([5,10,20])) for j in range(12) for i in range(6) if rng.random()<.3]
    creators=[]
    for i in range(6):
        owner=f'creator_{i}';did=f'creator_did_{i}'
        burn=min([10,10,30,30,50,50][i],p.state.balances[owner]-4)
        if burn<10:failures['creator_unfunded']+=1;continue
        p.initialize_did(height=0,signer=owner,profile_id=did,burn=burn)
        slots=1 if condition['slot_mode']=='unit' else min(desired_slots[i],burn//10)
        p.create_post(height=0,signer=owner,creator_id=did,profile_id=f'legit_post_{i}',burn=2,
            content_hash=sha256(f'legit {i}'.encode()).hexdigest(),platform_id='host_did',platform_share='1/4',creation_slots=slots)
        creators.append(did)
    supporters=[]
    for j in range(12):
        owner=f'supporter_{j}';did=f'supporter_did_{j}'
        burn=min([10,10,10,10,30,30,30,30,50,50,50,50][j],p.state.balances[owner]-5)
        if burn<10:failures['supporter_unfunded']+=1;continue
        p.initialize_did(height=0,signer=owner,profile_id=did,burn=burn);supporters.append(did)
    for j,i,amount in schedule:
        try:p.support(height=1,signer=f'supporter_{j}',sender_id=f'supporter_did_{j}',target_id=f'legit_post_{i}',amount=amount)
        except ProtocolError as exc:failures[str(exc)]+=1
    p.advance(1)
    return p,{'wealth_total':sum(wealth.legitimate_balances.values()),'wealth_digest':digest(wealth.legitimate_balances),
        'offered_support_digest':digest(schedule),'creator_ids':creators,'failures':dict(failures),
        'legitimate_events_digest':digest([e for e in p.state.events if e['kind']=='support'])}


def run_case(base,world,condition,seed,strategy,manifest):
    p=deepcopy(base);failures=Counter();candidates=[];senders=[]
    fund_wallet(p,height=1,funder='funding_bank',recipient='attacker',amount=condition['budget'])
    start=len(p.state.events)
    def attempt(call):
        try:return call()
        except ProtocolError as exc:failures[str(exc)]+=1;return None
    if strategy.acquisition and condition['market']!='fresh_only':
        for i in range(2):
            if attempt(lambda i=i:purchase_profile(p,height=1,buyer='attacker',seller='seller',profile_id=f'sale_{i}',price=5)):
                senders.append(f'sale_{i}')
    chosen_slots=1 if condition['slot_mode']=='unit' else strategy.slots
    if senders:creator=senders[0]
    else:
        creator='attack_creator'
        target_rp=max(strategy.rp,chosen_slots*strategy.posts*10)
        if attempt(lambda:p.initialize_did(height=1,signer='attacker',profile_id=creator,burn=target_rp)):
            senders.append(creator)
    if creator in p.state.profiles:
        for i in range(strategy.posts):
            pid=f'attack_post_{i}'
            if attempt(lambda pid=pid:p.create_post(height=1,signer='attacker',creator_id=creator,profile_id=pid,
                content_hash=sha256(pid.encode()).hexdigest(),burn=2,platform_id=creator,platform_share='1/4',creation_slots=chosen_slots)):
                candidates.append(pid)
    if candidates:
        for i in range(len(senders),strategy.supporters):
            wallet=COALITION[i] if strategy.separate_wallets and i<len(COALITION) else 'attacker'
            if wallet!='attacker':
                amount=min(strategy.rp+1+strategy.chunk+1,p.state.balances['attacker']-1)
                if amount<strategy.rp+1:continue
                fund_wallet(p,height=1,funder='attacker',recipient=wallet,amount=amount)
            did=f'attack_sender_{i}'
            if attempt(lambda wallet=wallet,did=did:p.initialize_did(height=1,signer=wallet,profile_id=did,burn=strategy.rp)):
                senders.append(did)
    def donate(sequence,height):
        did=senders[sequence%len(senders)];wallet=p.state.profiles[did].owner
        if wallet!='attacker' and p.state.balances[wallet]<4:
            funding=min(strategy.chunk+1,p.state.balances['attacker']-1)
            if funding>=1:fund_wallet(p,height=height,funder='attacker',recipient=wallet,amount=funding)
        amount=min(strategy.chunk,p.state.balances[wallet]-1)
        if amount<3:return False
        return attempt(lambda:p.support(height=height,signer=wallet,sender_id=did,
                         target_id=candidates[sequence%len(candidates)],amount=amount)) is not None
    first=0
    if candidates and strategy.late_topup:
        donate(0,1);first=1
        attempt(lambda:p.add_reputation(height=2,signer='attacker',target_id=senders[0],burn=strategy.late_topup))
    if candidates:
        misses=0
        for sequence in range(first,200):
            if donate(sequence,2):misses=0
            else:misses+=1
            if misses>=len(senders):break
        else:raise AssertionError('offered attack loop censored a budget-limited strategy')
    p.advance(2);p.assert_invariants()
    vectors={pid:support_vector(p,pid,qualifying_burn=manifest['qualifying_burn'],reputation_cap=manifest['reputation_cap'])
        for pid in [f'legit_post_{i}' for i in range(6)]+candidates if pid in p.state.profiles}
    events=p.state.events[start:]
    burns=sum(e.get('burn',0) for e in events if e.get('signer') in COALITION)
    fees=sum(e.get('fee',0) for e in events if e.get('signer') in COALITION)
    purchases=[e for e in events if e['kind']=='experimental_profile_purchase']
    price=sum(e['price'] for e in purchases)
    remaining=sum(p.state.balances[a] for a in COALITION)
    assert condition['budget']==remaining+burns+fees+price
    controlled=[v for v in p.state.profiles.values() if v.kind=='did' and v.owner in COALITION]
    row={'condition_id':condition['id'],'seed':seed,'strategy':asdict(strategy),'strategy_key':strategy.name,
        'budget':condition['budget'],'remaining':remaining,'own_burn':burns,'own_fees':fees,'purchase_prices':price,
        'net_expenditure':condition['budget']-remaining,'newly_funded_rp':burns*p.parameters.rp_per_coin,
        'inherited_rp':sum(e['inherited_effective_rp'] for e in purchases),
        'inherited_consumed_slots':sum(e['inherited_consumed_slots'] for e in purchases),
        'attacker_posts':len(candidates),'new_creation_slots':sum(vectors[pid]['creation_slots'] for pid in candidates),
        'controlled_consumed_slots':sum(v.consumed_slots for v in controlled),
        'attacker_slot_headroom':sum(max(0,floor_product(p.parameters.post_capacity_per_rp,p.effective_rp(v.id))-v.consumed_slots) for v in controlled),
        'legitimate_slot_headroom':sum(max(0,floor_product(p.parameters.post_capacity_per_rp,p.effective_rp(did))-p.state.profiles[did].consumed_slots) for did in world['creator_ids']),
        'world':world,'failures':dict(failures),'vectors':vectors,
        'outcomes':{rule:exposure(vectors,rule,manifest) for rule in RULES},'events_digest':digest(p.state.events)}
    return row,p
