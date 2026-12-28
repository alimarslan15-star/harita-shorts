import json,numpy as np,subprocess
import glob,sys
SR=48000;SP=1.04
R={(r['beat'],r['take']):r for f in glob.glob('v/samples/*.json') for r in json.load(open(f))}
def cost(r):
    w=r['words'];gap=max([q[0]-p[1] for p,q in zip(w,w[1:])]+[0]);tail=r['dur']-w[-1][1];return -r['score']*6+max(0,gap-.45)*2+max(0,tail-.4)+r['dur']*.12
P={b:min((k for k in R if k[0]==b),key=lambda k:cost(R[k]))[1] for b in sorted({k[0] for k in R})}
P.update({int(a.split(':')[0]):int(a.split(':')[1]) for a in sys.argv[1:]})
t=.04;out=[];V=[]
for b,k in P.items():
    r=R[b,k];a=np.frombuffer(subprocess.run(['ffmpeg','-v','error','-i','v/samples/'+r['file'],'-af',f'atempo={SP},highpass=f=75,equalizer=f=3200:t=q:w=1:g=2,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120','-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout,np.float32).copy()
    e=np.sqrt(np.convolve(a**2,np.ones(960)/960,'same'));on=np.where(e>.02*e.max())[0];i0=max(0,on[0]-int(.03*SR));i1=min(len(a),on[-1]+int(.10*SR),int((r['words'][-1][1]/SP+.28)*SR))
    a=a[i0:i1];s=e[e>.15*e.max()];a*=.11/np.sqrt((s**2).mean());f=int(.012*SR);a[:f]*=np.linspace(0,1,f);f=int(.06*SR);a[-f:]*=np.linspace(1,0,f)
    d=len(a)/SR;q=i0/SR;V.append(dict(start=t,dur=d,words=[[max(0,x/SP-q),min(d,y/SP-q),w] for x,y,w in r['words']]))
    out.append((t,a));print(b,round(t,2),round(d,2),'trim',round(q,2),round(np.abs(a).max(),2));t+=d+(.12 if b==1 else .2)
z=np.zeros(int((t+2)*SR),np.float32)
for s,a in out:z[int(s*SR):int(s*SR)+len(a)]+=a
z.tofile('v.f32');subprocess.run('ffmpeg -v error -y -f f32le -ar 48000 -ac 1 -i v.f32 voice.wav',shell=True,check=True);json.dump(V,open('voice.json','w'))
