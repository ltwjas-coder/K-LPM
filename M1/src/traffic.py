"""Online requests with a complete, ordered record of what the router could observe."""
import math,random,threading,time
from concurrent.futures import ThreadPoolExecutor
from statistics import fmean
import design as d
import router,run
from router import require
CLOCK=time.monotonic_ns
MAXQ=64
OUT=16
SLO=2000.

def prefix(seed,namespace,f,v=0):
    # Distinct first token per trial/family. Only the final 1024 change across versions.
    assert 0<=namespace<=1791 and 0<=f<16
    root=[80000+namespace*16+f]+random.Random(seed*100+f).choices(range(15000,24000),k=2047)
    return root+[42000+v]+random.Random(seed*100000+1000*f+v).choices(range(24000,29000),k=1023)

def heat(urls,seed,namespace,equal=False):
    bank=[prefix(seed,namespace,f) for f in range(16)]
    def one(side):
        for j,x in enumerate(bank):
            n=3072 if equal or side==j%2 else 2048
            # A private terminator makes the reusable length explicit even with last-token truncation.
            r=run.send(urls[side],run.payload(x[:n]+[68000+side]))
            require(r['completion_tokens']==1 and r['n']==n+1,'heat failed')
    with ThreadPoolExecutor(2) as pool:list(pool.map(one,(0,1)))
    return bank

def body(bank,seed,i,f,n):
    suffix=[30000+i]+random.Random(seed*100000+i).choices(range(35000,41000),k=n-3073)
    return run.payload(bank+suffix,OUT)

def capacity(urls):
    seed=136099993
    bank=heat(urls,seed,315)
    start=CLOCK()+200000000
    deadline=start+30000000000
    def drive(i):
        j=i
        count=0
        while CLOCK()<deadline:
            x=body(bank[i],seed,j,i,8192)
            time.sleep(max(0,(start-CLOCK())/1e9))
            res=run.send(urls[i%2],x)
            require(res['n']==8192 and res['completion_tokens']==OUT,'capacity payload')
            if res['ended']<=deadline:count+=1
            j+=16
        return count
    with ThreadPoolExecutor(16) as pool:count=sum(pool.map(drive,range(16)))
    require(15<=count<=1000,'capacity outside supported range')
    return dict(completed=count,duration=30,rps=count/30,clients=16)

def benchmark(urls,spec,rate,profile,table):
    plan=d.trace(spec,rate)
    seed,ns=spec['seed'],spec['namespace']
    heat(urls,seed,ns)
    bank={(f,v):prefix(seed,ns,f,v) for f,v in sorted({(f,v) for _,f,v,n in plan})}
    bodies=[body(bank[f,v],seed,i,f,n) for i,(_,f,v,n) in enumerate(plan)]
    route=router.Online(profile,table,spec['policy'])
    lock=threading.Lock()
    done=[]
    rows=[]
    origin=CLOCK()+100000000
    stop=origin+(d.WARM+d.MEASURE)*10**9
    deadline=stop+d.DRAIN*10**9
    def send(i,s):
        try:
            r=run.send(urls[s],bodies[i])
            require(r['n']==plan[i][3] and r['completion_tokens']==OUT and type(r['hit'])==int,'response shape')
            result=dict(status='ok' if r['ended']<=deadline else 'late',hit=r['hit'],tokens=r['completion_tokens'],
                        initial=r['first_tokens'],start=r['start'],first=r['first'],end=r['ended'])
        except Exception as e:
            result=dict(status='error',error=str(e)[:150])
        with lock:
            rows[i].update(result,published=CLOCK())
            done.append(i)
    def consume():
        for a in done:route.finish(a,rows[a]['status']=='ok')
        done.clear()
    with ThreadPoolExecutor(MAXQ) as pool:
        for i,(delta,f,v,n) in enumerate(plan):
            if run.CANCEL:raise InterruptedError('cancel')
            due=origin+delta
            while True:
                left=(due-CLOCK())/1e9
                if left<=0:break
                time.sleep(left)
            with lock:
                cut=CLOCK()
                row=dict(i=i,family=f,version=v,size=n,due=due,cut=cut,status='drop',feedback=done.copy())
                rows.append(row)
                consume()
                if len(route.pending)>=MAXQ:continue
                row.update(route.decide(i,f,v,n))
                row['decision_ns']=CLOCK()-cut
            pool.submit(send,i,row['side'])
        while CLOCK()<deadline:
            with lock:
                if len(route.pending)==len(done):break
            time.sleep(.01)
    if CLOCK()<stop:time.sleep(max(0.,(stop-CLOCK())/1e9))
    return dict(spec=spec,rate=rate,origin=origin,warm=d.WARM,measure=d.MEASURE,drain=d.DRAIN,
                rows=rows,tail=done.copy())

def quantile(a,p):
    return sorted(a)[max(0,math.ceil(p*len(a))-1)] if a else None

