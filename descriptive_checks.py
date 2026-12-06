"""Reproduce the chapter descriptive statistics from saved observations."""

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
import json
from pathlib import Path

from verify import ROOT, read, verify_package


def rows(path):
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def average(values):
    values = list(values)
    return sum(values, Fraction()) / len(values)


def decimal_string(value):
    with localcontext() as ctx:
        ctx.prec = 28
        return str(Decimal(value.numerator) / Decimal(value.denominator))


def display(value):
    return str(Decimal(decimal_string(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def compute():
    launch = read(ROOT / 'provenance/launch_provenance.json')
    analysis = read(ROOT / 'results/analysis.json')
    expected_seeds = set(launch['manifest']['confirmation_seeds'])
    lc = {c['id']: c for c in launch['lifecycle_contexts']}
    life = defaultdict(list)
    for row in rows(ROOT / 'data/lifecycle/confirmation.jsonl'):
        c = lc[row['context']]
        require(row['spent'] + row['remaining'] == c['budget'], 'Lifecycle budget mismatch')
        require(row['spent'] == row['burn'] + row['fees'], 'Lifecycle expenditure mismatch')
        life[c['id']].append(row)
    for cid, group in life.items():
        require(len(group) == len(expected_seeds) and {r['seed'] for r in group} == expected_seeds,
                'Lifecycle cohort mismatch: ' + cid)
    require(set(life) == set(lc), 'Lifecycle context inventory mismatch')

    costs = []
    for c in launch['lifecycle_contexts']:
        if c['budget'] != 160 or c['slots'] != 1:
            continue
        group = life[c['id']]
        require(all(r['created'] > 0 for r in group), 'Undefined cost per creation')
        # Calculate each run's ratio first; do not divide cohort mean costs by mean counts.
        cost = average(Fraction(r['spent'], r['created']) for r in group)
        costs.append({
            'context': c, 'n': len(group),
            'means_exact': {k: str(average(Fraction(r[k]) for r in group))
                            for k in ('created', 'spent', 'remaining', 'burn', 'fees')},
            'cost_per_creation_exact': str(cost),
            'cost_per_creation_decimal': decimal_string(cost),
            'display_cost_per_creation': display(cost),
        })

    capacity = []
    slope = Fraction(launch['parameters']['post_capacity_per_rp'])
    for c in launch['lifecycle_contexts']:
        if c['reset_comparator']:
            continue
        group = life[c['id']]
        capacities = [int(Fraction(t['current_rp']) * slope) for r in group for t in r['trace']]
        maximum = max(capacities)
        bound = maximum // c['slots']
        require(maximum == 4, 'Unexpected capacity under the retained funding schedule')
        require(all(r['created'] <= bound for r in group), 'Permanent creation bound exceeded')
        capacity.append({'context': c, 'n': len(group), 'maximum_current_slot_capacity': maximum,
                         'creation_bound': bound, 'observed_created': sorted({r['created'] for r in group})})

    hc = {c['id']: c for c in launch['hosting_contexts']}
    host = defaultdict(list)
    for row in rows(ROOT / 'data/hosting/confirmation.jsonl'):
        require(Fraction(row['availability']) == Fraction(sum(t['available'] for t in row['trace']), len(row['trace'])),
                'Hosting availability mismatch')
        host[row['context']].append(row)
    require(set(host) == set(hc), 'Hosting context inventory mismatch')
    for cid, group in host.items():
        require(len(group) == len(expected_seeds) and {r['seed'] for r in group} == expected_seeds,
                'Hosting cohort mismatch: ' + cid)

    def reference(c):
        return c['share'] == '1/4' and c['cost_multiplier'] == 1 and c['planning'] == 12

    def host_summary(c):
        values = [Fraction(r['availability']) for r in host[c['id']]]
        return {'context': c, 'n': len(values), 'mean_availability_exact': str(average(values)),
                'observed_availability_exact': sorted({str(v) for v in values})}

    low_demand = [host_summary(c) for c in launch['hosting_contexts']
                  if reference(c) and c['probability'] == '1/10' and c['backup'] and c['failure'] == 'none']
    require(len(low_demand) == 6, 'Low-demand inventory mismatch')
    for s in low_demand:
        c = s['context']
        exception = c['multiplier'] == '1' and c['response'] == 3
        expected_mean = Fraction(11, 36) if exception else Fraction()
        expected_values = ['5/16', '5/24'] if exception else ['0']
        require(s['mean_availability_exact'] == str(expected_mean)
                and s['observed_availability_exact'] == expected_values, 'Low-demand statement mismatch')

    table5 = [host_summary(c) for c in launch['hosting_contexts']
              if reference(c) and c['probability'] == '7/10' and c['multiplier'] == '1'
              and c['backup'] and c['failure'] == 'none']
    require(len(table5) == 3, 'Table 5 inventory mismatch')
    for s in table5:
        expected = {1: '47/48', 3: '5/16', 0: '0'}[s['context']['response']]
        require(s['observed_availability_exact'] == [expected], 'Table 5 repeated fractions mismatch')

    ranking_context = next(c for c in launch['ranking_contexts']
                           if (c['budget'], c['wealth_family'], c['market'], c['slot_mode'])
                           == (160, 'equal', 'fresh_only', 'chosen'))
    policies = ['burn', 'breadth', 'qual5', 'qual10', 'weight_cap3', 'mix_q5_c3', 'full_s1', 'slots']
    rank = {tuple(s['key']): s['metrics'] for s in analysis['ranking_summaries']}
    table3 = [{'policy': policy,
               'baseline_attacker': rank['confirmation', ranking_context['id'], policy, 'legacy']['attacker'],
               'expanded_attacker': rank['confirmation', ranking_context['id'], policy, 'expanded']['attacker'],
               'expanded_newcomer': rank['confirmation', ranking_context['id'], policy, 'expanded']['newcomer']}
              for policy in policies]
    require(min(table3, key=lambda r: r['expanded_attacker']['mean'])['policy'] == 'breadth',
            'Reported plain-breadth comparison mismatch')
    return {
        'scope': 'Descriptive statistics for the chapter; calculated from saved observations.',
        'experiments_rerun': False,
        'lifecycle_cost_definition': 'Mean across runs of (spent / created); fixed funding schedule; not an optimized attack price.',
        'lifecycle_costs': costs, 'permanent_capacity_checks': capacity,
        'low_demand_hosting': low_demand, 'table5_repeated_availability': table5,
        'table3_context': ranking_context, 'table3': table3,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Optional new JSON file; existing files are never overwritten')
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error('Output file must not already exist')
    verify_package()
    actual = compute()
    require(actual == read(ROOT / 'results/descriptive_checks.json'), 'Recomputed descriptive statistics differ from saved checks')
    if args.output:
        with args.output.open('x', encoding='utf-8') as stream:
            json.dump(actual, stream, indent=2)
            stream.write('\n')
    print(json.dumps({'status': 'passed', 'lifecycle_display_costs': [s['display_cost_per_creation'] for s in actual['lifecycle_costs']],
                      'low_demand_conditions': len(actual['low_demand_hosting']),
                      'table5_conditions': len(actual['table5_repeated_availability']),
                      'experiments_rerun': False}, indent=2))
