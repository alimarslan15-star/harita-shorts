import json,re,os,difflib
CAP=[[('This *ice cream man*', 'This ice cream man'), ('*broke*', 'broke'), ('a TV *game show.*', 'a TV game show.')], [('He did *not* cheat.', 'He did not cheat.'), ('He did not', 'He did not'), ('*get lucky.*', 'get lucky.'), ('He just', 'He just'), ('*watched TV.*', 'watched TV.')], [('The game was *simple.*', 'The game was simple.'), ('*Lights* jump', 'Lights jump'), ('around a board.', 'around a board.'), ('You hit *the button,*', 'You hit the button,'), ('and win what', 'and win what'), ('they *land* on.', 'they land on.')], [('But *watch out.*', 'But watch out.'), ('One *bad square,*', 'One bad square,'), ('and you lose', 'and you lose'), ('*everything.*', 'everything.')], [('Everyone thought', 'Everyone thought'), ('the lights were', 'the lights were'), ('*random.*', 'random.'), ('But he *recorded*', 'But he recorded'), ('the show,', 'the show,'), ('and watched it', 'and watched it'), ('*again,* and *again.*', 'again, and again.')], [('And then', 'And then'), ('he *saw it.*', 'he saw it.'), ('The lights only had', 'The lights only had'), ('*5 patterns!*', 'five patterns!')], [('So he learned them', 'So he learned them'), ('all *by heart,*', 'all by heart,'), ('and went to', 'and went to'), ('*Los Angeles.*', 'Los Angeles.')], [('His *first* spin?', 'His first spin?'), ('A *disaster.*', 'A disaster.'), ('He hit', 'He hit'), ('the *bad square.*', 'the bad square.')], [('But then, he', 'But then, he'), ('could *not miss.*', 'could not miss.'), ('*29 perfect* spins', 'Twenty nine perfect spins'), ('in a row!', 'in a row!')], [('The TV bosses said', 'The TV bosses said'), ('he *cheated.*', 'he cheated.'), ('But he broke', 'But he broke'), ('*no rules.*', 'no rules.')], [('So they had', 'So they had'), ('to *pay.*', 'to pay.'), ('*Over $110,000!*', 'Over one hundred ten thousand dollars!'), ('Then they added', 'Then they added'), ('*new patterns.*', 'new patterns.')], [('*Smart,*', 'Smart,'), ('or *cheating?*', 'or cheating?'), ('*Comment* one word,', 'Comment one word,'), ('and send this', 'and send this'), ('*to a friend!*', 'to a friend!')]]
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
