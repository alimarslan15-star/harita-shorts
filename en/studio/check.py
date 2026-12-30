"""Checks an episode against the channel rules before it is rendered. Exit code 1 = do not ship."""
import json,sys,numpy as np
from render import *
R=json.load(open('rules.json'));bad=[];ok=[]
def rule(n,c,info=''):(ok if c else bad).append(f"{n}: {info}")
lo,hi=dict(story=(42,56),number=(32,43))[R['type']];rule('duration',lo<=END<=hi,f'{END:.1f}s, {R["type"]} {lo}-{hi}')
n=sum(len(x['toks']) for x in B);rule('words',n<=(165 if R['type']=='story' else 132),str(n))
rule('beats',(9<=len(B)<=14) if R['type']=='story' else (6<=len(B)<=10),str(len(B)))
rule('first word',B[0]['start']<=.12,f"{B[0]['start']:.2f}s")
rule('hook lines',all(len(x)<=20 for x in R['hook']) and not any('?' in x for x in R['hook']),str(R['hook']))
early=[w for w in R['answer_words'] if any(w in x['toks'] for x in B[:2])];rule('answer not in the first two beats',not early,str(early))
a=B[R['answer_beat']-1]['start']/END;rule('answer position',.38<=a<=.68,f'{a:.0%}')
rule('title/description hide the answer',not any(w in (R['title']+R['description']).lower() for w in R['answer_words']))
cl=B[-1]['end']-B[-1]['start'];rule('closing length',cl<=4.6,f'{cl:.1f}s');rule('call to action rotates',R['cta'] not in R['last_ctas'][-1:],R['cta'])
rule('caption size',all(len(c[2].replace('*',''))<=23 for c in CAPS),max((c[2] for c in CAPS),key=len))
st=[(b-a.a) for a,b in zip(SC,[s.a for s in SC[1:]]+[END])];rule('scene length',max(st)<=8.5,f'longest {max(st):.1f}s')
s,c=surf(.25);prev=None;run_=best=0;at=0;L=[]
for k in range(int(END*4)):
    t=k/4;frame(c,t);im=arr(s)[:350,:270,:3].astype(np.int16).copy();L.append(im)
    if prev is not None:
        d=(np.abs(im-prev).max(2)>40).mean();run_=run_+.25 if d<.012 else 0
        if run_>best:best,at=run_,t
    prev=im
rule('no still picture over 1.5s',best<=1.5,f'longest {best:.2f}s near {at:.1f}s')
f=L[0];col=((f.max(2)-f.min(2))>40).mean();rule('first frame is coloured',col>.6,f'{col:.0%}')
frame(c,END-1e-3);z=arr(s)[:350,:270,:3].astype(np.int16);d=(np.abs(z-L[0]).max(2)>60).mean();rule('ends on the opening frame',d<.10,f'{d:.1%} differs')
off={x[0] for x in LINT if x[1]-x[2]/2<24 or x[1]+x[2]/2>1056}-set(R.get('may_leave_frame',[]));rule('text inside the frame',not off,str(off))
print('\n'.join('ok   '+x for x in ok));print('\n'.join('FAIL '+x for x in bad));sys.exit(bool(bad))
