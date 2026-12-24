"""M2B and M2C. All actions are replayable without future timing information."""
import time,random,threading
from concurrent.futures import ThreadPoolExecutor
import design as d, traffic,router,run,evt,m2design as m
from router import require
now=time.monotonic_ns

def body(spec,i,f,v,n,tag=True):
    seed=spec['seed']
    ids=traffic.prefix(seed,spec['namespace'],f,v)
    ids+=[30000+i]+random.Random(seed*100000+i).choices(range(35000,41000),k=n-3073)
    if tag:ids[-3:]=[31008,50000+spec['namespace'],12000+i]
    return run.payload(ids,16)

def wait_until(t):
    while True:
        left=t-now()
        if left<=0:return
        time.sleep(left/1e9)

class State:
    def __init__(self,spec,n,profile,table):
        self.spec=spec
        self.base=router.Online(profile,table,'S')
        self.random=m.coins(spec,n)
        self.starts={}
        self.seen=set()
        self.cursor=0
        self.target=None
        self.bad=False
    def consume(self,events,end,cut):
        require(self.cursor<=end<=len(events),'event snapshot')
        while self.cursor<end:
            seq,i,side,kind,stamp,pub,ok=events[self.cursor]
            require(seq==self.cursor and i in self.starts and
                    self.base.pending[i][0]==side and self.starts[i]<=stamp<=pub<=cut,'event order')
            if kind=='first':
                require(i not in self.seen and ok is None,'first lifecycle')
                self.seen.add(i)
            else:
                require(kind=='done' and type(ok)==bool and (not ok or i in self.seen),'completion lifecycle')
                self.seen.discard(i)
                self.starts.pop(i)
                self.base.finish(i,ok)
            self.cursor+=1
    def choose(self,i,f,v,n,cut,scored,broken):
        self.bad=self.bad or broken
        p=[0,0];age=[0,0]
        for k,(s,*_) in self.base.pending.items():
            p[s]+=k not in self.seen
            age[s]+=cut-self.starts[k]
        a=self.base.decide(i,f,v,n)
        q=a['q'];h=a['hits'];w=a['work']
        s=a['side']
        gate='base'
        eligible=False
        if self.bad:gate='fallback'
        elif self.spec['stage']=='M2B':
            if q==[1,1] and h[0]==h[1]:
                eligible=True
                gate=self.spec['policy']
                if gate=='fair':s=self.random[i]
                if gate=='older' and age[0]!=age[1]:s=int(age[1]>age[0])
                if gate=='work':s=a['bywork']
        elif scored and 4<=q[0]==q[1]<=6 and h[0]==h[1] and p[0]!=p[1]:
            low=int(p[1]<p[0]);other=1-low
            if age[low]<age[other] and (self.spec['gate']=='age' or w[low]-w[other]>1e-6):
                eligible=True
                if self.target is None:
                    self.target=i
                    # Independent trial coin is consulted only after the qualifying snapshot.
                    gate='low' if m.coin_at_entry(self.spec) else 'high'
                    s=low if gate=='low' else other
        self.starts[i]=cut
        self.base.pending[i]=(s,f,v,a['own'][s])
        return dict(side=s,q=q,p=p,age_sum=age,hits=h,work=w,own=a['own'],base=a['shortest'],
                    gate=gate,eligible=eligible,predicted=h[s])

def benchmark(urls,spec,rate,profile,table):
    plan=d.trace(spec,rate)
    traffic.heat(urls,spec['seed'],spec['namespace'])
    bodies=[body(spec,i,f,v,n,spec['stage']=='M2C') for i,(_,f,v,n) in enumerate(plan)]
    state=State(spec,len(plan),profile,table)
    bus=evt.Journal()
    rows=[]
    origin=now()+100000000
    stop=origin+(d.WARM+d.MEASURE)*10**9
    deadline=stop+d.DRAIN*10**9
    def send(i,s):
        try:
            res=run.send(urls[s],bodies[i],bus.mark(i))
            require(res['n']==plan[i][3] and res['completion_tokens']==16 and type(res['hit'])==int,'bad reply')
            rows[i].update(status='ok' if res['ended']<=deadline else 'late',start=res['start'],
                first=res['first'],end=res['ended'],tokens=16,initial=res['first_tokens'],hit=res['hit'])
        except Exception as e:
            rows[i].update(status='error',error=str(e)[:160])
        finally:
            bus.publish(i,'done',now(),rows[i]['status']=='ok')
    with ThreadPoolExecutor(traffic.MAXQ) as pool:
        for i,(dt,f,v,n) in enumerate(plan):
            if run.CANCEL:raise InterruptedError('cancelled')
            due=origin+dt
            wait_until(due)
            with bus.lock:
                cut=now()
                snap=len(bus.events)
                state.consume(bus.events,snap,cut)
                row=dict(i=i,due=due,cut=cut,family=f,version=v,size=n,snapshot=snap,
                         status='drop',broken=bool(bus.errors))
                rows.append(row)
                if len(state.starts)>=traffic.MAXQ:continue
                row.update(state.choose(i,f,v,n,cut,dt>=d.WARM*10**9,row['broken']))
                bus.register(i,row['side'])
                row['decision_ns']=now()-cut
            pool.submit(send,i,row['side'])
    wait_until(stop)
    require(not bus.live,'lost events')
    return dict(spec=spec,rate=rate,origin=origin,rows=rows,events=bus.events,errors=bus.errors,target=state.target)
