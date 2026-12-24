"""Read local 1.37 logs, retaining warm-up state. Only scored, nonempty ties enter the table."""
import csv, hashlib, json, sys, zipfile, gzip
from collections import Counter, defaultdict
from pathlib import Path

HOME=Path(__file__).resolve().parent
SHA={'A':'12c6865bfd6918f8d6606fb4b5fb4aa1fc58f5c459b6005a02272937d424024b',
     'B':'078cf64696ea48e00958be2f1d0beacf9b63db658a00b6f19aa2a146de51cf4c'}
SCENES=('poisson_fixed','poisson_mix','burst_mix')
POLICIES=('shortest','split','guard_bayes')
def check(b,msg):
    if not b:raise ValueError(msg)

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as fp:
        for b in iter(lambda:fp.read(1024**2),b''):h.update(b)
    return h.hexdigest()

def save(name,rows):
    rows=list(rows)
    with (HOME/name).open('w',encoding='utf-8-sig',newline='') as fp:
        out=csv.DictWriter(fp,fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)

def read_trial(lab,g,out):
    s=g['spec']
    meta=dict(stage=s['stage'],host=lab,load=s['load'],policy=s['policy'],scene=s['scenario'],rep=s['rep'],seed=s['seed'])
    check('synthetic' not in g and (g['warm'],g['measure'])==(30,90),'trial window')
    qstate=[{},{}]
    hist=set()
    prev=last=0
    cnt=Counter(dict.fromkeys('scored unequal idle q1 deep deep_pdiff deep_same_pdiff veto progress boundary waiting_for_publish'.split(),0))
    for i,r in enumerate(g['rows']):
        cut=r['cut']
        check(r['status']=='ok' and r['i']==i and max(prev,r['due'])<=cut<=r['start']<r['first']<=r['end']<=r['published'],'timestamp')
        for j in r['feedback']:
            a=g['rows'][j]
            check(j<i and max(prev,last)<=a['published']<=cut,'callback')
            qstate[a['side']].pop(j)
            hist.add((a['family'],a['version'],a['side']))
            last=a['published']
        b=r['side']
        q=r['q']
        check([len(x) for x in qstate]==q,'pending')
        v=r['version']; f=r['family']
        check([3072 if ((v==0 and j==f%2) or (f,v,j) in hist) else 2048 for j in range(2)]==r['hits'],'directory')
        work=[0.,0.]
        for j,group in enumerate(qstate):
            for a in group.values():work[j]+=a['own'][j]
        check([x/8 for x in work]==r['work'],'work')
        check(all(a['published']>=cut for group in qstate for a in group.values()),'missed completion')
        check(r['shortest']==(i%2 if q[0]==q[1] else int(q[0]>q[1])),'S')
        if s['policy']=='shortest':check(b==r['shortest'],'shortest')
        t=r['due']-g['origin']
        if 30*10**9<=t<120*10**9:
            cnt['scored']+=1
            if q[0]!=q[1]:cnt['unequal']+=1
            elif q[0]==0:cnt['idle']+=1
            else:
                n=q[0]
                cnt['q1' if n==1 else 'deep']+=1
                data=dict(**meta,i=i,cut=cut,sec=t/1e9,side=b,n=n,size=r['size'],hit=r['hit'],
                          ttft=(r['first']-r['due'])/1e6,lag=(r['start']-r['due'])/1e6,
                          parity=i%2,wside=min((0,1),key=lambda j:(r['work'][j],j!=i%2)),hw=r['bycost'])
                for j,group in enumerate(qstate):
                    a=list(group.values())
                    ages=[cut-y['cut'] for y in a]
                    ends=[max(0,y['end']-cut) for y in a]
                    first=[y['first']-cut for y in a]
                    cnt['boundary']+=first.count(0)
                    cnt['waiting_for_publish']+=sum(y['end']<=cut for y in a)
                    # All outcomes of the old cohort are historical labels only, never inputs to a rule.
                    values=dict(h=r['hits'][j],w=r['work'][j],age=sum(ages)/n/1e6,old=max(ages)/1e6,
                                young=min(ages)/1e6,p=sum(d>=0 for d in first),
                                p10=sum(d>=-10000000 for d in first),p50=sum(d>=-50000000 for d in first),
                                next=min(ends)/1e6,clear=max(ends)/1e6,mean=sum(ends)/n/1e6,
                                pub=(min(y['published'] for y in a)-cut)/1e6,
                                recent100=sum(d<100000000 for d in ages),recent200=sum(d<200000000 for d in ages),
                                recent400=sum(d<400000000 for d in ages),recent800=sum(d<800000000 for d in ages),
                                recent1600=sum(d<1600000000 for d in ages),
                                nominal=sum(cut-y['cut']<1e6*y['own'][j] for y in a),
                                pre=max(0,max(first))/1e6,overlap=int(r['first']<max(y['end'] for y in a)))
                    data.update({k+str(j):v for k,v in values.items()})
                if n>1 and data['p0']!=data['p1']:
                    cnt['deep_pdiff']+=1
                    small=int(data['p1']<data['p0'])
                    if r['hits'][0]==r['hits'][1]:
                        cnt['deep_same_pdiff']+=1
                        cnt['progress']+=small!=i%2
                    elif r['hits'][small]<r['hits'][1-small]:
                        cnt['veto']+=small==i%2
                if out[1] is None:
                    out[1]=csv.DictWriter(out[0],fieldnames=list(data))
                    out[1].writeheader()
                out[1].writerow(data)
        qstate[b][i]=r
        prev=cut
    for j in g['tail']:
        a=g['rows'][j]
        check(a['published']>=max(last,prev),'tail')
        qstate[a['side']].pop(j)
        last=a['published']
    check(not any(qstate),'unfinished')
    check(cnt['scored']==cnt['idle']+cnt['q1']+cnt['deep']+cnt['unequal'],'decomposition')
    return dict(**meta,**cnt)

