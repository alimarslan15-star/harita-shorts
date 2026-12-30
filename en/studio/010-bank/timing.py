import json,re,os,difflib
CAP=[[('This bank gave him', 'This bank gave him'), ('*unlimited* money.', 'unlimited money.'), ('*By mistake.*', 'By mistake.')], [('And *nobody*', 'And nobody'), ('at the bank noticed.', 'at the bank noticed.'), ('For *two whole years.*', 'For two whole years.')], [('It started small.', 'It started small.'), ('His account', 'His account'), ('hit *zero.*', 'hit zero.'), ('But his bills', 'But his bills'), ('kept *getting paid.*', 'kept getting paid.')], [('So he *tested* it.', 'So he tested it.'), ('*$5,000.*', 'Five thousand.'), ('It *worked!*', 'It worked!'), ('Then, *$49,000.*', 'Then, forty nine thousand.'), ('It worked *again!*', 'It worked again!')], [('Then he went', 'Then he went'), ('*shopping.*', 'shopping.'), ('A *Maserati.*', 'A Maserati.'), ('An *Aston Martin.*', 'An Aston Martin.'), ('Even a *boat!*', 'Even a boat!')], [('The *strangest* part?', 'The strangest part?'), ('The bank sent him', 'The bank sent him'), ('*statements.*', 'statements.'), ('It even charged him', 'It even charged him'), ('a *$9 fee!*', 'a nine dollar fee!')], [('By the end,', 'By the end,'), ('he was', 'he was'), ('*$2 million*', 'two million dollars'), ('below zero.', 'below zero.')], [('Then, one day,', 'Then, one day,'), ('the *police*', 'the police'), ('searched his house.', 'searched his house.')], [('The jury said,', 'The jury said,'), ('*guilty.*', 'guilty.'), ('*Fraud.*', 'Fraud.'), ('*4.5 years*', 'Four and a half years'), ('in prison.', 'in prison.')], [('But he *appealed.*', 'But he appealed.'), ('And it all', 'And it all'), ('came down to', 'came down to'), ('one question.', 'one question.'), ('Did he *trick*', 'Did he trick'), ('the bank?', 'the bank?')], [('*No!*', 'No!'), ('The bank wrote', 'The bank wrote'), ('everything down', 'everything down'), ('*itself.*', 'itself.'), ('So he', 'So he'), ('*walked free.*', 'walked free.'), ('And then,', 'And then,'), ('he *studied law!*', 'he studied law!')], [('Would you', 'Would you'), ('*tell* the bank?', 'tell the bank?'), ('*Yes* or *no?*', 'Yes or no?'), ('*Comment,*', 'Comment,'), ('and send this', 'and send this'), ('*to a friend!*', 'to a friend!')]]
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
