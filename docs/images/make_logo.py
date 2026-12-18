from PIL import Image, ImageColor
OUT='#4a5a70'
P={'#':OUT,'W':'#ffffff','m':'#fbf9f2','s':'#ece7da','S':'#d9d1bd','e':'#e9e2cc','d':'#d3cbb3',
   'b':'#d6e8f5','B':'#bcd6ea','c':'#a9c8df','C':'#8fb3cf','g':'#c8d3df'}
N=32
g=[[None]*N for _ in range(N)]
def put(x,y,c):
    if 0<=x<N and 0<=y<N: g[y][x]=c
def line(x0,y0,x1,y1,c='#'):
    dx,dy=abs(x1-x0),-abs(y1-y0); sx=1 if x0<x1 else -1; sy=1 if y0<y1 else -1; e=dx+dy
    while True:
        put(x0,y0,c)
        if (x0,y0)==(x1,y1): break
        e2=2*e
        if e2>=dy: e+=dy; x0+=sx
        if e2<=dx: e+=dx; y0+=sy
def inpoly(px,py,poly):
    ins=False; n=len(poly)
    for i in range(n):
        (x1,y1),(x2,y2)=poly[i],poly[(i+1)%n]
        if (y1>py)!=(y2>py) and px<(x2-x1)*(py-y1)/(y2-y1)+x1: ins=not ins
    return ins
def fill(poly,fn):
    for y in range(N):
        for x in range(N):
            if inpoly(x+.5,y+.5,poly): put(x,y,fn(x,y))
import math
from collections import deque
L,R,T,Bt=6,19,11,29; DX,DY=6,-3; RY=4          # body, side depth, ridge row
AX=R+DX//2                                       # gable apex x
E=[[0]*N for _ in range(N)]                      # edge map
def eline(x0,y0,x1,y1):
    dx,dy=abs(x1-x0),-abs(y1-y0); sx=1 if x0<x1 else -1; sy=1 if y0<y1 else -1; e=dx+dy
    pts=[]
    while True:
        pts.append((x0,y0))
        if (x0,y0)==(x1,y1): break
        e2=2*e
        if e2>=dy: e+=dy; x0+=sx
        if e2<=dx: e+=dx; y0+=sy
    for p in pts: E[p[1]][p[0]]=1
    return pts