def main(root):
    trials=[]
    with gzip.open(HOME/'ties137.csv.gz','wt',encoding='utf8',newline='',compresslevel=3) as fp:
        out=[fp,None]
        for lab in 'AB':
            path,=root.glob(f'tie137_{lab}_*_summary.zip')
            check(digest(path)==SHA[lab],'wrong source')
            with zipfile.ZipFile(path) as z:
                state=json.loads(z.read('state.json'))
                check((state['node'],state['experiment'],state['state'],state['errors'])==(lab,'1.37','COMPLETED',[]),'state')
                for k in (1,2,3):
                    slot=f'slot0{k}/'
                    info=json.loads(z.read(slot+'result.json'))
                    blocks=(144,180,138)[k-1]
                    check(info['state']=='OK' and info['stage']==1370+k and
                          info['blocks']==info['strict_blocks']==blocks,'slot')
                    groups=defaultdict(list)
                    with z.open(slot+'raw/ledger.jsonl') as stream:
                        for line in stream:
                            g=json.loads(line)
                            row=read_trial(lab,g,out)
                            check(row['stage']==1370+k and row['scene'] in SCENES and
                                  row['load'] in ((55,80) if k==3 else (70,)),'group')
                            groups[row['scene'],row['rep'],row['load'],row['seed']].append(row)
                            trials.append(row)
                    policies=POLICIES+('rotate','idle_only','busy_only') if k==1 else POLICIES
                    check(len(groups)*len(policies)==blocks,'coverage')
                    for rows in groups.values():
                        check(sorted(r['policy'] for r in rows)==sorted(policies) and
                              len({r['scored'] for r in rows})==1,'policy grouping')
                    print(lab,k,len(groups),'complete groups',flush=True)
    check(len(trials)==924 and sum(r['scored'] for r in trials)==470841,'official counts')
    base=[r for r in trials if r['stage']==1372 and r['policy']=='shortest']
    check([sum(r[x] for r in base) for x in ('scored','q1','veto','progress')]==[62388,5710,914,1383],'A0 reference')
    save('trials.csv',trials)
    print('PASS 924 trials, 470841 scored. 1.37B shortest:')
    print({k:sum(r[k] for r in base) for k in list(base[0])[7:]})

if __name__=='__main__':main(Path(sys.argv[1]) if len(sys.argv)>1 else Path('D:/klpm-results'))
