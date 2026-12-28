import json, math, functools
import cairocffi as C
W,H,FPS=1080,1920,30
INK=(.09,.09,.09);RED=(.76,.13,.12);BR=(.42,.24,.12);CHOC=(.55,.33,.18);GOLD=(.93,.70,.18);GRAY=(.55,.56,.59);LG=(.90,.90,.89);WH=(.996,.996,.988);BLUE=(.25,.48,.80);GRN=(.16,.55,.30);SKY=(.84,.92,.98)
CO,OB,DE,FI=8.5,7,5.2,4
A=json.load(open('/home/claude/repo_x/r/skills/directing-stickman-videos/assets/b9/pen-alphabet.json'))
def arc(cx,cy,rx,ry=None,a0=0,a1=360,n=28):
    ry=rx if ry is None else ry
    return [(cx+rx*math.cos(math.radians(a0+(a1-a0)*i/n)),cy+ry*math.sin(math.radians(a0+(a1-a0)*i/n))) for i in range(n+1)]
A['$']=[A['S'][0]+[[[A['S'][1]/2-.03,-.14],[A['S'][1]/2-.03,1.14]]],A['S'][1]]
A['¢']=[A['c'][0]+[[[A['c'][1]/2-.03,.18],[A['c'][1]/2-.03,1.18]]],A['c'][1]]
A['=']=[[[[.05,.42],[.55,.42]],[[.05,.72],[.55,.72]]],.65]
A['×']=[[[[.06,.38],[.52,.88]],[[.52,.38],[.06,.88]]],.62]
clamp=lambda x,a=0.,b=1.:max(a,min(b,x))
ez=lambda u:(lambda v:v*v*(3-2*v))(clamp(u))
def pr(t,a,d):return clamp((t-a)/d)
def back(u):
    u=clamp(u);c=1.9;return 1+(c+1)*(u-1)**3+c*(u-1)**2
lerp=lambda a,b,u:a+(b-a)*u
def S(pts,w=CO,c=INK,fill=None):return (tuple((float(x),float(y)) for x,y in pts),w,c,fill)
def rect(x,y,ww,hh,**k):return S([(x,y),(x+ww,y),(x+ww,y+hh),(x,y+hh),(x,y)],**k)
def line(*p,**k):return S(p,**k)
def oval(cx,cy,rx,ry=None,**k):return S(arc(cx,cy,rx,ry,-95,268),**k)
def curve(p0,p1,p2,n=14,**k):
    return S([((1-u)**2*p0[0]+2*u*(1-u)*p1[0]+u*u*p2[0],(1-u)**2*p0[1]+2*u*(1-u)*p1[1]+u*u*p2[1]) for u in [i/n for i in range(n+1)]],**k)
def twidth(s,h):return sum((A[ch][1]+.03)*h for ch in s)
def text(s,x,y,h,c=INK,w=None,anchor='m'):
    w=w or max(3.2,h*.105);tw=twidth(s,h);x0=x-(tw/2 if anchor=='m' else tw if anchor=='r' else 0);o=[]
    for ch in s:
        st,ad=A[ch]
        for p in st:o.append(S([(x0+a*h,y+b*h) for a,b in p],w,c))
        x0+=(ad+.03)*h
    return o
def T(shapes,dx=0,dy=0,s=1,rot=0,px=0,py=0,sx=None):
    sx=s if sx is None else sx;co,si=math.cos(rot),math.sin(rot);o=[]
    for p,w,c,f in shapes:
        o.append((tuple((px+dx+(x-px)*sx*co-(y-py)*s*si,py+dy+(x-px)*sx*si+(y-py)*s*co) for x,y in p),w,c,f))
    return o
@functools.lru_cache(60000)
def boil(p,v):
    if len(p)<2:return p
    q=[];n=0
    for (x0,y0),(x1,y1) in zip(p,p[1:]):
        k=max(1,int(math.hypot(x1-x0,y1-y0)/26))
        for i in range(k):
            u=i/k;q.append((x0+(x1-x0)*u,y0+(y1-y0)*u))
    q.append(p[-1]);ph=(p[0][0]*.013+p[0][1]*.017)+v*2.1
    return tuple((x+1.35*math.sin(i*.55+ph),y+1.35*math.cos(i*.47+ph*1.3)) for i,(x,y) in enumerate(q))
def ln(p):return sum(math.hypot(b[0]-a[0],b[1]-a[1]) for a,b in zip(p,p[1:]))
def part(p,u):
    L=ln(p)*u;o=[p[0]]
    for a,b in zip(p,p[1:]):
        d=math.hypot(b[0]-a[0],b[1]-a[1])
        if d>=L and d>0:o.append((a[0]+(b[0]-a[0])*L/d,a[1]+(b[1]-a[1])*L/d));return o
        L-=d;o.append(b)
    return o
