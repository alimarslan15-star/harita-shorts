import json,re,os,difflib
CAP=[[('This man traded', 'This man traded'), ('*one paperclip*', 'one paperclip'), ('for *a house.*', 'for a house.')], [('*No money.*', 'No money.'), ('No tricks.', 'No tricks.'), ('Just', 'Just'), ('*14 trades.*', 'fourteen trades.')], [('First, the *paperclip*', 'First, the paperclip'), ('became *a pen.*', 'became a pen.'), ('A pen shaped', 'A pen shaped'), ('like *a fish!*', 'like a fish!')], [('The pen became', 'The pen became'), ('*a doorknob.*', 'a doorknob.'), ('And the doorknob', 'And the doorknob'), ('became', 'became'), ('*a camping stove.*', 'a camping stove.')], [('Then it got *serious.*', 'Then it got serious.'), ('The stove became', 'The stove became'), ('*a generator.*', 'a generator.'), ('And the generator', 'And the generator'), ('became *a party.*', 'became a party.')], [('The party became', 'The party became'), ('*a snowmobile.*', 'a snowmobile.'), ('The snowmobile', 'The snowmobile'), ('became *a trip.*', 'became a trip.'), ('And the trip', 'And the trip'), ('became *a truck!*', 'became a truck!')], [('The truck became', 'The truck became'), ('*a record deal.*', 'a record deal.'), ('And the record deal', 'And the record deal'), ('became a year', 'became a year'), ('of *free rent.*', 'of free rent.')], [('He was *so close!*', 'He was so close!'), ('But he traded', 'But he traded'), ('the rent,', 'the rent,'), ('for one afternoon', 'for one afternoon'), ('with *a rock star.*', 'with a rock star.')], [('And then, he traded', 'And then, he traded'), ('the rock star,', 'the rock star,'), ('for a *snow globe.*', 'for a snow globe.'), ('A *snow globe?*', 'A snow globe?')], [('But one movie actor', 'But one movie actor'), ('*collected*', 'collected'), ('snow globes.', 'snow globes.'), ('*Thousands* of them!', 'Thousands of them!'), ('So he paid', 'So he paid'), ('with a *movie role.*', 'with a movie role.')], [('And one *tiny town*', 'And one tiny town'), ('wanted that role', 'wanted that role'), ('so badly,', 'so badly,'), ('they gave him', 'they gave him'), ('*a house!*', 'a house!')], [('Would you trade', 'Would you trade'), ('for the *snow globe?*', 'for the snow globe?'), ('*Yes* or *no?*', 'Yes or no?'), ('*Like,* comment,', 'Like, comment,'), ('and *follow!*', 'and follow!')]]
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
