"""M1. Paired 2x2 routing effects on fixed hosts, conditional on calibration."""
import csv
import math
import random
from collections import defaultdict
from pathlib import Path
from statistics import fmean, median

SCENES = ('poisson_fixed', 'poisson_mix', 'burst_mix')
LABEL = dict(zip(SCENES, ('泊松定长', '泊松变长', '突发变长')))
POLICIES = ('S','H','W','HW')
REPS = 16
METRICS = ('mean_ms', 'p99_ms', 'rps', 'slo_fraction')
OPTIONAL = ('p50_ms', 'p95_ms', 'failed_fraction', 'decision_us', 'busy_fraction',
            'guard_fraction', 'shortest_agreement', 'cache_mae', 'dispatch_lag_p95_ms',
            'mean_hit', 'planned_rps', 'warm_failures','hit_ratio','mean_miss','e2e_ms','capped_ms')
DRAWS, SEED, LEVEL = 16000, 1392026, .975
def _need(ok, msg):
    if not ok:
        raise ValueError(msg)


def _index(rows):
    by = defaultdict(dict)
    seeds = {}
    for r in rows:
        h, i, sc = key = r['host'], r['rep'], r['scenario']
        p = r['policy']
        _need(r['stage'] == 'M1' and r['load'] == 70 and p in POLICIES and p not in by[key],
              f'Invalid or duplicate trial {key} {p}')
        _need(0 < r['completed'] <= r['offered'], 'Empty or inconsistent trial')
        for m in METRICS:
            _need(math.isfinite(r[m]) and r[m] >= 0, f'Invalid metric {m} in {key}')
        _need(r['slo_fraction'] <= 1, 'Invalid SLO fraction')
        if 'failed_fraction' in r:
            _need(abs(r['failed_fraction']-(1-r['completed']/r['offered'])) < 1e-9,
                  'Failure count mismatch')
        _need(seeds.setdefault((h,i), r['seed']) == r['seed'], f'Seed mismatch in block {key}')
        by[key][p] = r
    _need(set(by) == {(h, i, sc) for h in 'AB' for i in range(REPS) for sc in SCENES},
          'Incomplete or unexpected host x repeat x scenario')
    _need(len(set(seeds.values())) == 2*REPS, 'Shared seeds between distinct blocks')
    for key, block in by.items():
        _need(set(block) == set(POLICIES), f'Incomplete policy set {key}')
        _need(len({r['offered'] for r in block.values()}) == 1, f'Mismatched traces {key}')
    return by


def _cells(by):
    for host in ('AB','A','B'):
        for sc in ('equal_mix', *SCENES):
            scenes = SCENES if sc == 'equal_mix' else (sc,)
            blocks = {(h, i): [by[h,i,s] for s in scenes] for h in host for i in range(REPS)}
            yield dict(stage='M1', host=host, load=70, scenario=sc), blocks


def _summary(meta, blocks, p):
    sample = [b[p] for stack in blocks.values() for b in stack]
    n = sum(r['offered'] for r in sample)
    ok = sum(r['completed'] for r in sample)
    fields = {m: fmean(r[m] for r in sample) if all(r.get(m) is not None for r in sample)
              else None for m in METRICS + OPTIONAL}
    return dict(**meta, policy=p, blocks=len(blocks), rounds=len(sample),
                offered=n, completed=ok, failed=n-ok, **fields)


def _interval(values):
    # Common resampling indices across both primary contrasts. Re-sample intact
    # host x repetition blocks, with all three matched scenes inside each block.
    rng = random.Random(SEED)
    n = REPS
    a, b = ([values[h, i] for i in range(n)] for h in 'AB')
    draws = sorted((sum(rng.choices(a, k=n)) + sum(rng.choices(b, k=n))) / (2*n)
                   for _ in range(DRAWS))
    cut = round(DRAWS*(1-LEVEL)/2)
    return draws[cut-1], draws[-cut]


PRIMARY = {("S","H"),("H","HW")}
COMPARISONS = (("S","H"),("H","HW"),("S","W"),("W","HW"),("S","HW"),("interaction",""))
FIELDS = ('mean_ms','p99_ms','mean_hit','mean_miss','hit_ratio','rps','slo_fraction',
          'failed_fraction','decision_us','capped_ms','e2e_ms')


