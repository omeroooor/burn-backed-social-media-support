"""Revocable hosting: symmetric finite planning conditional on a fixed owner rule."""
from dataclasses import dataclass
from fractions import Fraction as Q
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import itertools
import random
from tempfile import TemporaryDirectory

from .model_v0_4 import Protocol
from .hosting import ContentHost
from .pilot import digest


def contexts(manifest):
    m=manifest['hosting'];out=[]
    def add(**changes):
        out.append({'id':f'h{len(out):03d}','response':1,'probability':'3/10','multiplier':'0','backup':True,
            'failure':'none','share':m['platform_share'],'cost_multiplier':1,'planning':m['planning_horizon'],**changes})
    for response,p,mult,backup,failure in itertools.product(m['responses'],m['demand_probabilities'],m['unavailable_multipliers'],m['backups'],m['failures']):
        add(response=response,probability=p,multiplier=mult,backup=backup,failure=failure)
    for response,p,mult in itertools.product((1,0),('3/10','7/10'),('0','1')):
        for override in ({'share':'1/2'},{'cost_multiplier':2},{'planning':4}):
            add(response=response,probability=p,multiplier=mult,**override)
    assert len(out)==96
    return out


def planner(*,probability,payment,multiplier,storage,active,retrieval,setup,discount,response):
    """Every action uses identical remaining horizon and monitoring assumptions."""
    limit=response or 10**6
    @lru_cache(None)
    def solve(left,strikes,retained,data_available):
        if left<=0:return Q(),'exit'
        choices=[(Q(),0,'exit')]
        if retained or data_available:
            future=solve(left-1,0,True,data_available)[0]
            value=probability*payment-storage-active-probability*retrieval-(0 if retained else setup)+discount*future
            choices.append((value,2,'serve'))
        future=solve(left-1,strikes+1,retained,data_available)[0] if strikes+1<limit else Q()
        value=probability*multiplier*payment-(storage if retained else 0)+discount*future
        choices.append((value,1,'withhold'))
        value,_,action=max(choices)
        return value,action
    return solve


@dataclass
class Provider:
    name:str
    host:ContentHost
    setup:Q
    storage:Q
    active:Q
    retrieval:Q
    reserve:Q
    plan:object
    retained:bool=False
    revenue:int=0
    cost:Q=Q()
    last_action:str='none'
    entries:int=0

    @property
    def capital(self):return self.reserve+self.revenue-self.cost


