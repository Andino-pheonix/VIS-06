"""VIS-05 deterministic trial design, paired truth, rendering and isolation checks."""
import hashlib
import json
import numpy as np
from render_dataset import EYE, H, W, RAYS, TARGET_RADIUS, rotation, room, room_hash, render, project

SIG=(0.,.5,1.,2.)
MOVE=(.14,.24,.36)
DELAYS=(0,3,6,10,-1)
SWEEP=5
EARLY=7
LATE=24
T0=-3


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path):
    with path.open("rb") as x:
        return hashlib.file_digest(x,"sha256").hexdigest()


def dump(path,data):
    temp=path.with_suffix(path.suffix+".part")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    temp.replace(path)


def rng_for(seed,room_id,stream,index):
    return np.random.default_rng(np.random.SeedSequence([seed,room_id,stream,index]))


def specs(seed,i,split):
    factor=split in ("train","dev","holdout4","city")
    if factor:
        # The city stratum cycles through the same factorial subcells using a
        # balanced half per city room. Program rooms include all twelve.
        parents=[(s,j,0,0,False) for s in range(4) for j in range(3)
                 if split!="city" or (s+j+i)%2==0]
    else:
        parents=[(1,1,k,d,False) for k in range(3) for d in (0,1)]
        parents.extend((0,0,0,0,True) for _ in range(4))
    out=[]
    for parent,(sigma,level,kind,dist,micro) in enumerate(parents):
        g=rng_for(seed,i,17,parent)
        cmd_rng=rng_for(seed,i,21,parent)
        eye_rng=rng_for(seed,i,25,parent)
        start=g.uniform([-4,-2],[4,2]).astype(np.float32)
        turn=(g.uniform([8,2],[14,3.5])*g.choice([-1,1],2)).astype(np.float32)
        if micro:
            turn[:]=0
            axis=(parent%4)//2
            turn[axis]=.5 if parent%2 else -.5
        target=g.uniform([-.22,1.33,2.70],[.22,1.74,3.35]).astype(np.float32)
        color=g.uniform([185,65,62],[251,139,117]).astype(np.float32)
        direction=g.uniform(0,2*np.pi)
        step=(MOVE[level]*np.array([np.cos(direction),np.sin(direction),0])).astype(np.float32)
        nuisance=np.array([g.choice([-1,1])*g.uniform(.8,1.3),g.uniform(1.1,1.55),g.uniform(2.25,3.1)],np.float32)
        nuisance_step=np.array([g.uniform(-.30,.30),g.uniform(.18,.35),0.],np.float32)
        err_cmd=cmd_rng.normal(0,SIG[sigma],2).astype(np.float32)
        err_eye=eye_rng.normal(0,SIG[sigma],2).astype(np.float32)
        for moved in ((0,) if micro else (0,1)):
            out.append(dict(sigma=sigma,level=level,kind=kind,distractor=dist,micro=micro,moved=moved,
                parent=parent,start=start,turn=turn,target=target,color=color,step=step*moved,
                nuisance=nuisance,nuisance_step=nuisance_step*dist,err_cmd=err_cmd,err_eye=err_eye))
    return out


def progress(t):
    u=np.clip((np.asarray(t)+1)/(SWEEP+1),0,1).astype(np.float32)
    return u*u*(3-2*u)


def eye_at(a,t,delay):
    if delay<0:
        frac=0.
    else:
        frac=progress(t-delay)
    return a["start"]+frac*(a["turn"]+a["err_eye"])


def hit_poly(ray,origin,center,kind):
    # Slab clipping in the half-space representation of box or octahedron.
    if kind==1:
        directions=np.concatenate((np.eye(3),-np.eye(3)))
        bound=.20
    else:
        directions=np.asarray([[a,b,c] for a in (-1,1) for b in (-1,1) for c in (-1,1)])
        bound=.29
    denom=ray @ directions.T
    num=bound-(origin-center)@directions.T
    ok=np.all((np.abs(denom)>1e-9)|(num>=0),axis=-1)
    t=num/np.where(np.abs(denom)>1e-9,denom,1.)
    lo=np.where(denom< -1e-9,t,-np.inf).max(-1)
    hi=np.where(denom> 1e-9,t,np.inf).min(-1)
    depth=np.where(lo>0,lo,hi)
    return np.where(ok&(hi>=lo)&(depth>0),depth,np.inf)


def render_program(scene,a,t):
    u=progress(t)
    angles=a["start"]+u*a["turn"]
    where=a["target"]+u*a["step"]
    if a["distractor"]:
        center=a["nuisance"]+u*a["nuisance_step"]
        scene=(*scene[:3],[*scene[3],(center,.21,np.array([42,161,239],np.float32))])
    if a["kind"]==0:
        return render(scene,EYE,angles,where,a["color"])[0]
    rgb,depth,_=render(scene,EYE,angles)
    rays=RAYS@rotation(angles).T
    h=hit_poly(rays,EYE,where,a["kind"])
    visible=h<depth
    shade=(.72+.08*np.cos(h[visible]*3))[:,None]
    rgb[visible]=np.rint(np.clip(a["color"]*shade,0,255)).astype(np.uint8)
    return rgb


def package(rows,rgb,source_hash):
    eye=np.array([[[eye_at(a,t,d) for t in range(T0,LATE+1)] for d in DELAYS] for a in rows],np.float32)
    out={x:np.array([a[x] for a in rows]) for x in ("sigma","level","kind","distractor","micro","moved","parent","start","turn","target","step","err_cmd","err_eye")}
    out.update(rgb=rgb,eye=eye,command=np.array([a["turn"]+a["err_cmd"] for a in rows],np.float32),
               room_fingerprint=np.asarray(source_hash),
               frame_times=np.array([-1,SWEEP] if rgb.shape[1]==2 else list(range(-1,SWEEP+1))))
    return out


def validate(a,split):
    n=len(a["moved"])
    assert a["rgb"].shape in ((n,2,H,W,3),(n,7,H,W,3))
    assert a["eye"].shape==(n,5,LATE-T0+1,2)
    assert np.isfinite(a["eye"]).all()
    assert np.array_equal(np.linalg.norm(a["step"],axis=-1)>1e-5,a["moved"].astype(bool))
    for parent in np.unique(a["parent"]):
        pair=np.flatnonzero(a["parent"]==parent)
        if a["micro"][pair[0]]:
            assert len(pair)==1 and abs(np.linalg.norm(a["turn"][pair[0]])-.5)<1e-6
            continue
        assert len(pair)==2 and a["moved"][pair].tolist()==[0,1]
        for k in ("eye","command","target","sigma","level","err_cmd","err_eye"):
            assert np.array_equal(a[k][pair[0]],a[k][pair[1]])
        assert np.array_equal(a["rgb"][pair[0],0],a["rgb"][pair[1],0])
        assert not np.array_equal(a["rgb"][pair[0],-1],a["rgb"][pair[1],-1])
    for k,d in enumerate(DELAYS):
        hold_len=LATE-T0+1 if d<0 else d-T0
        assert np.max(np.abs(a["eye"][:,k,:hold_len]-a["start"][:,None]))<1e-6
    if split=="holdout4":
        assert len({(s,m,y) for s,m,y in zip(a["sigma"],a["level"],a["moved"])})==24


def save_shard(path,a):
    temp=path.with_suffix(".part")
    with temp.open("wb") as stream:
        np.savez_compressed(stream,**a)
    temp.replace(path)
