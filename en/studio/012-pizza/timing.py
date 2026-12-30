import json,re,os,difflib
CAP=[[('Get *this tattoo,*', 'Get this tattoo,'), ('and eat *free pizza*', 'and eat free pizza'), ('for', 'for'), ('*100 years.*', 'one hundred years.')], [('It sounds', 'It sounds'), ('like *a scam.*', 'like a scam.'), ('But the offer', 'But the offer'), ('was *real.*', 'was real.')], [('A big pizza chain', 'A big pizza chain'), ('in Russia made', 'in Russia made'), ('*a deal.*', 'a deal.'), ('Put *our logo*', 'Put our logo'), ('on your body,', 'on your body,'), ('and *post a photo.*', 'and post a photo.')], [('*The prize?*', 'The prize?'), ('*100* free pizzas', 'One hundred free pizzas'), ('a year.', 'a year.'), ('For *100 years.*', 'For one hundred years.'), ('That is', 'That is'), ('*10,000 pizzas!*', 'ten thousand pizzas!')], [('The plan was', 'The plan was'), ('to run it for', 'to run it for'), ('*two months.*', 'two months.'), ('It lasted', 'It lasted'), ('*five days.*', 'five days.')], [('Because the photos', 'Because the photos'), ('would *not stop* coming.', 'would not stop coming.'), ('*Arms.*', 'Arms.'), ('*Legs.*', 'Legs.'), ('Even *thumbs!*', 'Even thumbs!')], [('So the company', 'So the company'), ('*panicked.*', 'panicked.'), ('Only the first *350*', 'Only the first three hundred fifty'), ('people would get', 'people would get'), ('the pizza.', 'the pizza.')], [('Already in', 'Already in'), ('the *tattoo chair?*', 'the tattoo chair?'), ('*Hurry!*', 'Hurry!'), ('Send your photo', 'Send your photo'), ('before *noon!*', 'before noon!')], [('But some people', 'But some people'), ('were *too late.*', 'were too late.'), ('Now they have', 'Now they have'), ('the *tattoo,*', 'the tattoo,'), ('and *no pizza.*', 'and no pizza.')], [('And *the winners?*', 'And the winners?'), ('Together,', 'Together,'), ('they can eat', 'they can eat'), ('*3.5 million*', 'three and a half million'), ('pizzas.', 'pizzas.')], [('Would *you* do it?', 'Would you do it?'), ('*Yes* or *no?*', 'Yes or no?'), ('*Save* this,', 'Save this,'), ('comment,', 'comment,'), ('and *follow!*', 'and follow!')]]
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
