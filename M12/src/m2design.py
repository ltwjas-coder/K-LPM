"""M2 fixed assignments. Stage names remain separate from original M1."""
import itertools,random
from collections import Counter
from router import require
import design as d
ARMS=('parity','fair','older','work')
NREP=16
LENGTH={'M2A':128,'M2B':12*NREP,'M2C':32}
M1HASH='548326faf9709bf454564daa8790ffed61d73dcb99704e8f5aab2e5e4325cf4c'

def root(lab,stage):
    require(lab in ('A','B') and stage in LENGTH,'stage identity')
    return 140100000+100000*list(LENGTH).index(stage)+10000*(lab=='B')

def schedule(lab):
    items=[]
    for stage,first in zip(LENGTH,(1800,1960,2160)):
        base=root(lab,stage)
        rng=random.Random(base+9001)
        plan=[]
        def add(rep,seed,**args):
            i=len(plan)
            plan.append(dict(host=lab,stage=stage,trial=i,namespace=first+i,rep=rep,seed=seed,**args))
        for rep in range(NREP if stage=='M2B' else 8):
            seed=base+100*rep+70
            if stage=='M2A':
                blocks=list(itertools.product(range(2),repeat=4))
                rng.shuffle(blocks)
                for early,gap,side,target in blocks:
                    add(rep,seed,long_first=early,gap=gap,long_side=side,target_long=target)
            if stage=='M2B':
                if not rep%4:
                    orders={}
                    for scene in d.SCENARIOS:
                        labels=list(ARMS);rng.shuffle(labels)
                        seq=[[labels[(i+j)%4] for j in (0,1,3,2)] for i in range(4)]
                        rng.shuffle(seq)
                        orders[scene]=seq
                scenes=list(d.SCENARIOS);rng.shuffle(scenes)
                for scene in scenes:
                    for arm in orders[scene][rep%4]:
                        add(rep,seed,scenario=scene,load=70,policy=arm)
            if stage=='M2C':
                pairs=list(enumerate(itertools.product(('poisson_fixed','burst_mix'),('age','both'))))
                rng.shuffle(pairs)
                for k,(scene,gate) in pairs:
                    add(rep,seed+k,scenario=scene,load=70,policy='once',gate=gate)
        require(len(plan)==LENGTH[stage],'stage length')
        items.extend(plan)
    return items

def coins(spec,n):
    # Counter-independent stream, never consumed according to the outcome.
    if spec['stage']=='M2B':
        rng=random.Random(2**57+spec['seed']*4+list(d.SCENARIOS).index(spec['scenario']))
        return [rng.randrange(2) for _ in range(n)]
    return None

def coin_at_entry(spec):
    return random.Random((1<<59)+spec['seed']).getrandbits(1)

def selfcheck():
    seeds=set()
    for lab in 'AB':
        plan=schedule(lab)
        require(plan==schedule(lab) and len({p['namespace'] for p in plan})==len(plan),'order')
        require(all(1800<=p['namespace']<=2191 for p in plan),'prefix range')
        A,B,C=([p for p in plan if p['stage']==stage] for stage in LENGTH)
        for chunk in (A,B,C):
            here=set(p['seed'] for p in chunk)
            require(seeds.isdisjoint(here),'seed collision')
            seeds.update(here)
        require(len({p['seed'] for p in C})==32 and
                len({(p['rep'],p['scenario'],p['gate']) for p in C})==32,'pilot matrix')
        require(len({(p['rep'],p['long_first'],p['gap'],p['long_side'],p['target_long']) for p in A})==128,'segments')
        for sc in d.SCENARIOS:
            x=[p for p in B if p['scenario']==sc]
            for j in range(0,len(x),16):
                arms=[p['policy'] for p in x[j:j+16]]
                require(len(set((p,k%4) for k,p in enumerate(arms)))==16,'periods')
                require(len(set((arms[k],arms[k+1]) for k in range(16) if k%4!=3))==12,'order carry')
            for j in range(0,len(x),4):
                q=x[j:j+4]
                require(len({p['seed'] for p in q})==1 and set(p['policy'] for p in q)==set(ARMS),'pair')
                require(all(d.trace(p,5.6)==d.trace(q[0],5.6) for p in q[1:]),'arrival pairing')
