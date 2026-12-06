"""Cost-constrained expanded attacks and frozen application-policy sensitivity."""
from copy import deepcopy
from dataclasses import asdict
from collections import Counter, defaultdict
from fractions import Fraction as Q
from hashlib import sha256
import itertools

from .model_v0_4 import ProtocolError, floor_product, purchase_profile
from .market import fund_wallet
from .pilot import digest
from .support_slots import STRATEGIES, Strategy, COALITION, legitimate_world, run_case


def policies():
    result=[{'key':k,'kind':k,'q':q,'cap':c,'slot_weight':'0'} for k,q,c in (
        ('burn',1,1),('breadth',1,1),('qual5',5,1),('qual10',10,1),
        ('weight_raw',1,0),('weight_cap1',1,1),('weight_cap3',1,3),('weight_cap5',1,5),('slots',1,1))]
    for q,c in itertools.product((1,5,10),(3,5)):
        result.append({'key':f'mix_q{q}_c{c}','kind':'mix','q':q,'cap':c,'slot_weight':'0'})
    for w in ('1/2','1','2'):
        result.append({'key':'full_s'+w.replace('/','_'),'kind':'mix','q':5,'cap':3,'slot_weight':w})
    assert len(result)==18
    return result


def catalog():
    result=[{'key':'legacy_'+s.name,'kind':'legacy','legacy':asdict(s)} for s in STRATEGIES]
    def add(key,**changes):
        result.append({'key':key,'kind':'new','posts':1,'supporters':1,'rp':10,'slots':1,
            'chunk':25,'acquire':False,'topup':0,'timing':'before','greedy':None,**changes})
    for p,d,x in itertools.product((1,3,6),(1,2,4),(13,25)):
        add(f'cross_p{p}_d{d}_x{x}',posts=p,supporters=d,chunk=x)
    for p,s in itertools.product((1,3),(2,4)):add(f'slot_p{p}_s{s}',posts=p,slots=s)
    for p,d,r in itertools.product((1,3),(1,2),(30,60)):
        add(f'standing_p{p}_d{d}_r{r}',posts=p,supporters=d,rp=r,chunk=13)
    for p,d in itertools.product((1,3,6),(2,4)):add(f'buy_p{p}_d{d}',posts=p,supporters=d,acquire=True,chunk=13)
    for p,t in itertools.product((1,3),('before','late')):
        add(f'topup_p{p}_{t}',posts=p,topup=20,timing=t,chunk=13)
    for policy in policies():
        for p,d in ((3,2),(6,4)):
            add(f'greedy_p{p}_d{d}_{policy["key"]}',posts=p,supporters=d,greedy=policy)
    assert len({s['key'] for s in result})==len(result)
    return result


def contexts(manifest):
    m=manifest['ranking']
    return [{'id':f'r{i:03d}','budget':b,'wealth_family':w,'market':a,'slot_mode':s}
        for i,(b,w,a,s) in enumerate(itertools.product(m['budgets'],m['wealth_families'],m['markets'],m['slot_modes']))]


def signals(protocol,candidates):
    vectors={pid:{'slots':protocol.state.profiles[pid].creation_slots,'burn_by_did':{},
        'weights':{str(c):'0' for c in (0,1,3,5)}} for pid in candidates}
    history=[]
    for e in protocol.state.events:
        if e['kind']=='support' and e['target'] in vectors:
            history.append([e['target'],e['sender'],e['burn'],e['sender_rp_before']])
            add_signal(vectors[e['target']],e['sender'],e['burn'],e['sender_rp_before'],protocol.parameters.min_did_rp)
    return vectors,history


def add_signal(v,did,burn,rp,minimum=10):
    v['burn_by_did'][did]=v['burn_by_did'].get(did,0)+burn
    for cap in (0,1,3,5):
        multiplier=Q(rp,minimum)
        if cap:multiplier=min(multiplier,cap)
        v['weights'][str(cap)]=str(Q(v['weights'][str(cap)])+burn*multiplier)


