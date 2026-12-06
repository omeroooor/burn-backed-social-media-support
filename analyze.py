"""Reproduce ranking, lifecycle and hosting analyses from saved observations.

Reads observations from data/ and reference summaries from results/analysis.json.
Computes summaries, paired contrasts and plots for the three reported experiments.
"""
import argparse
from collections import Counter,defaultdict
from fractions import Fraction as Q
from hashlib import sha256
import itertools
import json
from pathlib import Path
import time
import numpy as np
from social_protocol import followup_ranking as rank,followup_resources as resources,followup_hosting as hosting
from social_protocol.pilot import digest,write_json
from verify import ROOT,read,filehash,verify_selection,verify_package
ANALYSIS_KEYS = ['ranking_summaries', 'ranking_contrasts', 'lifecycle_summaries', 'lifecycle_contrasts', 'hosting_summaries', 'hosting_contrasts']

def rows(path):
    with path.open(encoding='utf-8') as stream:
        for line in stream:yield json.loads(line)

def check_rank_row(row,c,p):
    assert row['budget']==c['budget']==row['remaining']+row['burn']+row['fees']+row['purchase']
    assert row['spent']==row['budget']-row['remaining']
    assert 0<=row['burn']<=row['budget'] and row['remaining']>=0
    n=row['purchase']//5
    assert row['purchase']==5*n and 0<=n<=2
    assert row['inherited_rp']==40*n
    assert row['inherited_slots']==(3*n if c['market']=='cheap_used' else 0)
    if c['market']=='fresh_only':assert not n
    rebuilt={pid:{'slots':v['slots'],'burn_by_did':{},'weights':{str(cap):'0' for cap in (0,1,3,5)}} for pid,v in row['vectors'].items()}
    for pid,did,burn,rp in row['support_history']:
        assert burn>0 and rp>=p['parameters']['min_did_rp']
        rank.add_signal(rebuilt[pid],did,burn,rp,p['parameters']['min_did_rp'])
    assert rebuilt==row['vectors']
    assert row['consumed_slots']==row['inherited_slots']+sum(v['slots'] for pid,v in rebuilt.items() if pid.startswith('attack_post_'))
    for policy in p['ranking_policies']:
        expected=rank.outcome(rebuilt,policy)
        assert row['outcomes'][policy['key']]==expected
        assert 0<=Q(expected['attacker'])<=3 and 0<=Q(expected['newcomer'])<=2
    assert row['outcomes']['burn']==row['outcomes']['weight_cap1']