def paint(cx,shapes,u=1.,v=0,alpha=1.):
    if u<=0 or alpha<=0:return
    if u<1:
        ws=[max(6,ln(s[0]))**.75 for s in shapes];tot=sum(ws)*u
    for i,(p,w,c,f) in enumerate(shapes):
        q=1.
        if u<1:
            if tot<=0:break
            q=clamp(tot/ws[i]);tot-=ws[i]
        P=boil(p,v)
        if q<1:P=part(P,q)
        cx.move_to(*P[0])
        for x,y in P[1:]:cx.line_to(x,y)
        if f is not None:
            if q>=1:
                cx.set_source_rgba(*f,alpha);cx.fill_preserve()
        if w>0:
            cx.set_line_width(w);cx.set_source_rgba(*c,alpha);cx.stroke()
        else:cx.new_path()
def limb(a,b,bend,w=CO,c=INK):
    mx,my=(a[0]+b[0])/2,(a[1]+b[1])/2;dx,dy=b[0]-a[0],b[1]-a[1];L=math.hypot(dx,dy) or 1
    return curve(a,(mx-dy/L*bend,my+dx/L*bend),b,w=w,c=c)
def man(x,y,s=1,al=(-55,120),ar=(55,120),bl=14,br=-14,fl=-38,fr=38,lean=0,mouth='smile',look=(0,0),glasses=False,brow=0,t=0,sit=False,hair=0,flyL=0,flyR=0,cap=None,w=CO,body=INK):
    """feet at (x,y); arms are hand offsets from the shoulder"""
    o=[];hip=(x,y-150*s);n=(x+lean*s,y-300*s);sh=(x+lean*.85*s,y-280*s);r=66*s;hx,hy=n[0]+lean*.25*s,n[1]-r+2*s
    if sit:
        o+=[limb(hip,(x+95*s,hip[1]+4*s),0,w),limb((x+95*s,hip[1]+4*s),(x+95*s,y),0,w)]
    else:
        o+=[limb(hip,(x+fl*s,y-flyL*s),(8 if fl<0 else -8)*s,w),limb(hip,(x+fr*s,y-flyR*s),(-8 if fr>0 else 8)*s,w)]
    o+=[S([hip,n],w,body)]
    for h,b in ((al,bl),(ar,br)):
        hd=(sh[0]+h[0]*s,sh[1]+h[1]*s);o+=[limb(sh,hd,b*s,w)]
    o+=[oval(hx,hy,r,r*1.02,w=w,fill=WH)]
    ex=look[0]*s;ey=look[1]*s;blink=(t*0.37+x*.01)%1>.965
    for k in(-1,1):
        cxx,cyy=hx+k*22*s+ex,hy-6*s+ey
        if blink:o+=[line((cxx-7*s,cyy),(cxx+7*s,cyy),w=5*s+1)]
        else:o+=[S(arc(cxx,cyy,4.2*s,9*s,n=10),2,INK,INK)]
        if glasses:o+=[S(arc(hx+k*24*s+ex*.7,hy-6*s+ey*.7,21*s,21*s,n=18),4.4*s+.6,INK)]
        if brow:o+=[line((cxx-13*s,cyy-(30+(-k*brow))*s),(cxx+13*s,cyy-(30+(k*brow))*s),w=5*s)]
    if glasses:o+=[line((hx-3*s+ex*.7,hy-8*s+ey*.7),(hx+3*s+ex*.7,hy-8*s+ey*.7),w=4.4*s+.6)]
    mx,my=hx+ex*.8,hy+28*s+ey*.6
    if mouth=='smile':o+=[S(arc(mx,my-8*s,19*s,13*s,20,160,10),5.4*s)]
    elif mouth=='flat':o+=[line((mx-14*s,my),(mx+14*s,my),w=5.4*s)]
    elif mouth=='sad':o+=[S(arc(mx,my+9*s,17*s,12*s,200,340,10),5.4*s)]
    elif mouth=='o':o+=[oval(mx,my,9*s,12*s,w=5*s,fill=INK)]
    elif mouth=='grin':o+=[S(arc(mx,my-9*s,23*s,21*s,0,180,14)+[(mx+23*s,my-9*s)],5*s,INK,(1,1,1))]
    elif mouth=='talk':
        q=abs(math.sin(t*13));o+=[oval(mx,my,12*s,(3+10*q)*s,w=4.6*s,fill=INK)]
    if hair==0:o+=[curve((hx-10*s,hy-r),(hx-4*s,hy-r-24*s),(hx+14*s,hy-r-22*s),w=5*s),curve((hx+4*s,hy-r),(hx+10*s,hy-r-16*s),(hx+26*s,hy-r-12*s),w=5*s)]
    elif hair==1:o+=[S(arc(hx,hy-10*s,r*1.05,r*1.05,195,345,16),13*s)]
    elif hair==2:o+=[curve((hx-r*.95,hy-10*s),(hx-r*1.4,hy+40*s),(hx-r*1.1,hy+66*s),w=6*s),curve((hx+r*.95,hy-10*s),(hx+r*1.4,hy+40*s),(hx+r*1.1,hy+66*s),w=6*s),S(arc(hx,hy-6*s,r*1.03,r*1.06,190,350,16),10*s)]
    return o