def run_case(params,manifest,c,seed):
    m=manifest['hosting'];horizon=m['horizon'];alpha=Q(c['share']);prob=Q(c['probability']);mult=Q(c['multiplier'])
    rng=random.Random(seed+9300003);latent=[rng.random() for _ in range(horizon)]
    p=Protocol(params,{'creator':100000,'supporter':100000,'host_a_operator':1000,'host_b_operator':1000,'validator':0})
    big=params.min_did_rp+horizon*params.decay_per_block
    for owner,did,burn in (('creator','creator_did',big),('supporter','supporter_did',big),('host_a_operator','host_a',10),('host_b_operator','host_b',10)):
        p.initialize_did(height=0,signer=owner,profile_id=did,burn=burn)
    content=b'Follow-up revocable hosting: recoverable bytes and contingent rewards.\n';ch=sha256(content).hexdigest()
    p.create_post(height=0,signer='creator',creator_id='creator_did',profile_id='post',burn=2,content_hash=ch,platform_id='host_a',platform_share=alpha)
    owner_initialization=100000-p.state.balances['creator']
    reward=m['support_amount']-m['support_amount']*params.burn_fraction.numerator//params.burn_fraction.denominator
    owner_part=(reward*(1-alpha)).numerator//(reward*(1-alpha)).denominator
    payment=reward-owner_part
    excluded=set();strikes=0;pending=None;switches=0;settings=0;owner_income=0;support_count=0;offline_income=0;available_count=0
    backup_cost=Q(m['backup_setup']) if c['backup'] else Q();copy_cost=Q();trace=[]
    with TemporaryDirectory() as directory:
        providers={}
        for name,setup,active in (('host_a',Q(1),Q(1,4)),('host_b',Q(2),Q(3,20))):
            factor=c['cost_multiplier'];storage=Q(1,20)*factor;retrieval=Q(1,100)*factor;setup*=factor;active*=factor
            plan=planner(probability=prob,payment=payment,multiplier=mult,storage=storage,active=active,retrieval=retrieval,
                setup=setup,discount=Q(m['discount']),response=c['response'])
            providers[name]=Provider(name,ContentHost(Path(directory)/name),setup,storage,active,retrieval,Q(m['initial_reserve']),plan)
        backup=ContentHost(Path(directory)/'backup')
        if c['backup']:backup.put(content)
        def discard(v):
            v.retained=False
            path=v.host.root/ch
            if path.is_file():path.unlink()
        def source(v,height):
            if v.retained and v.host.online:return v.host
            if c['backup']:return backup
            for other in providers.values():
                if other is not v and other.retained and other.host.online and other.last_action=='serve':return other.host
            return 'initial' if height==1 else None
        for height in range(1,horizon+1):
            p.advance(height)
            if c['failure']=='loss' and height>=m['failure_height']:
                providers['host_a'].host.online=False;discard(providers['host_a'])
            if pending is not None:
                excluded.add(pending);discard(providers[pending]);pending=None;strikes=0
            route=p.state.profiles['post'].platform_id
            if route in excluded or route not in providers:
                offers=[]
                for name,v in providers.items():
                    if name in excluded or not v.host.online:continue
                    data=source(v,height) is not None
                    val,action=v.plan(min(c['planning'],horizon-height+1),0,v.retained,data)
                    prepay=v.storage+v.active+v.retrieval+(0 if v.retained else v.setup)
                    if action=='serve' and val>=0 and v.capital>=prepay:offers.append((-val,name))
                new=min(offers)[1] if offers else 'creator_did'
                share=alpha if new in providers else Q()
                old=p.state.profiles['post']
                if old.platform_id!=new or old.platform_share!=share:
                    p.configure_platform(height=height,signer='creator',profile_id='post',platform_id=new,platform_share=share)
                    settings+=params.transaction_fee;switches+=new in providers
                route=new
            selected=providers.get(route);action='unselected';available=False;setup_cost=Q();active_cost=Q()
            if selected is not None:
                v=selected;data=source(v,height)
                if not v.host.online:action='forced_loss'
                else:
                    _,action=v.plan(min(c['planning'],horizon-height+1),strikes,v.retained,data is not None)
                    prepay=v.storage+v.active+v.retrieval+(0 if v.retained else v.setup)
                    if action=='serve' and v.capital<prepay:action='liquidity_exit'
                    if action=='serve':
                        if not v.retained:
                            recovered=content if data=='initial' else data.get(ch)
                            assert v.host.put(recovered)==ch
                            v.retained=True;v.entries+=1;setup_cost=v.setup
                            if height!=1:copy_cost+=Q(m['migration'])
                        assert v.host.get(ch)==content
                        available=True;active_cost=v.active
                    elif action in ('exit','liquidity_exit'):
                        discard(v)
                v.last_action=action
            storage_cost=Q()
            for v in providers.values():
                if v.retained:
                    expense=v.storage+(setup_cost+active_cost if v is selected else 0)
                    if v.capital<expense:
                        assert v is not selected or not available
                        discard(v)
                    else:v.cost+=expense;storage_cost+=v.storage
                assert v.capital>=0
            available_count+=available
            supports=latent[height-1]<float(prob*(1 if available else mult))
            receipt=0
            if supports:
                e=p.support(height=height,signer='supporter',sender_id='supporter_did',target_id='post',amount=m['support_amount'])
                support_count+=1;owner_income+=e['owner_reward']
                if selected is not None:
                    receipt=e['platform_reward'];selected.revenue+=receipt
                    if available:selected.cost+=selected.retrieval
                    else:offline_income+=receipt
            if c['backup']:backup_cost+=Q(m['backup_per_block'])
            if selected is not None:
                strikes=0 if available else strikes+1
                if c['response'] and strikes>=c['response']:pending=route
            recoverable=bool(c['backup'] or any(v.retained and v.host.online and v.last_action=='serve' for v in providers.values()))
            for v in providers.values():assert v.capital>=0
            trace.append({'height':height,'route':route,'action':action,'available':available,'recoverable':recoverable,
                'support':supports,'platform_receipt':receipt,'strikes':strikes,'pending_exclusion':pending,
                'setup_cost':str(setup_cost),'active_cost':str(active_cost),'storage_total':str(storage_cost),
                'provider_capital':{n:str(v.capital) for n,v in providers.items()}})
        p.assert_invariants()
        costs=sum((v.cost for v in providers.values()),Q());revenue=sum(v.revenue for v in providers.values())
        assert sum(p.state.balances[f'{n}_operator']-989 for n in providers)==revenue
        assert p.state.balances['creator']-100000==-owner_initialization+owner_income-settings
        result={'context':c['id'],'seed':seed,'availability':str(Q(available_count,horizon)),'support_count':support_count,
            'offline_income':offline_income,'switches':switches,'provider_revenue':revenue,'provider_cost':str(costs),
            'provider_net':str(revenue-costs),'owner_income':owner_income,'owner_initialization':owner_initialization,
            'owner_operating_net':str(owner_income-settings-backup_cost-copy_cost),
            'owner_fully_loaded_net':str(owner_income-settings-backup_cost-copy_cost-owner_initialization),
            'backup_cost':str(backup_cost),'copy_cost':str(copy_cost),'settings_fees':settings,
            'provider_initialization':22,'recoverable_final':trace[-1]['recoverable'],'trace':trace,
            'latent_digest':digest(latent),'events_digest':digest(p.state.events)}
        return result,p
