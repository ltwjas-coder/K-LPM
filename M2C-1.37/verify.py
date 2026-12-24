"""Check 1.37B denominators and pilot triggers independently of the other scripts."""
import csv,json,zipfile,sys,re
from pathlib import Path
from collections import Counter,defaultdict
from statistics import fmean
here=Path(__file__).resolve().parent
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path('D:/klpm-results')
def table(file):
    with (here/(file+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def single(name,**keys):
    row,=[r for r in table(name) if all(r[k]==str(v) for k,v in keys.items())]
    return row

def require(ok):
    if not ok:raise ValueError('Check failed')

def run():
    cells=defaultdict(lambda:[[],[]]); counts=Counter()
    for host in 'AB':
        path,=root.glob('tie137_'+host+'_*_summary.zip')
        with zipfile.ZipFile(path) as z,z.open('slot02/raw/ledger.jsonl') as stream:
            for line in stream:
                t=json.loads(line)
                if t['spec']['policy']!='shortest':continue
                counts['trials']+=1
                active={};seen=set()
                for a in t['rows']:
                    i=a['i'];now=a['cut'];sel=a['side']
                    for j in a['feedback']:active.pop(j)
                    if t['origin']+30000000000<=a['due']<t['origin']+120000000000:
                        counts['scored']+=1
                        n,m=a['q']
                        if n==m and n>=2 and a['hits'][0]==a['hits'][1]:
                            left,right=([r for r in active.values() if r['side']==s] for s in (0,1))
                            require(len(left)==len(right)==n)
                            p=[sum(r['first']>=now for r in q) for q in (left,right)]
                            if p[0]!=p[1]:
                                lo=p.index(min(p))
                                counts['states']+=1
                                counts['earliest']+=min(active.values(),key=lambda r:r['end'])['side']==lo
                                counts['overlap']+=any(r['end']>a['first'] and r['side']==sel for r in active.values())
                                cells[host,t['spec']['seed'],t['spec']['scenario'],n,a['size'],a['hits'][0],min(p),max(p)][int(sel!=lo)].append((a['first']-a['due'])*1e-6)
                                older=int(sum(r['cut'] for r in right)<sum(r['cut'] for r in left))
                                if older!=lo and 4<=n<=6:
                                    for test in ('age','both'):
                                        if test=='both' and not a['work'][lo]>a['work'][older]+1e-6:continue
                                        counts[test]+=1
                                        if test not in seen:
                                            counts[test+'_first']+=1
                                            counts[test+'_chosen']+=sel==lo
                                            seen.add(test)
                    active[i]=a
    ref=single('race',phase='B70',policy='shortest',subset='same')
    require(counts['states']==int(ref['states'])==5370 and counts['earliest']==int(ref['next_P'])==4180)
    require(counts['overlap']==int(ref['before_last'])==5084 and counts['scored']==62388)
    for test in ('age','both'):
        r=single('opportunities',phase='B70',host='AB',scene='all',oppose=test,depth='4-6',lag_ms=0)
        require([counts[test+k] for k in ('','_first','_chosen')]==[int(r[k]) for k in ('opportunities','by90','P_low_selected')])
    feats=[(len(a)+len(b),1/(1/len(a)+1/len(b)),fmean(b)-fmean(a)) for a,b in cells.values() if a and b]
    ans=sum(w*d for _,w,d in feats)/sum(w for _,w,d in feats)
    main=single('matched_ttft',phase='B70',policy='shortest',contrast='same',scope='trial')
    require(len(feats)==int(main['cells'])==245 and sum(i for i,w,d in feats)==626)
    require(abs(ans-float(main['delta_ms']))<1e-8)
    require(sum(int(r['scored']) for r in table('trials'))==470841)
    for phase,expected in [('A70',.36),('C55',.37),('C80',2.52)]:
        mae=[float(single('prediction',test=phase,model=model,subset='P_different')['mae']) for model in ('unordered','p')]
        require(round(mae[0]-mae[1],2)==expected)
    for f in here.glob('*.md'):
        for link in re.findall(r'\]\(([^)]+)\)',f.read_text(encoding='utf8')):require((here/link).is_file())
    print('PASS',dict(counts),'matched delta',ans)
if __name__=='__main__': run()
