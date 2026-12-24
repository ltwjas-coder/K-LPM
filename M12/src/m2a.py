"""M2A. Separate solo calibration and a 2x2x2x2 randomized crossover."""
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from m2online import wait_until,body,now
from router import require
import run,traffic,m2design

def warm(urls,spec):
    # Identical 3072-token prefix at both replicas. Distinct families for all three jobs.
    bank=[traffic.prefix(spec['seed'],spec['namespace'],j) for j in range(3)]
    def heat(side):
        for x in bank:
            a=run.send(urls[side],run.payload(x+[68000+side]))
            require(a['n']==3073 and a['completion_tokens']==1,'M2A warmup')
    with ThreadPoolExecutor(2) as pool:list(pool.map(heat,(0,1)))

def request(url,data,due,side,i):
    wait_until(due)
    r=run.send(url,data)
    require(r['completion_tokens']==16 and type(r['hit'])==int,'M2A response')
    return dict(r,due=due,side=side,i=i)

def derive(samples):
    require(len(samples)==8,'solo sample count')
    for j,x in enumerate(samples):
        require(x['side']==j%2 and x['n']==(8192 if j%4<2 else 6144)
                and x['due']<=x['start']<x['first']<=x['ended'] and x['completion_tokens']==16,'solo')
    t=median(x['first']-x['start'] for x in samples if x['n']==8192)
    e=min(median(x['ended']-x['start'] for x in samples if x['n']==sz) for sz in (6144,8192))
    require(1e6<t<=e*2 and e<20e9,'implausible calibration')
    after=int(min(20e6,.08*e))
    return [int(.20*min(t,e)),int(min(1.05*t,.84*e))],after

def calibrate(urls,lab):
    rows=[]
    for k in range(8):
        if run.CANCEL:raise InterruptedError()
        sp=dict(seed=m2design.root(lab,'M2A')+8000+k,namespace=1930+k)
        warm(urls,sp)
        data=body(sp,0,0,0,8192 if k%4<2 else 6144)
        rows.append(request(urls[k%2],data,now(),k%2,0))
    gaps,after=derive(rows)
    return dict(samples=rows,gaps=gaps,after=after)

def segment(urls,sp,cal):
    warm(urls,sp)
    long=sp['long_side']
    sides=[long,1-long,long if sp['target_long'] else 1-long]
    bodies=[body(sp,j,j,0,n) for j,n in enumerate((8192,6144,8192))]
    gap=cal['gaps'][sp['gap']]
    start=now()+50000000
    deadlines=[start+gap*(1-sp['long_first']),start+gap*sp['long_first'],start+gap+cal['after']]
    with ThreadPoolExecutor(3) as pool:
        jobs=[pool.submit(request,urls[s],bodies[i],deadlines[i],s,i) for i,s in enumerate(sides)]
        data=[f.result() for f in jobs]
    return dict(spec=sp,rows=data)
