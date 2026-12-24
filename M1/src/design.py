"""Fixed 2 x 2 routing study. Traces are generated before dispatch."""
import math, random
from collections import Counter
from datetime import timedelta, timezone
SHANGHAI=timezone(timedelta(hours=8))
CAPS=((4,12288),(8,24576))
WARM,MEASURE,DRAIN,FAMILIES=30,90,30,16
SCENARIOS=('poisson_fixed','poisson_mix','burst_mix')
CELLS={'M1':tuple((s,70) for s in SCENARIOS)}
TEST=('S','H','W','HW')
REPS={'M1':16}
TOTAL=192

def policies(stage):
    if stage!='M1':raise ValueError('unexpected stage')
    return TEST

def slots(lab):
    if lab not in ('A','B'):raise ValueError('bad host')
    return [dict(host=lab,stage='M1',slot=1,cap=8,limit=24576,mode='single',
                 cycles=TOTAL,split='test')]

def order(lab,stage):
    """Randomized four-period Williams designs, one per scenario and four repeats."""
    if lab not in ('A','B'):raise ValueError('bad host')
    root=139000000+int(lab=='B')*10000
    result=[]
    cells=CELLS[stage]
    rng=random.Random(root+5811)
    for rep in range(REPS[stage]):
        if rep%4==0:
            orders={}
            for cell in cells:
                group=list(policies(stage))
                rng.shuffle(group)
                seqs=[[group[(k+j)%4] for j in (0,1,3,2)] for k in range(4)]
                rng.shuffle(seqs)
                orders[cell]=seqs
        block=list(cells)
        rng.shuffle(block)
        for scenario,load in block:
            for pol in orders[scenario,load][rep%4]:
                result.append(dict(stage=stage,rep=rep,load=load,scenario=scenario,policy=pol,
                    seed=root+rep*100+load,trial=len(result),namespace=1600+len(result)))
    return result

def arrivals(spec,rate):
    """Times relative to origin in ns. Burst alternates Poisson intensities every 5s."""
    if not math.isfinite(rate) or not .1<=rate<=30:raise ValueError('unsupported rate')
    stop=WARM+MEASURE
    rng=random.Random(spec['seed']*100+1)
    if spec['scenario']=='regular':
        for i in range(math.ceil(stop*rate-1e-10)):
            yield int(i*1e9/rate)
        return
    burst=spec['scenario']=='burst_mix'
    for start in range(0,stop,5):
        lam=rate*((1.6 if (start//5+spec['rep'])%2==0 else .4) if burst else 1.)
        t=start+rng.expovariate(lam)
        while t<start+5:
            yield int(t*1e9)
            t+=rng.expovariate(lam)

def trace(spec,rate):
    seeds=spec['seed']*100
    sides=random.Random(seeds+2)
    lengths=random.Random(seeds+3)
    hot=sides.randrange(2)
    out=[]
    for i,dt in enumerate(arrivals(spec,rate)):
        if i and sides.random()>=(.85 if (i//32)%2==0 else .50):hot=1-hot
        family=2*sides.randrange(FAMILIES//2)+hot
        version=i//64
        size=lengths.choice((6144,7168,8192)) if spec['scenario'].endswith('_mix') else 8192
        out.append((dt,family,version,size))
    if not 0<len(out)<=5000:raise ValueError('trace size')
    return out

def selfcheck():
    seeds=set()
    for lab in ('A','B'):
        specs=order(lab,'M1')
        if len(specs)!=slots(lab)[0]['cycles'] or len({x['namespace'] for x in specs})!=TOTAL:
            raise ValueError('trial count or namespace collision')
        for rep in range(REPS['M1']):
            group=[x for x in specs if x['rep']==rep]
            seed={x['seed'] for x in group}
            if len(seed)!=1 or not seeds.isdisjoint(seed):raise ValueError('paired seed')
            seeds.update(seed)
        for scenario,load in CELLS['M1']:
            positions=Counter()
            neighbors=Counter()
            for rep in range(REPS['M1']):
                group=[x for x in specs if (x['scenario'],x['load'],x['rep'])==(scenario,load,rep)]
                names=[x['policy'] for x in group]
                if sorted(names)!=sorted(TEST) or group[-1]['trial']-group[0]['trial']!=3:
                    raise ValueError('unpaired schedule')
                positions.update(enumerate(names))
                neighbors.update(zip(names,names[1:]))
                t=trace(group[0],8*load/100)
                if len(t)<200 or t[-1][0]>=120000000000:raise ValueError('trace window')
            if (len(positions),len(neighbors))!=(16,12) or set(positions.values())!={4} or set(neighbors.values())!={4}:
                raise ValueError('unbalanced assignment')
    return True
