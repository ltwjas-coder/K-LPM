"""Frozen 1.30 filter and 1.33 history proxy. State changes only on registered completions."""
import hashlib,json,zipfile
from collections import deque
from math import isfinite
import design as d

MODEL_SHA='dafd1a2d1b4721f4d617f6b75028d95df9eeebcbacf37213206904a3444c230f'
STRATA=tuple((h,c) for h in 'AB' for c,_ in d.CAPS)

def require(ok,msg):
    if not ok:raise ValueError(msg)

def interp(grid,x):
    xs=sorted(map(int,grid))
    if str(x) in grid:return grid[str(x)]
    for lo,hi in zip(xs,xs[1:]):
        if lo<x<hi:return grid[str(lo)]+(x-lo)*(grid[str(hi)]-grid[str(lo)])/(hi-lo)
    raise ValueError('Outside calibration grid')

def cell(host,cap,hit,history):
    return f"{host}.{cap}.{hit}."+('avg' if history is None else str(history))

def frozen(launcher):
    if launcher:
        with zipfile.ZipFile(launcher) as z:b=z.read('frozen129.json')
    else:
        from pathlib import Path
        b=Path(__file__).with_name('frozen129.json').read_bytes()
    require(hashlib.sha256(b).hexdigest()==MODEL_SHA,'frozen parameter digest')
    model=json.loads(b)
    profiles={(p['host'],p['cap']):p for p in model['profiles']}
    require(not model['synthetic'] and set(profiles)==set(STRATA) and len(model['table'])==24
            and model['training_pairs']==34644 and model['prior_target_count']==71860,'model identity')
    return profiles,model['table'],model['target_sha256_by_node']


class History:
    def __init__(self):
        self.last=None
        self.changes=deque(maxlen=16)
        self.w=.5
    def observe(self,hot):
        if hot is None:
            self.__init__()
            return
        require(hot in (0,1),'hot observation')
        if self.last is not None:
            stay=int(self.last==hot)
            self.changes.append(stay)
            a=self.w*(.85 if stay else .15)
            self.w=1/32+(30/32)*a/(a+.50*(1-self.w))
        self.last=hot

def estimate(profile,table,hist,physical,hit,base_ms,w):
    def cost(side):
        return table[cell(profile['host'],profile['cap'],hit,side)]['offset_ms']
    a=cost(None)
    b=a if hist.last is None else cost(int(hist.last==physical))
    return base_ms+(1-w)*a+w*b


def initial(family,version,side):
    return 3072 if version==0 and side==family%2 else 2048

class Online:
    """Request-local projection. Never query a server or inspect an unsent suffix."""
    def __init__(self,profile,table,policy):
        require(policy in d.TEST,'policy')
        self.profile=profile
        self.table=table
        self.policy=policy
        self.pending={}
        self.hist=History()
        self.seen={}
        self.serial=0

    def finish(self,i,success):
        side,f,version,cost=self.pending.pop(i)
        if success:
            self.serial+=1
            self.seen[f,version,side]=self.serial
            self.hist.observe(f%2)

    def decide(self,i,f,version,size):
        pol=self.policy
        w=self.hist.w
        sta=[initial(f,version,j) for j in range(2)]
        last_seen=[self.seen.get((f,version,j),0) for j in range(2)]
        dyn=[3072 if last_seen[j] else sta[j] for j in range(2)]
        hits=dyn
        # Re-use the frozen target curve at equivalent uncached-token count.
        own=[interp(self.profile['target_ms'],8192-size+k) for k in hits]
        n=[0,0]
        work=[0.,0.]
        for side,_,_,cost in self.pending.values():
            n[side]+=1
            work[side]+=cost
        work=[v/self.profile['cap'] for v in work]
        scores=[estimate(self.profile,self.table,self.hist,j,hits[j],own[j]+work[j],w) for j in range(2)]
        shortest=min((0,1),key=lambda j:(n[j],j!=i%2))
        candidate=min((0,1),key=lambda j:(scores[j],j!=i%2))
        other=1-candidate
        advantage=own[other]-own[candidate]
        penalty=max(0.,work[candidate]-work[other])
        would_reject=(n[candidate]>n[other] and advantage<=penalty)
        baseline=other if would_reject else candidate
        idle=n[0]==n[1]==0
        tied=n[0]==n[1]
        simple=[own[j]+work[j] for j in (0,1)]
        # Repeatable, common tie break on exact ties. Do not use future completions.
        bycost=min((0,1),key=lambda j:(simple[j],j!=i%2))
        byhit=min((0,1),key=lambda j:(-hits[j],j!=i%2))
        # History and old protected decisions above are recorded for comparability only.
        # The H switch concerns this arrival. Every arm records own[side] for later work.
        byown=min((0,1),key=lambda j:(own[j],j!=i%2))
        bywork=min((0,1),key=lambda j:(work[j],j!=i%2))
        reject=False
        if not tied:
            side,why=shortest,'shortest'
        elif idle:
            side,why=(byhit,'cached_prefix') if pol in ('H','HW') else (i%2,'rotation')
        else:
            side,why={'S':(i%2,'rotation'), 'H':(byown,'own'),
                      'W':(bywork,'pending'), 'HW':(bycost,'own_plus_pending')}[pol]
        require(i not in self.pending,'duplicate decision')
        self.pending[i]=(side,f,version,own[side])
        return dict(q=n,work=work,static=sta,dynamic=dyn,hits=hits,predicted=hits[side],
                    version_seen=last_seen,serial=self.serial,last=self.hist.last,weight=w,
                    own=own,scores=scores,candidate=candidate,side=side,guard=reject,
                    baseline=baseline,simple=simple,byhit=byhit,bycost=bycost,reason=why,
                    byown=byown,bywork=bywork,
                    advantage_ms=advantage,penalty_ms=penalty,shortest=shortest)