def cup(x,y,s=1,code=True,face=False,w=None):
    """pudding cup, base centre at (x,y)"""
    w=w or max(3.,OB*min(1.3,s**.5));o=[S([(x-62*s,y-120*s),(x-46*s,y),(x+46*s,y),(x+62*s,y-120*s),(x-62*s,y-120*s)],w,INK,CHOC)]
    o+=[S([(x-57*s,y-86*s),(x-50*s,y-34*s),(x+50*s,y-34*s),(x+57*s,y-86*s),(x-57*s,y-86*s)],w*.7,INK,WH)] if s>.3 else []
    o+=[oval(x,y-122*s,70*s,15*s,w=w,fill=LG)]
    if s>.3:
        if code:
            for i,q in enumerate((0,7,11,19,26,30,38,44,52)):o+=[line((x+(-26+q)*s,y-78*s),(x+(-26+q)*s,y-44*s),w=(4.6 if i%3==0 else 2.6)*s)]
        o+=[curve((x+58*s,y-124*s),(x+88*s,y-132*s),(x+86*s,y-112*s),w=w*.7)]
    return o
def barcode(x,y,w=150,h=96,lw=OB):
    o=[rect(x-w/2,y-h/2,w,h,w=lw,fill=WH)];q=x-w/2+w*.12
    for i in range(14):
        o+=[line((q,y-h*.34),(q,y+h*(.34 if i%5 else .40)),w=(w*.045 if i%3==0 else w*.022))];q+=w*.058
    return o
def star(x,y,r,c=INK,w=DE,fill=None):
    return S([(x+(r if i%2==0 else r*.45)*math.sin(i*math.pi/5),y-(r if i%2==0 else r*.45)*math.cos(i*math.pi/5)) for i in range(11)],w,c,fill)
def arrow(a,b,bend=0,w=OB,c=INK,hd=26):
    m=((a[0]+b[0])/2-(b[1]-a[1])*bend,(a[1]+b[1])/2+(b[0]-a[0])*bend);an=math.atan2(b[1]-m[1],b[0]-m[0])
    return [curve(a,m,b,w=w,c=c),S([(b[0]-hd*math.cos(an-.5),b[1]-hd*math.sin(an-.5)),b,(b[0]-hd*math.cos(an+.5),b[1]-hd*math.sin(an+.5))],w,c)]
def bubble(cx,cy,rx,ry,tail=None,think=False):
    o=[]
    if think:
        for i,(k,r) in enumerate(((.30,11),(.62,18))):
            o+=[oval(tail[0]+(cx-tail[0])*k,tail[1]+(cy+ry-tail[1])*k*1.0,r,r*.85,w=DE,fill=WH)]
        P=[]
        for i in range(9):
            a=i*40;P+=arc(cx+rx*.8*math.cos(math.radians(a)),cy+ry*.72*math.sin(math.radians(a)),rx*.36,ry*.42,a-75,a+75,8)
        P.append(P[0]);o+=[S(P,OB,INK,WH)]
    else:
        P=arc(cx,cy,rx,ry,100,440,40);o+=[S([tail]+P+[tail],OB,INK,WH)]
    return o
def cart(x,y,s=1):
    return [S([(x-150*s,y-215*s),(x-118*s,y-200*s),(x-88*s,y-72*s),(x+96*s,y-72*s),(x+126*s,y-186*s),(x-114*s,y-186*s)],CO*.9,INK),
      line((x-103*s,y-132*s),(x+111*s,y-132*s),w=DE),*[line((x+(-60+i*52)*s,y-186*s),(x+(-52+i*44)*s,y-72*s),w=DE) for i in range(4)],
      line((x-84*s,y-72*s),(x-72*s,y-34*s),(x+90*s,y-34*s),w=OB),oval(x-58*s,y-14*s,15*s,w=OB,fill=WH),oval(x+76*s,y-14*s,15*s,w=OB,fill=WH)]
def sheet(x,y,w,h):return [S([(x,y),(x+w-34,y),(x+w,y+34),(x+w,y+h),(x,y+h),(x,y)],OB,INK,WH),line((x+w-34,y),(x+w-34,y+34),(x+w,y+34),w=DE)]
def hatch(x,y,w,h,c,n=7,lw=5):
    return [S([(x+w*i/n+(h*.3 if j%2 else 0),y+(0 if j%2 else h)) for i in range(n) for j in range(2)],lw,c)]
A['£']=[[[[.60,.20],[.52,.05],[.38,.0],[.25,.06],[.19,.20],[.20,.40],[.24,.62],[.22,.82],[.08,1.0],[.64,1.0]],[[.06,.54],[.48,.54]]],.70]
A['>']=[[[[.08,.32],[.56,.62],[.08,.92]]],.66]
