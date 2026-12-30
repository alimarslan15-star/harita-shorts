import json,re,os,difflib
CAP=[[('This man bought', 'This man bought'), ('*one* plane ticket.', 'one plane ticket.'), ('And used it', 'And used it'), ('*10,000 times.*', 'ten thousand times.')], [('Once, he flew', 'Once, he flew'), ('to another city,', 'to another city,'), ('just for', 'just for'), ('*a sandwich.*', 'a sandwich.')], [('*How?*', 'How?'), ('In 1987,', 'In nineteen eighty seven,'), ('an airline sold him', 'an airline sold him'), ('*unlimited* flights.', 'unlimited flights.'), ('*First class.*', 'First class.'), ('*For life.*', 'For life.')], [('The price?', 'The price?'), ('*$250,000.*', 'Two hundred fifty thousand dollars.'), ('It sounded like', 'It sounded like'), ('*easy money.*', 'easy money.')], [('But he *never*', 'But he never'), ('stopped flying.', 'stopped flying.'), ('*England.*', 'England.'), ('*Japan.*', 'Japan.'), ('*Australia.*', 'Australia.'), ('He even gave', 'He even gave'), ('*strangers* the seat', 'strangers the seat'), ('next to him.', 'next to him.')], [('So the airline', 'So the airline'), ('*did the math.*', 'did the math.'), ('His ticket', 'His ticket'), ('had cost them', 'had cost them'), ('*$21 million!*', 'twenty one million dollars!')], [('Could they', 'Could they'), ('*take it back?*', 'take it back?'), ('They started', 'They started'), ('*digging.*', 'digging.')], [('And they found', 'And they found'), ('a *strange* passenger.', 'a strange passenger.'), ('His name was', 'His name was'), ('*Bag.*', 'Bag.')], [('But Bag was', 'But Bag was'), ('*not* a person.', 'not a person.'), ('It was', 'It was'), ('an *empty seat,*', 'an empty seat,'), ('for *his bag!*', 'for his bag!')], [('One day,', 'One day,'), ('at the airport,', 'at the airport,'), ('they handed him', 'they handed him'), ('*a letter.*', 'a letter.'), ('No more flights.', 'No more flights.'), ('*Ever.*', 'Ever.')], [('He *sued.*', 'He sued.'), ('But a judge said', 'But a judge said'), ('the *fake names*', 'the fake names'), ('*broke* the deal.', 'broke the deal.')], [('Was that *fair?*', 'Was that fair?'), ('*Yes* or *no?*', 'Yes or no?'), ('*Save* this,', 'Save this,'), ('comment,', 'comment,'), ('and *follow!*', 'and follow!')]]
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