def audit_and_collect(folder,p):
    m=p['manifest'];cs={c['id']:c for c in p['ranking_contexts']};strategies={s['key']:s for s in p['ranking_candidates']}
    cal=defaultdict(lambda: {'spent':0,'scores':defaultdict(Q),'seeds':set()});seen=set();worlds=defaultdict(set)
    def pairing(row):
        c=cs[row['context']];w=row['world']
        ordinary={pid:{k:v for k,v in v.items() if k!='slots'} for pid,v in row['vectors'].items() if pid.startswith('legit_post_')}
        assert max((b for v in ordinary.values() for b in v['burn_by_did'].values()),default=0)<=8
        worlds[c['wealth_family'],row['seed']].add((w['wealth_digest'],w['offered_support_digest'],digest(ordinary)))
        assert w['wealth_total']==1800
    for row in rows(folder/'ranking/calibration.jsonl'):
        key=(row['context'],row['strategy'],row['seed']);assert key not in seen;seen.add(key)
        assert row['seed'] in m['calibration_seeds'];check_rank_row(row,cs[row['context']],p);pairing(row)
        d=cal[row['context'],row['strategy']];d['spent']+=row['spent'];d['seeds'].add(row['seed'])
        for policy,values in row['outcomes'].items():d['scores'][policy]+=Q(values['attacker'])
    expected=set(itertools.product(cs,strategies,m['calibration_seeds']))
    assert seen==expected
    selection=verify_selection(folder);lookup={};selected_by_context=defaultdict(lambda:defaultdict(list))
    for choice in selection:
        c,policy,pool=choice['context'],choice['policy'],choice['pool']
        assert (c,policy,pool) not in lookup
        allowed=[s for s in strategies if pool=='expanded' or strategies[s]['kind']=='legacy']
        best=min(allowed,key=lambda s:(-cal[c,s]['scores'][policy],cal[c,s]['spent'],s))
        assert best==choice['strategy']
        lookup[c,policy,pool]=best;selected_by_context[c][best].append({'policy':policy,'pool':pool})
    assert len(lookup)==len(cs)*len(p['ranking_policies'])*2
    for c,policy in itertools.product(cs,[x['key'] for x in p['ranking_policies']]):
        assert cal[c,lookup[c,policy,'expanded']]['scores'][policy]>=cal[c,lookup[c,policy,'legacy']]['scores'][policy]
    grouped=defaultdict(list);logical=0;physical={};rank_records={}
    for phase in ('evaluation','confirmation'):
        seen=set();records={}
        for row in rows(folder/'ranking'/f'{phase}.jsonl'):
            c=row['context'];seed=row['seed'];key=(c,row['strategy'],seed)
            assert key not in seen;seen.add(key);assert seed in m[phase+'_seeds']
            check_rank_row(row,cs[c],p);pairing(row)
            assert Counter((x['pool'],x['policy']) for x in row['labels'])==Counter((x['pool'],x['policy']) for x in selected_by_context[c][row['strategy']])
            records[c,seed,row['strategy']]=row
            for label in row['labels']:
                policy=label['policy'];pool=label['pool'];assert lookup[c,policy,pool]==row['strategy']
                grouped[phase,c,policy,pool].append({'seed':seed,'attacker':float(Q(row['outcomes'][policy]['attacker'])),
                    'newcomer':float(Q(row['outcomes'][policy]['newcomer'])),'spent':row['spent'],'consumed_slots':row['consumed_slots'],
                    'inherited_rp':row['inherited_rp'],'slot_headroom':row['slot_headroom']})
                logical+=1
        assert seen=={(c,s,seed) for c,ss in selected_by_context.items() for s in ss for seed in m[phase+'_seeds']}
        physical[phase]=len(seen);rank_records[phase]=records
    assert all(len(s)==1 for s in worlds.values())
    # Fixed-action comparisons use the expanded burn-selected attack under every score.
    fixed=defaultdict(list)
    for phase,records in rank_records.items():
        for c,seed in itertools.product(cs,m[phase+'_seeds']):
            row=records[c,seed,lookup[c,'burn','expanded']]
            for policy in p['ranking_policies']:
                key=policy['key'];v=row['outcomes'][key]
                fixed[phase,c,key,'fixed_burn_attack'].append({'seed':seed,'attacker':float(Q(v['attacker'])),
                    'newcomer':float(Q(v['newcomer'])),'spent':row['spent']})
    lifecycle=defaultdict(list);hosting_groups=defaultdict(list);lifecycle_worlds=defaultdict(set);host_worlds=defaultdict(set)
    for family,groups in (('lifecycle',lifecycle),('hosting',hosting_groups)):
        context_map={c['id']:c for c in p[family+'_contexts']}
        for phase in ('evaluation','confirmation'):
            seen=set()
            for row in rows(folder/family/f'{phase}.jsonl'):
                c=context_map[row['context']];key=(c['id'],row['seed']);assert key not in seen;seen.add(key)
                assert row['seed'] in m[phase+'_seeds']
                if family=='lifecycle':
                    assert c['budget']==row['remaining']+row['burn']+row['fees']
                    assert row['spent']==row['burn']+row['fees']
                    assert row['permanent_units']==row['created']*c['slots']
                    assert len(row['trace'])==m['lifecycle']['horizon']
                    prior=0
                    for t in row['trace']:
                        assert t['permanent_units']==prior+c['slots']*t['admitted'];prior=t['permanent_units']
                        if not c['reset_comparator']:assert t['effective_admission_units']==t['permanent_units']
                    assert row['created']==sum(t['admitted'] for t in row['trace'])
                    lifecycle_worlds[row['seed']].add(row['offered_digest'])
                    group_row={k:row[k] for k in ('seed','created','permanent_units','effective_admission_units','spent')}
                else:
                    ts=row['trace'];assert len(ts)==m['hosting']['horizon']
                    assert Q(row['availability'])==Q(sum(t['available'] for t in ts),len(ts))
                    assert row['support_count']==sum(t['support'] for t in ts)
                    assert row['offline_income']==sum(t['platform_receipt'] for t in ts if not t['available'])
                    assert row['provider_revenue']==sum(t['platform_receipt'] for t in ts)
                    assert Q(row['provider_net'])==row['provider_revenue']-Q(row['provider_cost'])
                    assert sum(Q(x) for x in ts[-1]['provider_capital'].values())==2*Q(m['hosting']['initial_reserve'])+Q(row['provider_net'])
                    assert all(Q(x)>=0 for t in ts for x in t['provider_capital'].values())
                    assert Q(row['owner_operating_net'])==row['owner_income']-row['settings_fees']-Q(row['backup_cost'])-Q(row['copy_cost'])
                    assert Q(row['owner_fully_loaded_net'])==Q(row['owner_operating_net'])-row['owner_initialization']
                    host_worlds[row['seed']].add(row['latent_digest'])
                    group_row={k:float(Q(row[k])) for k in ('availability','offline_income','provider_net','owner_operating_net','owner_fully_loaded_net','switches')}
                    group_row['seed']=row['seed']
                groups[phase,c['id']].append(group_row)
            assert seen==set(itertools.product(context_map,m[phase+'_seeds']))
    assert all(len(x)==1 for x in lifecycle_worlds.values()) and all(len(x)==1 for x in host_worlds.values())
    return {'status':'passed','ranking_calibration_physical':len(expected),'ranking_holdout_physical':physical,
        'ranking_holdout_logical':logical,'sealed_choices':len(lookup),'lifecycle_runs':sum(map(len,lifecycle.values())),
        'hosting_runs':sum(map(len,hosting_groups.values())),
        'confirmation_seeds_now_inspected':True},grouped,fixed,lifecycle,hosting_groups,lookup

