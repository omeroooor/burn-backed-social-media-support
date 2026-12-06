"""Transaction-based lifecycle comparisons with permanent and resettable admission."""
from collections import Counter
from dataclasses import replace
from fractions import Fraction as Q
from hashlib import sha256
import itertools
import random

from .model_v0_4 import Protocol, ProtocolError, AdmissionAblation, LocalMessenger, MessagePolicy, floor_product
from .market import fund_wallet
from .pilot import digest


def lifecycle_contexts(manifest):
    m=manifest['lifecycle']
    return [{'id':f'l{i:03d}','budget':b,'slots':s,'operation':op,'reset_comparator':reset}
        for i,(b,s,op,reset) in enumerate(itertools.product(m['budgets'],m['slots'],m['operations'],(False,True)))]


def lifecycle_case(params,manifest,c,seed):
    m=manifest['lifecycle'];rng=random.Random(seed+9100003)
    offered=[rng.random()<float(Q(m['attempt_probability'])) for _ in range(m['horizon'])]
    p=Protocol(params,{'a':c['budget']-10,'b':10,'validator':0},
        admission_ablation=AdmissionAblation(capacity=False) if c['reset_comparator'] else None)
    p.initialize_did(height=0,signer='a',profile_id='creator',burn=40)
    effective_used=0;created=0;failures=Counter();trace=[]
    def afford(wallet,amount,height):
        other='b' if wallet=='a' else 'a';short=max(0,amount-p.state.balances[wallet])
        if short and p.state.balances[other]>=short+params.transaction_fee:
            fund_wallet(p,height=height,funder=other,recipient=wallet,amount=short)
        return p.state.balances[wallet]>=amount
    for h,attempted in enumerate(offered,1):
        p.advance(h);owner=p.state.profiles['creator'].owner
        if h%m['refresh_every']==0 and afford(owner,m['refresh_burn']+params.transaction_fee,h):
            p.add_reputation(height=h,signer=owner,target_id='creator',burn=m['refresh_burn'])
        admitted=False;life=False
        if attempted:
            try:
                if c['reset_comparator'] and effective_used+c['slots']>floor_product(params.post_capacity_per_rp,p.effective_rp('creator')):
                    raise ProtocolError('alternative admission counter exhausted')
                if not afford(owner,2+params.transaction_fee,h):raise ProtocolError('coalition has insufficient prepaid funds')
                pid=f'object_{created}'
                p.create_post(height=h,signer=owner,creator_id='creator',profile_id=pid,burn=2,
                    content_hash=sha256(pid.encode()).hexdigest(),platform_id='creator',platform_share='0',creation_slots=c['slots'])
                created+=1;effective_used+=c['slots'];admitted=True
                if afford(owner,params.transaction_fee,h):
                    if c['operation']=='tombstone':p.tombstone(height=h,signer=owner,profile_id=pid)
                    else:
                        target='creator' if c['operation']=='did_transfer' else pid
                        p.transfer_profile(height=h,signer=owner,profile_id=target,new_owner='b' if owner=='a' else 'a')
                    life=True
                    if c['reset_comparator']:
                        effective_used=0 if c['operation']=='did_transfer' else effective_used-c['slots']
            except ProtocolError as exc:failures[str(exc)]+=1
        p.assert_invariants()
        if not c['reset_comparator']:assert effective_used==p.state.profiles['creator'].consumed_slots
        trace.append({'height':h,'offered':attempted,'admitted':admitted,'lifecycle_completed':life,
            'current_rp':p.effective_rp('creator'),'effective_admission_units':effective_used,
            'permanent_units':p.state.profiles['creator'].consumed_slots})
    # Transfer events identify the payer as old_owner; other events use signer.
    # Both event schemas are included in coalition expenditure.
    own=[e for e in p.state.events if e.get('signer',e.get('old_owner')) in ('a','b')]
    burn=sum(e.get('burn',0) for e in own)
    fee=sum(e.get('fee',0) for e in own)
    remaining=p.state.balances['a']+p.state.balances['b']
    assert c['budget']==burn+fee+remaining
    assert p.state.profiles['creator'].consumed_slots==created*c['slots']
    return {'context':c['id'],'seed':seed,'created':created,'permanent_units':created*c['slots'],
        'effective_admission_units':effective_used,'burn':burn,'fees':fee,'remaining':remaining,'spent':c['budget']-remaining,
        'offered_digest':digest(offered),'failures':dict(failures),'trace':trace,'events_digest':digest(p.state.events)},p