# outer + structural edges
eline(L,T,R,T); eline(L,T,L,Bt); eline(L,Bt,R,Bt); eline(R,T,R,Bt)          # front
eline(L,T,L+DX//2,RY); eline(R,T,AX,RY); eline(L+DX//2,RY,AX,RY)           # front roof slope
eline(AX,RY,R+DX,T+DY)                                                     # gable back edge
eline(R+DX,T+DY,R+DX,Bt+DY); eline(R,Bt,R+DX,Bt+DY)                        # side
crease=eline(R,T,R+DX,T+DY)                                                # gable/side fold
# fin on the ridge
FX0,FX1=L+DX//2-1,AX+1
for x in range(FX0,FX1+1): E[RY-2][x]=1
E[RY-1][FX0]=1; E[RY-1][FX1]=1
# label regions by flood fill
lab=[[None]*N for _ in range(N)]
def flood(x,y,name):
    q=deque([(x,y)])
    while q:
        x,y=q.popleft()
        if not(0<=x<N and 0<=y<N) or E[y][x] or lab[y][x]: continue
        lab[y][x]=name
        q.extend(((x+1,y),(x-1,y),(x,y+1),(x,y-1)))
flood(0,0,'out'); flood(L+3,T+4,'front'); flood(L+DX//2+3,RY+2,'roof')
flood(R+DX//2,T+6,'side'); flood(AX,RY+3,'gable'); flood(L+DX//2+2,RY-1,'fin')
def band_top(x): return 21+round(math.sin((x-L)/14*2*math.pi))
for y in range(N):
    for x in range(N):
        r=lab[y][x]
        if E[y][x]: put(x,y,'#'); continue
        if r=='front':
            bt=band_top(x)
            put(x,y,'B' if y>=Bt-1 or y==bt else 'b' if y>bt else 'm')
        elif r=='roof': put(x,y,'W' if y>=RY+3 else 'm')
        elif r=='fin': put(x,y,'W')
        elif r=='gable': put(x,y,'s')
        elif r=='side':
            k=x-R; off=k//2
            if y>=Bt-1-off: put(x,y,'C' if k>4 else 'c')
            elif y>=band_top(R)-off: put(x,y,'c' if k>4 else 'B')
            else: put(x,y,'S' if k>4 else 's')
# inner fold line drawn softer than the outline
for (x,y) in crease[1:-1]: put(x,y,'d')
# front highlight stripe
for y in range(T+2,19): put(L+2,y,'W')
put(L+3,T+2,'W')
for y in range(23,27): put(L+2,y,'W')
# screw cap on the front roof slope
cap={6:{12:'#',13:'#',14:'#',15:'#'},
     7:{11:'#',12:'b',13:'b',14:'B',15:'B',16:'#'},
     8:{11:'#',12:'c',13:'c',14:'C',15:'C',16:'#'},
     9:{12:'#',13:'#',14:'#',15:'#'}}
for y,row in cap.items():
    for x,c in row.items(): put(x,y,c)
# shadow
for x in range(8,27):
    if g[30][x] is None: put(x,30,'g')
for x in range(10,25): put(x,31,'g')
ICON=[[P[c] if c else None for c in r] for r in g]

FONT={
'Q':[".###.","#...#","#...#","#...#","#.#.#","#..#.",".##.#"],
'U':["#...#","#...#","#...#","#...#","#...#","#...#",".###."],
'A':[".###.","#...#","#...#","#####","#...#","#...#","#...#"],
'T':["#####","..#..","..#..","..#..","..#..","..#..","..#.."],
'R':["####.","#...#","#...#","####.","#.#..","#..#.","#...#"],
'O':[".###.","#...#","#...#","#...#","#...#","#...#",".###."],
'P':["####.","#...#","#...#","####.","#....","#....","#...."],
'K':["#...#","#..#.","#.#..","##...","#.#..","#..#.","#...#"]}

def svg_from(grid,W,H,title,bg=None):
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" shape-rendering="crispEdges"><title>{title}</title>']
    if bg: out.append(f'<rect width="{W}" height="{H}" fill="{bg}"/>')
    for y in range(H):
        x=0
        while x<W:
            c=grid[y][x]
            if c is None or c==bg: x+=1; continue
            x2=x
            while x2+1<W and grid[y][x2+1]==c: x2+=1
            out.append(f'<rect x="{x}" y="{y}" width="{x2-x+1}" height="1" fill="{c}"/>')
            x=x2+1
    out.append('</svg>'); return ''.join(out)
def png_from(grid,W,H,scale,bg=None):
    im=Image.new('RGBA',(W,H),(0,0,0,0) if bg is None else bg)
    for y in range(H):
        for x in range(W):
            if grid[y][x]: im.putpixel((x,y),ImageColor.getrgb(grid[y][x])+(255,))
    return im.resize((W*scale,H*scale),Image.NEAREST)

open('quattropak_logo.svg','w').write(svg_from(ICON,N,N,'Quattropak'))
for s in (128,256,512): png_from(ICON,N,N,s//N).save(f'quattropak_logo_{s}.png')
# banner (same layout as vollmilch: icon at +3,+3, 2x text at x=38,y=14)
text='QUATTROPAK'; tw=sum(6 for _ in text)-1
W=38+tw*2+4; H=38
B=[['#ffffff']*W for _ in range(H)]
for y in range(N):
    for x in range(N):
        if ICON[y][x] and 0<=y+3<H: B[y+3][x+3]=ICON[y][x]
cx=38
for ch in text:
    for r,row in enumerate(FONT[ch]):
        for c,v in enumerate(row):
            if v=='#':
                for dy in (0,1):
                    for dx in (0,1): B[14+r*2+dy][cx+c*2+dx]=OUT
    cx+=12
open('quattropak_banner.svg','w').write(svg_from(B,W,H,'Quattropak',bg='#ffffff'))
png_from(B,W,H,6,bg='#ffffff').save('quattropak_banner.png')
print(W,H)
