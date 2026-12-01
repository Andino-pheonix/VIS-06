"""VIS-05 paired causal detector with independently observed eye and command paths."""
import time
from pathlib import Path
from datetime import datetime
import numpy as np
import torch
from torch import nn
from torch.nn import functional as fn

from e2_data import DELAYS,T0,EARLY,LATE,read,sha
from render_dataset import RAYS,CX,CY,F
from calibrate import pick_threshold

SEEDS=(0,1,2)
VARIANTS=("full","zero","shuffled")
STAGES=(EARLY,LATE)
BATCH=96
EPOCHS=16
CP=Path("checkpoints")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def rotation(angles):
    yaw,pitch=(angles.float()*np.pi/180.).unbind(-1)
    c,s,d,t=yaw.cos(),yaw.sin(),pitch.cos(),pitch.sin()
    return torch.stack((c,-s*t,s*d,torch.zeros_like(c),d,t,-s,-c*t,c*d),-1).unflatten(-1,(3,3))


def warp(pre,base,end,camera_rays=None):
    b,_,h,w=pre.shape
    r=(torch.as_tensor(RAYS,device=pre.device) if camera_rays is None else camera_rays).reshape(1,h*w,3)
    rays=r @ (rotation(end).transpose(-1,-2)@rotation(base))
    x=CX+F*rays[...,0]/rays[...,2]
    y=CY-F*rays[...,1]/rays[...,2]
    g=torch.stack(((x+.5)*2/w-1,(y+.5)*2/h-1),-1).reshape(b,h,w,2)
    vis=((x>=1)&(x<=w-2)&(y>=1)&(y<=h-2)).reshape(b,1,h,w)
    return fn.grid_sample(pre,g,align_corners=False,padding_mode="border"),vis


class Detector(nn.Module):
    def __init__(self):
        super().__init__()
        self.register_buffer("camera_rays",torch.from_numpy(RAYS),persistent=False)
        self.camera_scale=RAYS.shape[1]//64
        self.cnn=nn.Sequential(nn.Conv2d(15,16,5,2,2),nn.SiLU(),
                 nn.Conv2d(16,24,3,2,1),nn.SiLU(),nn.Conv2d(24,32,3,2,1),nn.SiLU())
        self.readout=nn.Sequential(nn.Linear(64+15+6,64),nn.SiLU(),nn.Linear(64,32),nn.SiLU(),nn.Linear(32,1))

    def forward(self,pre,post,old,eye,command,available,time_frac,details=False):
        pre,post=(a.permute(0,3,1,2).float()/255. for a in (pre,post))
        eye_warp,em=warp(pre,old,eye,self.camera_rays)
        cmd_warp,cm=warp(pre,old,old+command,self.camera_rays)
        pairs=((post-pre), (post-eye_warp)*em, (post-cmd_warp)*cm)
        feature=self.cnn(torch.cat((pre,post,*pairs),1))
        v=torch.cat((feature.mean((2,3)),feature.amax((2,3))),1)
        energy=[]
        my,mx=6*self.camera_scale,8*self.camera_scale
        top_counts=tuple(k*self.camera_scale**2 for k in (4,12,25,50,100))
        for pair in pairs:
            patch=pair[:,:,my:-my,mx:-mx].abs().mean(1).flatten(1)
            if self.camera_scale==1:
                energy.extend(patch.topk(k,dim=1).values.mean(1) for k in top_counts)
            else:
                largest=patch.topk(top_counts[-1],dim=1).values
                energy.extend(largest[:,:k].mean(1) for k in top_counts)
        hint=torch.cat(((eye-old)/20.,command/20.,available[:,None],time_frac[:,None]),1)
        out=self.readout(torch.cat((v,4*torch.stack(energy,1),hint),1))[:,0]
        if not details:
            return out
        ce=pairs[2].abs().mean(1)
        ee=pairs[1].abs().mean(1)
        central=torch.zeros_like(ee)
        central[:,my:-my,mx:-mx]=1
        heat=torch.where(((command.abs().sum(-1)>0)&((eye-old).norm(dim=1)<.6*command.norm(dim=1)))[:,None,None],ce,ee)
        return out,heat*central


def matched_donor(a,seed):
    # Rotate entire command vectors across different physical parents within
    # the same noise/design stratum; the two labels in a pair share a donor.
    rng=np.random.default_rng(seed)
    rows=len(a["moved"])
    donor=np.arange(rows)
    keys=np.stack([a[k] for k in ("sigma","kind","distractor","micro")],axis=1)
    parents=np.column_stack((a["scene_id"],a["parent"]))
    for sub in np.unique(keys,axis=0):
        group=np.flatnonzero((keys==sub).all(1))
        parent,ix=np.unique(parents[group],axis=0,return_index=True)
        ids=group[ix]
        if len(ids)<=1:
            continue
        orbit=rng.permutation(len(ids))
        replacement={tuple(parents[ids[i]]):ids[j] for i,j in zip(orbit,np.roll(orbit,1))}
        for n in group:
            donor[n]=replacement[tuple(parents[n])]
            assert np.any(parents[n]!=parents[donor[n]])
    return donor