def contrasts(rows):
    """Contrasts always subtract the right arm from the left, also for token counts."""
    by=_index(rows)
    summaries, comparisons, paired=[],[],[]
    for meta,blocks in _cells(by):
        summaries.extend(_summary(meta,blocks,p) for p in POLICIES)
        for field in FIELDS:
            data={key:{p:fmean(scene[p][field] for scene in group) for p in POLICIES}
                  for key,group in blocks.items()}
            for left,right in COMPARISONS:
                main=(meta['host']=='AB' and meta['scenario']=='equal_mix'
                      and field=='mean_ms' and (left,right) in PRIMARY)
                delta={}
                for key,x in data.items():
                    diff=x[left]-x[right] if right else (x['S']-x['H'])-(x['W']-x['HW'])
                    delta[key]=diff
                    if meta['host']=='AB':
                        paired.append(dict(stage='M1',host=key[0],rep=key[1],scenario=meta['scenario'],
                            seed=blocks[key][0]['S']['seed'],load=70,left=left,right=right,metric=field,
                            primary=main,left_value=x.get(left),right_value=x.get(right),estimate=diff))
                lo,hi=_interval(delta) if main else (None,None)
                direction=('right_faster' if lo>0 else 'right_slower' if hi<0 else 'unresolved') if main else ''
                comparisons.append(dict(**meta,left=left,right=right,metric=field,primary=main,
                    blocks=len(blocks),estimate=fmean(delta.values()),median=median(delta.values()),
                    positive_blocks=sum(d>0 for d in delta.values()),low=lo,high=hi,
                    level=LEVEL if main else None,draws=DRAWS if main else None,
                    seed=SEED if main else None,direction=direction))
    _need(sum(x['primary'] for x in comparisons)==2,'two primary comparisons required')
    return summaries, comparisons, paired


def save(dest,name,rows):
    with (Path(dest)/name).open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def analyze(rows,dest):
    summary,comp,pairs=contrasts(rows)
    save(dest,'summary.csv',summary)
    save(dest,'contrasts.csv',comp)
    save(dest,'paired.csv',pairs)
    pooled={r['policy']:r for r in summary if r['host']=='AB' and r['scenario']=='equal_mix'}
    notes=['','双机结果。S 为序号轮换，H 用当前请求成本，W 用在途成本，HW 同时用两项。',
           '四组在途数不等时均选短。均值与 P99 从计划到达算至首词元，仅含成功请求，先分轮再等权。',
           '失败一律计入 2 秒 SLO 的分母。吞吐按窗口内完成事件计。命中为每个成功请求的实际平均命中量。']
    for p,x in pooled.items():
        notes.append(f"{p}　均值 {x['mean_ms']:.3f} ms，P99 {x['p99_ms']:.3f} ms，"
                     f"命中 {x['mean_hit']:.2f} token，吞吐 {x['rps']:.3f} 次/秒，"
                     f"SLO {x['slo_fraction']:.4%}，失败 {x['failed']}/{x['offered']}。")
    notes+=['','实际命中变化按新策略减原策略计算，正值表示多命中，仅作描述。']
    for p,q in (('S','H'),('H','HW'),('S','HW')):
        delta=pooled[q]['mean_hit']-pooled[p]['mean_hit']
        frac=100*(pooled[q]['hit_ratio']-pooled[p]['hit_ratio'])
        notes.append(f"{q} − {p}　{delta:+.2f} token/请求，输入命中比例变化 {frac:+.3f} 个百分点。")
    notes+=['','预设主比较。左减右，正值表示右侧平均 TTFT 更短。每个块内三个场景等权。',
            '两台各 16 个独立种子。主机内配对重抽整块 16,000 次，两项 Bonferroni 校正，双侧区间 97.5%。']
    labels={'right_faster':'支持右侧更快','right_slower':'支持右侧更慢','unresolved':'方向尚不确定'}
    for x in comp:
        if x['primary']:
            notes.append(f"{x['left']} − {x['right']}　{x['estimate']:+.3f} ms，区间 "
                         f"[{x['low']:+.3f}, {x['high']:+.3f}] ms，"
                         f"正差 {x['positive_blocks']}/{x['blocks']} 块。{labels[x['direction']]}。")
    if sum(x['failed'] for x in pooled.values()) or any(r['warm_failures'] for r in rows):
        notes.append('存在失败。上述比较仅描述成功样本，检查预热、错误和 2 秒截断等待，勿单独宣称系统受益。')
        for p,x in pooled.items():
            notes.append(f"{p}　预热失败 {sum(r['warm_failures'] for r in rows if r['policy']==p)} 次，"
                         f"2 秒截断等待 {x['capped_ms']:.3f} ms，计分失败按 2 秒计。")
    notes+=['','以下是描述性差值，不能当作额外主检验。正值表示前者耗时更长。']
    for sc in ('equal_mix',*SCENES):
        vals={(x['left'],x['right']):x['estimate'] for x in comp if
              x['host']=='AB' and x['scenario']==sc and x['metric']=='mean_ms'}
        notes.append(f"{LABEL.get(sc,'三场景等权')}　"+'，'.join(
            f"{a+'−'+b if b else '交互'} {vals[a,b]:+.3f}" for a,b in COMPARISONS)+' ms。')
    notes+=['交互为 (S−H)−(W−HW)。正值表示不计在途成本时，加入当前请求成本的平均节省更大。',
            'H、W 的效果以完整策略比较。平均命中、P99、交互和分组结果均只作诊断。',
            'W 沿用历史派发时的命中估计，未扣执行进度。状态诊断不能识别单次改派的因果代价。']
    return notes