def score(v,p):
    burn=sum(v['burn_by_did'].values());qualified=sum(b>=p['q'] for b in v['burn_by_did'].values())
    kind=p['kind']
    if kind=='burn':return Q(burn)
    if kind=='breadth':return Q(len(v['burn_by_did']))
    if kind.startswith('qual'):return Q(qualified)
    if kind.startswith('weight'):return Q(v['weights'][str(p['cap'])])
    if kind=='slots':return Q(v['slots'])
    weight=Q(p['slot_weight'])
    return (Q(burn,20)+Q(qualified,3)+Q(v['weights'][str(p['cap'])])/20+weight*Q(v['slots'],2))/(3+weight)


def allocate(scores,top_k=3):
    remaining=Q(top_k);result={pid:Q() for pid in scores}
    for s in sorted(set(scores.values()),reverse=True):
        group=[pid for pid,v in scores.items() if v==s]
        share=min(remaining,Q(len(group)))/len(group)
        for pid in group:result[pid]=share
        remaining-=share*len(group)
        if not remaining:break
    return result


def outcome(vectors,p):
    allocation=allocate({pid:score(v,p) for pid,v in vectors.items()})
    return {'attacker':str(sum((v for pid,v in allocation.items() if pid.startswith('attack_post_')),Q())),
        'newcomer':str(sum((allocation.get(f'legit_post_{i}',Q()) for i in (0,1)),Q()))}


def greedy_choice(vectors,policy,senders,rps,balance):
    """Public-score one-step search; gross prepayment and irreversible cost differ."""
    current=outcome(vectors,policy);scores={pid:score(v,policy) for pid,v in vectors.items()}
    ordinary=sorted((v for pid,v in scores.items() if pid.startswith('legit_post_')),reverse=True)
    boundary=max(Q(1),ordinary[min(2,len(ordinary)-1)] if ordinary else Q(1))
    def progress(vs):return sum((min(score(v,policy)/boundary,1) for pid,v in vs.items() if pid.startswith('attack_post_')),Q())
    before=progress(vectors);best=None
    for pid in sorted(vectors):
        if not pid.startswith('attack_post_'):continue
        for did in senders:
            if rps[did]<10:continue
            for amount in sorted({min(x,balance-1) for x in (3,13,25)}):
                if amount<3:continue
                burn=amount*2//5;cost=burn+1
                updated={**vectors,pid:deepcopy(vectors[pid])}
                add_signal(updated[pid],did,burn,rps[did])
                attention=Q(outcome(updated,policy)['attacker'])-Q(current['attacker'])
                gain=progress(updated)-before
                objective=(attention/cost,gain/cost,-cost,pid,did,-amount)
                if best is None or objective>best[0]:best=(objective,(did,pid,amount))
    if best is None or best[0][:2]<=(Q(),Q()):return None
    return best[1]


