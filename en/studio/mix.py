import numpy as np,subprocess,json
from scenes import SFX,END
SR=48000;L='/home/claude/repo_x/r/skills/directing-stickman-videos/assets/b-audio-library/audio/'
def rd(p,af='anull'):
    r=subprocess.run(['ffmpeg','-v','error','-i',p,'-af',af,'-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout;return np.frombuffer(r,np.float32).copy()
N=int(END*SR);fx=np.zeros(N+SR*4,np.float32);rng=np.random.default_rng(3)
def put(a,t,g):
    i=max(0,int(t*SR));a=a[:len(fx)-i];fx[i:i+len(a)]+=a*g
def nz(a):return a/(np.abs(a).max()+1e-6)
F=dict(pop=[L+'kenney-interface/drop_002.ogg'],stamp=[L+'kenney-rpg/bookPlace1.ogg'],tick=[L+'kenney-interface/click_001.ogg'],ding=[L+'kenney-interface/confirmation_001.ogg'],thud=[L+'kenney-rpg/bookPlace2.ogg'],whoosh=[L+f'artisticdude-swishes/swish-{i}.wav' for i in(11,7,9)],peel=[L+'kenney-rpg/bookFlip3.ogg'])
import os
F={k:[nz(rd(p)) for p in v if os.path.exists(p)] for k,v in F.items()};print({k:len(v) for k,v in F.items()})
def pen(d):
    n=int(min(d,1.1)*SR);x=np.fft.rfft(rng.standard_normal(n));f=np.fft.rfftfreq(n,1/SR);x*=np.exp(-((np.log(np.maximum(f,1))-np.log(3300))/.5)**2);a=nz(np.fft.irfft(x,n))
    t=np.arange(n)/SR;e=.35+.65*np.abs(np.sin(2*np.pi*(5.3*t+.25*np.sin(9*t))));e*=np.minimum(1,np.minimum(t/.02,(t[-1]-t)/.05));return a*e
G=dict(pop=.35,stamp=.75,tick=.16,ding=.30,thud=.8,whoosh=.34)
c=0
for k,t,d in SFX:
    c+=1
    if k=='pen':put(pen(d),t,.05)
    elif k in G:
        a=F[k];put(a[c%len(a)],t,G[k])
        if k in('stamp','thud'):
            tt=np.arange(int(.22*SR))/SR;put(np.sin(2*np.pi*(95*tt-110*tt*tt))*np.exp(-tt*17),t+.06,.45)
    elif k=='count':
        for i in range(16):put(F['tick'][0],t+i*.095,.10)
    elif k=='pile':
        for i in range(26):put(F['pop'][0],t+.3+i*.115,.09)
    elif k=='peel':
        for i in range(7):put(F['peel'][0],t+.1+i*.42,.22)
    elif k=='ring':
        tt=np.arange(int(.35*SR))/SR;q=(np.sin(2*np.pi*440*tt)+np.sin(2*np.pi*480*tt))*np.minimum(1,np.minimum(tt/.01,(.35-tt)/.02));put(q,t+.1,.035)
v=np.zeros_like(fx)
if os.path.exists('voice.wav'):
    a=rd('voice.wav');v[:len(a)]=a[:len(v)]
m=nz(rd(L+'music/bgm-sneaky-adventure.mp3'));m=np.tile(m,2)[:len(fx)]
w=int(.05*SR);env=np.sqrt(np.convolve(v[::16]**2,np.ones(w//4)/(w//4),'same')).repeat(16)[:len(fx)];env=np.pad(env,(0,len(fx)-len(env)))
duck=1-.45*np.clip(env/.04,0,1);k=np.ones(2400)/2400;duck=np.convolve(duck[::8],k/k.sum()*1,'same').repeat(8)[:len(fx)] if False else duck
mrms=np.sqrt((m**2).mean());mus=m/mrms*.042*duck
mus[:int(.02*SR)]*=np.linspace(0,1,int(.02*SR));o=(v+fx*(.85-.55*np.clip(env/.03,0,1))+mus)[:N];o[-int(.06*SR):]*=np.linspace(1,0,int(.06*SR))
o.astype(np.float32).tofile('mix.f32')
subprocess.run(['ffmpeg','-v','error','-y','-f','f32le','-ar',str(SR),'-ac','1','-i','mix.f32','-af','loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000','-ac','2','mix.wav'],check=True)