FIELDS=("rgb","eye","command","sigma","level","kind","distractor","micro","moved","parent","start","turn","target","step","err_cmd","err_eye")


def read_bank(manifest):
    records=read(manifest)["rooms"]
    cols={k:[] for k in FIELDS}
    ids=[]
    for index,a in enumerate(records):
        path=manifest.parent/a["file"]
        assert sha(path)==a["sha256"]
        with np.load(path,allow_pickle=False) as source:
            for k in FIELDS:
                cols[k].append(source[k])
            ids.extend([index]*len(source["moved"]))
    return dict(scene_id=np.asarray(ids),**{k:np.concatenate(v) for k,v in cols.items()})


class DeviceBank:
    def __init__(self,arrays,device="cuda"):
        self.arrays=arrays
        self.device=device
        self.data={k:torch.as_tensor(arrays[k],device=device) for k in ("rgb","eye","command","moved")}
        self.donors={s:torch.as_tensor(matched_donor(arrays,0xDF27+s),device=device) for s in SEEDS}

    def inputs(self,idx,delay,stage,variant,seed):
        ix,d,k=(torch.as_tensor(a,device=self.device) for a in (idx,delay,stage))
        x=self.data
        cmd=x["command"][ix]
        if variant=="zero":
            cmd=torch.zeros_like(cmd)
        if variant=="shuffled":
            cmd=x["command"][self.donors[seed][ix]]
        return (x["rgb"][ix,0],x["rgb"][ix,-1],x["eye"][ix,d,-1-T0],
                x["eye"][ix,d,k-T0],cmd,(d!=len(DELAYS)-1).float(),((k-EARLY)/(LATE-EARLY)).float())


def auc(x,y):
    d=x[y,None]-x[~y][None,:]
    return float((d>0).mean()+.5*(d==0).mean())


@torch.inference_mode()
def predict(model,b,v,s):
    n=len(b.arrays["moved"])
    out=np.empty((len(STAGES),len(DELAYS),n),np.float32)
    for q,k in enumerate(STAGES):
        for j in range(len(DELAYS)):
            for start in range(0,n,BATCH):
                take=np.arange(start,min(n,start+BATCH))
                x=b.inputs(take,np.full(len(take),j),np.full(len(take),k),v,s)
                out[q,j,take]=model(*x).sigmoid().cpu().numpy()
    return out


def fit(train,dev,v,s,on_epoch=None):
    CP.mkdir(exist_ok=True)
    path=CP/f"{v}_{s}.pt"
    torch.manual_seed(s)
    net=Detector().cuda()
    opt=torch.optim.AdamW(net.parameters(),lr=.0018,weight_decay=.0005)
    history=[]
    key=dict(source=sha(Path(__file__)),variant=v,seed=s)
    if path.exists():
        state=torch.load(path,map_location="cuda",weights_only=True)
        assert state["key"]==key
        net.load_state_dict(state["model"])
        opt.load_state_dict(state["optimizer"])
        history=state["history"]
    labels=dev.arrays["moved"].astype(bool)
    gate=(dev.arrays["scene_id"]>=8)&(dev.arrays["sigma"]==0)
    n=len(train.arrays["moved"])
    for epoch in range(len(history)+1,EPOCHS+1):
        tick=time.perf_counter()
        rng=np.random.default_rng(np.random.SeedSequence([50531,s,epoch]))
        # Cycle all five delay levels for every physical trial in five epochs.
        d=(np.arange(n)+epoch+s)%len(DELAYS)
        k=np.asarray(STAGES)[rng.integers(0,2,n)]
        indexes=rng.permutation(n)
        net.train()
        losses=[]
        for start in range(0,n,BATCH):
            ix=indexes[start:start+BATCH]
            x=train.inputs(ix,d[ix],k[ix],v,s)
            y=train.data["moved"][ix].float()
            opt.zero_grad(set_to_none=True)
            pred=net(*x)
            loss=fn.binary_cross_entropy_with_logits(pred,y)
            loss.backward()
            opt.step()
            losses.append(loss.detach())
        net.eval()
        pred=predict(net,dev,v,s)
        dev_auc=auc(pred[-1,0,gate],labels[gate])
        loss=float(torch.stack(losses).mean())
        history.append(dict(epoch=epoch,loss=loss,pure_auc=dev_auc,seconds=time.perf_counter()-tick))
        staging=path.with_suffix(".part")
        torch.save(dict(key=key,history=history,model=net.state_dict(),optimizer=opt.state_dict()),staging)
        staging.replace(path)
        if on_epoch is not None:
            on_epoch(history[-1])
        
        if epoch%4==0 or epoch==EPOCHS:
            print(v,s,epoch,f"loss={loss:.4f}",f"dev-pure-AUC={dev_auc:.4f}",flush=True)
    return dict(variant=v,seed=s,file=path.name,sha256=sha(path),history=history),predict(net,dev,v,s)