def summarize(log):
    """One timed trial. Replay with validate() before formal analysis."""
    origin=log['origin']
    a=origin+10**9*d.WARM
    b=a+10**9*d.MEASURE
    rows=log['rows']
    plan=[r for r in rows if a<=r['due']<b]
    require(plan,'empty measurement window')
    ok=[r for r in plan if r['status']=='ok']
    tt=[(r['first']-r['due'])/1e6 for r in ok]
    done=[r for r in rows if r['status']=='ok' and a<=r['end']<b]
    routed=[r for r in plan if r['status']!='drop']
    def avg(seq):
        vals=list(seq)
        return fmean(vals) if vals else None
    def err(r,key):return abs(r['hit']-r[key][r['side']])
    def busy(r,s):return r['q'][s]>r['q'][1-s]
    capped=[min((r['first']-r['due'])/1e6,SLO) if r['status']=='ok' else SLO for r in plan]
    return dict(**log['spec'],offered_rps=log['rate'],offered=len(plan),completed=len(ok),
        errors=sum(r['status']=='error' for r in plan),late=sum(r['status']=='late' for r in plan),
        drops=sum(r['status']=='drop' for r in plan),failed_fraction=1-len(ok)/len(plan),
        rps=len(done)/d.MEASURE,slo_fraction=sum(x<=SLO for x in tt)/len(plan),
        mean_ms=avg(tt),p50_ms=quantile(tt,.5),p95_ms=quantile(tt,.95),p99_ms=quantile(tt,.99),
        capped_ms=avg(capped),e2e_ms=avg((r['end']-r['due'])/1e6 for r in ok),
        mean_miss=avg(r['size']-r['hit'] for r in ok),
        hit_ratio=sum(r['hit'] for r in ok)/sum(r['size'] for r in ok) if ok else None,
        dispatch_lag_p95_ms=quantile([(r['start']-r['due'])/1e6 for r in ok],.95),
        decision_us=avg(r['decision_ns']/1000 for r in routed),
        cache_mae=avg(err(r,'hits') for r in ok),static_mae=avg(err(r,'static') for r in ok),
        dynamic_mae=avg(err(r,'dynamic') for r in ok),mean_hit=avg(r['hit'] for r in ok),
        predicted_equal_fraction=avg(r['hits'][0]==r['hits'][1] for r in routed),
        busy_fraction=avg(busy(r,r['side']) for r in routed),candidate_busy=avg(busy(r,r['candidate']) for r in routed),
        guard_fraction=avg(r['guard'] for r in routed),shortest_agreement=avg(r['side']==r['shortest'] for r in routed),
        away_fraction=avg(r['side']!=r['family']%2 for r in routed),avg_length=avg(r['size'] for r in plan),
        unequal=sum(r['q'][0]!=r['q'][1] for r in routed),
        chose_long=sum(busy(r,r['side']) for r in routed),
        guard_would_choose_long=sum(busy(r,r['baseline']) for r in routed),
        tie_vs_rotate=sum(r['q'][0]==r['q'][1] and r['side']!=r['i']%2 for r in routed),
        idle=sum(r['q']==[0,0] for r in routed),
        equal_busy=sum(r['q'][0]==r['q'][1]>0 for r in routed),
        idle_diff=sum(r['q']==[0,0] and r['hits'][0]!=r['hits'][1] for r in routed),
        idle_low=sum(r['q']==[0,0] and r['hits'][r['side']]<r['hits'][1-r['side']] for r in routed),
        tie_overrides=sum(r['q'][0]==r['q'][1] and r['side']!=r['baseline'] for r in routed),
        busy_costly=sum(r['q'][0]==r['q'][1]>0 and r['simple'][r['side']]>r['simple'][1-r['side']] for r in routed),
        residual_misses=sum(r['hit']<r['predicted'] for r in ok),
        routed=len(routed),window_done=len(done),planned_rps=len(plan)/d.MEASURE,
        warm_failures=sum(r['status']!='ok' for r in rows if r['due']<a))

def validate(log,spec,rate,profile,table):
    require(log['spec']==spec and log['rate']==rate and
            (log['warm'],log['measure'],log['drain'])==(d.WARM,d.MEASURE,d.DRAIN),'trial identity')
    origin=log['origin']
    deadline=origin+10**9*(d.WARM+d.MEASURE+d.DRAIN)
    plan=d.trace(spec,rate)
    rows=log['rows']
    require(type(origin)==int and origin>0 and len(rows)==len(plan),'trace length')
    route=router.Online(profile,table,spec['policy'])
    last_publish=0
    last_cut=0
    def register(indices,now):
        nonlocal last_publish
        for j in indices:
            require(type(j)==int and j in route.pending,'impossible completion')
            prior=rows[j]
            require(last_cut<=prior['published']<=now and prior['published']>=last_publish,'feedback order')
            last_publish=prior['published']
            route.finish(j,prior['status']=='ok')
    for i,(r,(dt,f,v,n)) in enumerate(zip(rows,plan)):
        cut=r['cut']
        require((r['i'],r['family'],r['version'],r['size'])==(i,f,v,n) and abs(r['due']-(origin+dt))<=1
             and last_cut<=cut and r['due']<=cut,'dispatch schedule')
        register(r['feedback'],cut)
        status=r['status']
        if len(route.pending)>=MAXQ:
            require(status=='drop' and 'side' not in r,'missing drop')
            last_cut=cut
            continue
        expected=route.decide(i,f,v,n)
        require(all(r[k]==a for k,a in expected.items()),'decision replay mismatch')
        require(status in ('ok','error','late') and r['decision_ns']>=0,'bad outcome')
        last_cut=cut+r['decision_ns']
        require(r['published']>=last_cut,'publication clock')
        if status!='error':
            require(type(r['hit'])==int and 0<=r['hit']<=n and r['tokens']==OUT and
                    1<=r['initial']<=OUT and last_cut<=r['start']<r['first']<=r['end']<=r['published']
                    and ((status=='ok')==(r['end']<=deadline)),'invalid response or stamps')
        else:require(bool(r['error']),'missing error')
    register(log['tail'],float('inf'))
    require(not route.pending,'unrecorded callbacks')
    return summarize(log)

