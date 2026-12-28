import sys,subprocess,numpy as np
from scenes import *
def frame(cx,t):
    cx.set_source_rgb(*WH);cx.paint();cx.set_line_cap(C.LINE_CAP_ROUND);cx.set_line_join(C.LINE_JOIN_ROUND)
    v=int(t*7)%3;i=max(k for k,s in enumerate(SC) if s.a<=max(t,0))
    def scene(k,dx):
        s=SC[k];e=SC[k+1].a if k+1<len(SC) else END;z0,z1,px,py=s.cam;z=lerp(z0,z1,pr(t,s.a,e-s.a))
        hit=[t-x for q,x,_ in SFX if q in('stamp','thud') and 0<=t-x<.5]
        kick=.035*math.exp(-min(hit)*11) if hit else 0;sh=9*math.exp(-min(hit)*9)*math.sin(min(hit)*70) if hit else 0
        cx.save();cx.translate(dx+px+sh,py);cx.scale(z+kick,z+kick);cx.translate(-px,-py);s.draw(cx,t,v);cx.restore()
    u=pr(t,SC[i].a,.2) if i else 1
    if u<1:
        q=1-(1-u)**3;scene(i-1,-W*q);scene(i,W*(1-q))
    else:scene(i,0)
    head_draw(cx,t)
    for a,b,tt in CAPS:
        if a-.06<=t<b-.06:
            ws=tt.split(' ');pl=tt.replace('*','');h=80
            while twidth(pl,h)>900:h-=1
            k=.94+.06*back(pr(t,a-.06,.16));h*=k;x=W/2-twidth(pl,h)/2;key=False
            for w in ws:
                key=key or w.startswith('*');end=w.rstrip('.,!?').endswith('*');q=w.replace('*','')
                g=text(q,x,1450-h/2,h,(1.0,.80,.10) if key else WH,h*.15,'l');paint(cx,[(p,h*.15+17,INK,None) for p,_,_,_ in g],1,0);paint(cx,g,1,0)
                x+=twidth(q+' ',h)
                if end:key=False
            break
def surf(sc=1):
    s=C.ImageSurface(C.FORMAT_RGB24,int(W*sc),int(H*sc));c=C.Context(s);c.scale(sc,sc);return s,c
def arr(s):return np.frombuffer(s.get_data(),np.uint8).reshape(s.get_height(),s.get_stride()//4,4)
if __name__=='__main__':
    if sys.argv[1]=='sheet':
        import cv2
        ts=[float(x) for x in sys.argv[3].split(',')] if len(sys.argv)>3 else [x for i,s in enumerate(SC) for e in [(SC[i+1].a if i+1<len(SC) else END)] for x in (s.a+(e-s.a)*.33,s.a+(e-s.a)*.68,e-.04)]
        s,c=surf(.25);o=[]
        for t in ts:
            frame(c,t);im=arr(s)[:,:270,:3].copy();cv2.putText(im,f'{t:.1f}',(4,14),0,.45,(0,0,200),1);im[:, -1]=180;o.append(im)
        n=int(sys.argv[4]) if len(sys.argv)>4 else 9
        while len(o)%n:o.append(o[0]*0+255)
        cv2.imwrite(sys.argv[2],np.vstack([np.hstack(o[i:i+n]) for i in range(0,len(o),n)]))
    else:
        f0,f1,out=int(sys.argv[2]),int(sys.argv[3]),sys.argv[4];s,c=surf()
        p=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr0','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-c:v','libx264','-preset','medium','-crf','17','-pix_fmt','yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-vf','scale=out_color_matrix=bt709','-threads','1',out],stdin=subprocess.PIPE)
        for k in range(f0,f1):frame(c,k/FPS);s.flush();p.stdin.write(s.get_data())
        p.stdin.close();p.wait()