def make_interval(values,label,m):
    a=np.asarray(values,dtype=float);mean=float(a.mean())
    if np.all(a==a[0]):return {'mean':mean,'low':mean,'high':mean,'n':len(a)}
    seed=m['bootstrap_seed']+int(sha256(label.encode()).hexdigest()[:12],16)
    rng=np.random.default_rng(seed);indices=rng.integers(0,len(a),size=(m['bootstrap_repetitions'],len(a)))
    means=a[indices].mean(axis=1);low,high=np.quantile(means,[.025,.975])
    return {'mean':mean,'low':float(low),'high':float(high),'n':len(a)}

def summarize(groups,metrics,m):
    return [{'key':list(key),'metrics':{metric:make_interval([row[metric] for row in rs],f'{key}:{metric}',m) for metric in metrics}}
        for key,rs in sorted(groups.items())]

def contrast(groups,base,target,metrics,label,m):
    b={r['seed']:r for r in groups[base]};t={r['seed']:r for r in groups[target]};assert b.keys()==t.keys()
    return {'kind':label,'base':list(base),'target':list(target),
        'metrics':{metric:make_interval([t[s][metric]-b[s][metric] for s in sorted(b)],f'{label}:{base}:{target}:{metric}',m) for metric in metrics}}

def analyze(folder,output):
    started=time.perf_counter();p=read(ROOT/'provenance/launch_provenance.json');m=p['manifest']
    checks,ranking,fixed,lifecycle,host,selection=audit_and_collect(folder,p)
    print('All raw inventories, selections, budgets, histories and pairings audited.',flush=True)
    ranking_summaries=summarize(ranking,('attacker','newcomer','spent','consumed_slots','inherited_rp','slot_headroom'),m)
    resource_summaries=summarize(lifecycle,('created','permanent_units','effective_admission_units','spent'),m)
    host_summaries=summarize(host,('availability','offline_income','provider_net','owner_operating_net','owner_fully_loaded_net','switches'),m)
    contrasts=[]
    for phase,c,policy in itertools.product(('evaluation','confirmation'),p['ranking_contexts'],p['ranking_policies']):
        cid=c['id'];pk=policy['key']
        contrasts.append(contrast(ranking,(phase,cid,pk,'legacy'),(phase,cid,pk,'expanded'),('attacker','newcomer','spent'),'expanded_minus_legacy',m))
        if pk!='burn':
            contrasts.append(contrast(ranking,(phase,cid,'burn','expanded'),(phase,cid,pk,'expanded'),('attacker','newcomer','spent'),'reselected_policy_minus_burn',m))
            contrasts.append(contrast(fixed,(phase,cid,'burn','fixed_burn_attack'),(phase,cid,pk,'fixed_burn_attack'),('attacker','newcomer'),'fixed_actions_policy_minus_burn',m))
    context_lookup={(c['budget'],c['wealth_family'],c['market'],c['slot_mode']):c['id'] for c in p['ranking_contexts']}
    for c in p['ranking_contexts']:
        if c['slot_mode']!='chosen':continue
        base=context_lookup[c['budget'],c['wealth_family'],c['market'],'unit']
        for phase,policy in itertools.product(('evaluation','confirmation'),p['ranking_policies']):
            contrasts.append(contrast(ranking,(phase,base,policy['key'],'expanded'),(phase,c['id'],policy['key'],'expanded'),
                ('attacker','newcomer','spent'),'chosen_minus_unit',m))
    lifecycle_contrasts=[]
    llookup={(c['budget'],c['slots'],c['operation'],c['reset_comparator']):c['id'] for c in p['lifecycle_contexts']}
    for c in p['lifecycle_contexts']:
        if not c['reset_comparator']:continue
        base=llookup[c['budget'],c['slots'],c['operation'],False]
        for phase in ('evaluation','confirmation'):
            lifecycle_contrasts.append(contrast(lifecycle,(phase,base),(phase,c['id']),('created','permanent_units','spent'),'reset_minus_preserve',m))
    host_contrasts=[]
    def hkey(c,**changes):
        return tuple(v for k,v in {**c,**changes}.items() if k!='id')
    hlookup={hkey(c):c['id'] for c in p['hosting_contexts']}
    for c in p['hosting_contexts']:
        for label,change in [('backup_minus_no_backup',{'backup':False}),('responsive_minus_passive',{'response':0}),
                ('higher_share_minus_reference',{'share':'1/4'}),('doubled_cost_minus_reference',{'cost_multiplier':1}),('short_plan_minus_reference',{'planning':12})]:
            applicable={'backup_minus_no_backup':c['backup'],'responsive_minus_passive':c['response'] in (1,3),
                'higher_share_minus_reference':c['share']=='1/2','doubled_cost_minus_reference':c['cost_multiplier']==2,
                'short_plan_minus_reference':c['planning']==4}[label]
            if applicable and hkey(c,**change) in hlookup:
                base=hlookup[hkey(c,**change)]
                for phase in ('evaluation','confirmation'):
                    host_contrasts.append(contrast(host,(phase,base),(phase,c['id']),('availability','offline_income','provider_net','owner_fully_loaded_net'),label,m))
    result={'audit':checks,'ranking_summaries':ranking_summaries,'ranking_contrasts':contrasts,
        'lifecycle_summaries':resource_summaries,'lifecycle_contrasts':lifecycle_contrasts,
        'hosting_summaries':host_summaries,'hosting_contrasts':host_contrasts,
        'inference':'Separate 20-seed evaluation and 30-seed confirmation; whole-run paired 2000-resample percentile bootstrap; no multiplicity correction.'}
    expected=read(ROOT/'results/analysis.json')
    for key in ANALYSIS_KEYS:
        if result[key] != expected[key]:
            raise ValueError('Recomputed result differs from saved original: '+key)
    output.mkdir(parents=True,exist_ok=False)
    write_json(output/'analysis.json',result)
    render_figures(output,p,result)
    print('All six summary/contrast arrays exactly match the saved original analysis.',flush=True)
    return result['audit']

