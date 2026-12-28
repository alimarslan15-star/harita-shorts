import json,re,os,difflib
CAP=[[('This movie made', 'This movie made'), ('*$938 million.*', 'nine hundred thirty eight million dollars.'), ('On paper,', 'On paper,'), ('it *lost* money.', 'it lost money.')], [('You have probably', 'You have probably'), ('*seen it.*', 'seen it.'), ('And one *leaked* page', 'And one leaked page'), ('shows where', 'shows where'), ('the money went.', 'the money went.')], [('First,', 'First,'), ('the theaters', 'the theaters'), ('take their share.', 'take their share.'), ('*Fair enough.*', 'Fair enough.')], [('But then comes', 'But then comes'), ('a *giant bill.*', 'a giant bill.'), ('*$212 million,*', 'Two hundred twelve million,'), ('just for', 'just for'), ('distribution.', 'distribution.'), ('So, *who* sent it?', 'So, who sent it?')], [('Its *own studio!*', 'Its own studio!'), ('The studio', 'The studio'), ('was basically', 'was basically'), ('*paying itself.*', 'paying itself.')], [('Then, *more bills.*', 'Then, more bills.'), ('Advertising.', 'Advertising.'), ('Interest.', 'Interest.'), ('And the pile', 'And the pile'), ('keeps *shrinking.*', 'keeps shrinking.')], [('Until the movie is', 'Until the movie is'), ('*$167 million*', 'one hundred sixty seven million'), ('below *zero.*', 'below zero.')], [('And this was', 'And this was'), ('*no flop.*', 'no flop.'), ('It was', 'It was'), ('*Harry Potter,*', 'Harry Potter,'), ('*number 5!*', 'number five!')], [('So *why*', 'So why'), ('does it matter?', 'does it matter?'), ('Some people', 'Some people'), ('were promised', 'were promised'), ('a *share*', 'a share'), ('of the profit.', 'of the profit.'), ('But on paper,', 'But on paper,'), ('there was *no profit.*', 'there was no profit.')], [('Did you *guess*', 'Did you guess'), ('the movie?', 'the movie?'), ('Comment *yes* or *no,*', 'Comment yes or no,'), ('and send this', 'and send this'), ('*to a fan!*', 'to a fan!')]]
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