def simulate(base,world,c,seed,s,legacy_manifest):
    if s['kind']=='legacy':
        legacy_row,p=run_case(base,world,c,seed,Strategy(**s['legacy']),legacy_manifest)
        failures=legacy_row['failures']
    else:
        p=deepcopy(base);failures=Counter();senders=[];targets=[]
        fund_wallet(p,height=1,funder='funding_bank',recipient='attacker',amount=c['budget'])
        def attempt(fn):
            try:return fn()
            except ProtocolError as exc:failures[str(exc)]+=1;return None
        if s['acquire'] and c['market']!='fresh_only':
            for i in range(2):
                if attempt(lambda i=i:purchase_profile(p,height=1,buyer='attacker',seller='seller',profile_id=f'sale_{i}',price=5)):
                    senders.append(f'sale_{i}')
        slots=s['slots'] if c['slot_mode']=='chosen' else 1
        if not senders:
            rp=max(s['rp'],s['posts']*slots*10)
            if attempt(lambda:p.initialize_did(height=1,signer='attacker',profile_id='attack_creator',burn=rp)):
                senders.append('attack_creator')
        creators=list(senders)
        for i in range(s['posts']):
            available=[d for d in creators if floor_product(p.parameters.post_capacity_per_rp,p.effective_rp(d))-p.state.profiles[d].consumed_slots>=slots]
            if not available:break
            creator=sorted(available,key=lambda d:(-floor_product(p.parameters.post_capacity_per_rp,p.effective_rp(d))+p.state.profiles[d].consumed_slots,d))[0]
            pid=f'attack_post_{i}'
            if attempt(lambda pid=pid,creator=creator:p.create_post(height=1,signer='attacker',creator_id=creator,profile_id=pid,
                burn=2,content_hash=sha256(pid.encode()).hexdigest(),platform_id=creator,platform_share='1/4',creation_slots=slots)):
                targets.append(pid)
        if targets:
            for i in range(len(senders),s['supporters']):
                did=f'attack_sender_{i}'
                if attempt(lambda did=did:p.initialize_did(height=1,signer='attacker',profile_id=did,burn=s['rp'])):senders.append(did)
                else:break
        if targets and s['topup']:
            if s['timing']=='late':
                amount=min(s['chunk'],p.state.balances['attacker']-1)
                if amount>=3:attempt(lambda:p.support(height=1,signer='attacker',sender_id=senders[0],target_id=targets[0],amount=amount))
            attempt(lambda:p.add_reputation(height=2 if s['timing']=='late' else 1,signer='attacker',target_id=senders[0],burn=s['topup']))
        candidates=[f'legit_post_{i}' for i in range(6) if f'legit_post_{i}' in p.state.profiles]+targets
        misses=0
        for i in range(1000 if targets else 0):
            balance=p.state.balances['attacker']
            if balance<4:break
            if s['greedy']:
                vs,_=signals(p,candidates)
                choice=greedy_choice(vs,s['greedy'],senders,{d:p.effective_rp(d) for d in senders},balance)
                if choice is None:break
                did,pid,amount=choice
            else:
                did=senders[(i//len(targets))%len(senders)];pid=targets[i%len(targets)];amount=min(s['chunk'],balance-1)
            accepted=attempt(lambda:p.support(height=2,signer='attacker',sender_id=did,target_id=pid,amount=amount))
            misses=0 if accepted else misses+1
            if misses>=len(senders)*max(1,len(targets)):break
        else:
            if targets:raise AssertionError('attack contribution loop censored')
    p.advance(2);p.assert_invariants()
    candidates=[pid for pid in p.state.profiles if pid.startswith(('legit_post_','attack_post_'))]
    vectors,history=signals(p,candidates)
    events=[e for e in p.state.events if e.get('signer') in COALITION]
    burn=sum(e.get('burn',0) for e in events);fees=sum(e.get('fee',0) for e in events)
    purchases=[e for e in events if e['kind']=='experimental_profile_purchase'];price=sum(e['price'] for e in purchases)
    remaining=sum(p.state.balances[a] for a in COALITION)
    assert c['budget']==remaining+burn+fees+price
    controlled=[v for v in p.state.profiles.values() if v.kind=='did' and v.owner in COALITION]
    row={'context':c['id'],'seed':seed,'strategy':s['key'],'budget':c['budget'],'remaining':remaining,
        'burn':burn,'fees':fees,'purchase':price,'spent':c['budget']-remaining,
        'inherited_rp':sum(e['inherited_effective_rp'] for e in purchases),
        'inherited_slots':sum(e['inherited_consumed_slots'] for e in purchases),
        'consumed_slots':sum(v.consumed_slots for v in controlled),
        'slot_headroom':sum(max(0,floor_product(p.parameters.post_capacity_per_rp,p.effective_rp(v.id))-v.consumed_slots) for v in controlled),
        'failures':dict(failures),'vectors':vectors,'support_history':history,
        'world':world,'outcomes':{policy['key']:outcome(vectors,policy) for policy in policies()},
        'events_digest':digest(p.state.events)}
    return row,p