def render_figures(folder,p,a):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    rank_map={tuple(s['key']):s['metrics'] for s in a['ranking_summaries']}
    chosen=['burn','breadth','qual5','qual10','weight_cap3','mix_q5_c3','full_s1','slots']
    labels=['Burn','Breadth','Qual. 5','Qual. 10','RP cap 3','Support mix','Full mix','Slots']
    fig,axes=plt.subplots(2,2,figsize=(9,8),sharex=True,sharey=True,constrained_layout=True)
    for ax,(budget,wealth) in zip(axes.flat,itertools.product((80,160),('equal','heavy_tailed'))):
        c=next(c for c in p['ranking_contexts'] if c['budget']==budget and c['wealth_family']==wealth and c['market']=='fresh_only' and c['slot_mode']=='chosen')
        for metric,color,offset in (('attacker','#b64b40',-.17),('newcomer','#287da1',.17)):
            vs=[rank_map['confirmation',c['id'],policy,'expanded'][metric] for policy in chosen]
            xs=[i+offset for i in range(len(chosen))];means=[v['mean'] for v in vs]
            ax.bar(xs,means,width=.32,color=color,label='Expanded attack' if metric=='attacker' else 'Newcomers')
            ax.errorbar(xs,means,yerr=[[v['mean']-v['low'] for v in vs],[v['high']-v['mean'] for v in vs]],fmt='none',color='#333333',capsize=2,lw=.8)
        ax.scatter([i-.17 for i in range(len(chosen))],[rank_map['confirmation',c['id'],policy,'legacy']['attacker']['mean'] for policy in chosen],marker='x',color='#111111',s=23,label='Baseline attack')
        ax.set_title(f'Budget {budget}; {wealth.replace("_"," ")}');ax.set_ylim(0,3.1);ax.set_ylabel('Expected top-three positions')
        ax.set_xticks(range(len(labels)),labels,rotation=45,ha='right');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    axes[0,0].legend(frameon=False,fontsize=7)
    save_figure(fig,folder,'ranking_followup');plt.close(fig)
    ls={tuple(s['key']):s['metrics'] for s in a['lifecycle_summaries']}
    fig,axes=plt.subplots(2,3,figsize=(10,5.5),sharex=True,constrained_layout=True)
    for ax,(budget,op) in zip(axes.flat,itertools.product((80,160),p['manifest']['lifecycle']['operations'])):
        for reset,color in ((False,'#287da1'),(True,'#b64b40')):
            vs=[]
            for slots in (1,2,4):
                c=next(c for c in p['lifecycle_contexts'] if (c['budget'],c['operation'],c['slots'],c['reset_comparator'])==(budget,op,slots,reset))
                vs.append(ls['confirmation',c['id']]['created'])
            means=[v['mean'] for v in vs]
            ax.errorbar([1,2,4],means,yerr=[[v['mean']-v['low'] for v in vs],[v['high']-v['mean'] for v in vs]],marker='o',color=color,label='Reset comparator' if reset else 'Permanent')
        ax.set_title(f'{op.replace("_"," ")}; budget {budget}',fontsize=9);ax.set_xlabel('Slots per object');ax.set_ylabel('Created objects');ax.grid(alpha=.2)
    axes[0,0].legend(frameon=False,fontsize=7);save_figure(fig,folder,'lifecycle_followup');plt.close(fig)
    hm={tuple(s['key']):s['metrics'] for s in a['hosting_summaries']}
    fig,axes=plt.subplots(2,2,figsize=(9,6.5),sharex=True,constrained_layout=True)
    for i,mult in enumerate(('0','1')):
        for response,color in ((1,'#287da1'),(3,'#3c8d56'),(0,'#b64b40')):
            cs=[next(c for c in p['hosting_contexts'] if c['response']==response and c['probability']==prob and c['multiplier']==mult and c['backup'] and c['failure']=='none' and c['share']=='1/4' and c['cost_multiplier']==1 and c['planning']==12) for prob in ('1/10','3/10','7/10')]
            for j,metric in enumerate(('availability','provider_net')):
                vs=[hm['confirmation',c['id']][metric] for c in cs]
                axes[i,j].errorbar([.1,.3,.7],[v['mean'] for v in vs],yerr=[[v['mean']-v['low'] for v in vs],[v['high']-v['mean'] for v in vs]],marker='o',color=color,label=f'Respond after {response}' if response else 'Never respond',capsize=2)
                axes[i,j].set_title(f'Offline support multiplier {mult}');axes[i,j].grid(alpha=.2)
        axes[i,0].set_ylabel('Availability');axes[i,1].set_ylabel('Provider operating net')
    for ax in axes[-1]:ax.set_xlabel('Support probability per block')
    axes[0,0].legend(frameon=False,fontsize=7);save_figure(fig,folder,'hosting_followup');plt.close(fig)

def save_figure(fig,folder,name):
    fig.savefig(folder/(name+'.png'),dpi=180);fig.savefig(folder/(name+'.svg'))

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True,help='New directory for analysis and plots')
    args=parser.parse_args()
    if args.output.exists():
        parser.error('Output must not exist; original data and results are never overwritten.')
    verify_package()
    print(json.dumps(analyze(ROOT/'data',args.output),indent=2))

