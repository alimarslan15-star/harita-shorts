import json,re,os,difflib
CAP=[[('This man *tried*', 'This man tried'), ('to buy', 'to buy'), ('*every single* ticket', 'every single ticket'), ('in the lottery.', 'in the lottery.')], [('All *7 million* of them.', 'All seven million of them.'), ('And it was', 'And it was'), ('completely *legal.*', 'completely legal.')], [('Here is', 'Here is'), ('*the trick.*', 'the trick.'), ('Every ticket costs', 'Every ticket costs'), ('*$1.*', 'one dollar.'), ('But the jackpot is', 'But the jackpot is'), ('*$27 million.*', 'twenty seven million.')], [('So buy *them all,*', 'So buy them all,'), ('and you', 'and you'), ('*cannot* lose.', 'cannot lose.'), ('*Right?*', 'Right?')], [('But he has only', 'But he has only'), ('*3 days.*', 'three days.'), ('So an *army*', 'So an army'), ('of couriers rushes', 'of couriers rushes'), ('from store to store.', 'from store to store.')], [('Stacks of tickets', 'Stacks of tickets'), ('*pile up.*', 'pile up.'), ('Thousands.', 'Thousands.'), ('Then, *millions!*', 'Then, millions!')], [('Then, *disaster.*', 'Then, disaster.'), ('One chain of stores', 'One chain of stores'), ('*gives up.*', 'gives up.'), ('And the clock', 'And the clock'), ('*runs out.*', 'runs out.')], [('More than', 'More than'), ('*half a million* tickets', 'half a million tickets'), ('are *missing.*', 'are missing.'), ('And any one of them', 'And any one of them'), ('could be', 'could be'), ('the *winner.*', 'the winner.')], [('The numbers *come up.*', 'The numbers come up.'), ('Did he have', 'Did he have'), ('the *winner?*', 'the winner?'), ('*Yes! He did!*', 'Yes! He did!')], [('The lottery', 'The lottery'), ('*fought back.*', 'fought back.'), ('But it was *legal,*', 'But it was legal,'), ('so they', 'so they'), ('had to *pay.*', 'had to pay.'), ('Then, they', 'Then, they'), ('changed *the rules.*', 'changed the rules.')], [('His name was', 'His name was'), ('*Stefan Mandel,*', 'Stefan Mandel,'), ('a *math whiz*', 'a math whiz'), ('from Romania.', 'from Romania.'), ('And it was', 'And it was'), ('not even', 'not even'), ('his *first jackpot.*', 'his first jackpot.')], [('Would you', 'Would you'), ('*risk it?*', 'risk it?'), ('*Yes* or *no?*', 'Yes or no?'), ('Like, *comment,*', 'Like, comment,'), ('and *follow!*', 'and follow!')]]
N=lambda s:[x for x in re.sub(r"[^a-z0-9 ]","",s.lower().replace("-"," ")).split()]
def load(path='voice.json'):
    """voice.json: [{start,dur,words:[[s,e,w]]}] ; falls back to an estimate"""
    V=json.load(open(path)) if os.path.exists(path) else None
    beats=[];t=.15
    for b,c in enumerate(CAP):
        toks=[w for _,sp in c for w in N(sp)]
        if V:
            t0,d,ws=V[b]['start'],V[b]['dur'],V[b]['words'];h=[]
            for s,e,w in ws:
                p=N(w) or [];h+=[(s+(e-s)*i/len(p),s+(e-s)*(i+1)/len(p),q) for i,q in enumerate(p)]
            T=[None]*len(toks)
            for m in difflib.SequenceMatcher(None,toks,[q[2] for q in h],autojunk=False).get_matching_blocks():
                for k in range(m.size):T[m.a+k]=[t0+h[m.b+k][0],t0+h[m.b+k][1]]
            i=0
            while i<len(T):
                if T[i] is None:
                    j=i
                    while j<len(T) and T[j] is None:j+=1
                    a=T[i-1][1] if i else t0+.03;z=T[j][0] if j<len(T) else t0+d-.05
                    for k in range(i,j):T[k]=[a+(z-a)*(k-i)/(j-i),a+(z-a)*(k-i+1)/(j-i)]
                    i=j
                else:i+=1
        else:
            t0=t;ln=[len(w)*.055+.10 for w in toks];T=[];q=t0
            for l in ln:T.append([q,q+l]);q+=l
            d=q-t0;t=q+.35
        beats.append(dict(start=t0,end=t0+d,toks=toks,T=T))
    caps=[]
    for b,c in enumerate(CAP):
        i=0
        for disp,sp in c:
            n=len(N(sp));caps.append([beats[b]['T'][i][0],beats[b]['T'][i+n-1][1],disp]);i+=n
    for a,b in zip(caps,caps[1:]):a[1]=b[0] if b[0]-a[1]<.6 else a[1]+.35
    caps[-1][1]+=1
    return beats,caps
