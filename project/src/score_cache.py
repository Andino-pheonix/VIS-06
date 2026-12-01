"""Recompute VIS-06 from held-out prediction caches on CPU."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import NormalDist
from time import perf_counter

for name in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
    os.environ[name]="1"

import numpy as np

from run_config import ARTIFACTS, ROOT, run_directory


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RoomBootstrap:
    def __init__(self, scene, repeats, seed):
        self.scene=scene
        self.n=len(np.unique(scene))
        draw=np.random.default_rng(seed).integers(self.n,size=(repeats,self.n))
        self.weights=np.zeros((repeats+1,self.n),dtype=np.float64)
        self.weights[0]=1
        np.add.at(self.weights,(np.arange(1,repeats+1)[:,None],draw),1)
        maxclass=int(np.bincount(scene).max())*self.n
        self.z=np.zeros((maxclass+1,maxclass+1),dtype=np.float64)
        normal=NormalDist()
        for n in range(maxclass+1):
            self.z[n,:n+1]=[normal.inv_cdf((i+.5)/(n+1)) for i in range(n+1)]

    def metrics(self, decision, label, subset):
        counts=np.array([np.bincount(self.scene,weights=c&subset,minlength=self.n)
                         for c in (decision&label,decision&~label,~decision&~label,~decision&label)]).T
        tp,fp,tn,fn=(self.weights @ counts).astype(int).T
        yes,no=tp+fn,fp+tn
        dprime=self.z[yes,tp]-self.z[no,fp] if (yes>0).all() and (no>0).all() else None
        return dict(dprime=dprime,accuracy=(tp+tn)/(yes+no),fpr=fp/no if (no>0).all() else None)


def summary(v):
    if v is None:
        return None
    return dict(metric_value=float(v[0]),metric_ci95=[float(x) for x in np.percentile(v[1:],[2.5,97.5])])


def load(split, ledger, folder=ARTIFACTS):
    path=folder/f"{split}.npz"
    observed=sha(path)
    if observed!=ledger["scores_sha256"][path.name]:
        raise ValueError(f"Prediction checksum mismatch: {path}")
    with np.load(path,allow_pickle=False) as data:
        arrays={k:data[k] for k in data.files}
    restored=arrays["prob"]>=arrays["thresholds"].astype(np.float32)[None,None,:,None,None]
    if not np.array_equal(arrays["decision"],restored):
        raise ValueError("Saved decisions do not match frozen thresholds")
    return arrays


def aggregate(a,boot,subset):
    data={}
    for q,stage in enumerate(a["readouts"]):
        data[str(stage)]={}
        for j,d in enumerate(a["delays"]):
            seq={}
            per_seed={}
            raw={}
            for v,variant in enumerate(a["model"]):
                rows=[boot.metrics(pr,a["moved"].astype(bool),subset) for pr in a["decision"][v,:,q,j]]
                combined={k:np.mean([r[k] for r in rows],axis=0) if rows[0][k] is not None else None for k in rows[0]}
                seq[str(variant)]={f"metric_{k}":summary(series) for k,series in combined.items()}
                per_seed[str(variant)]={str(int(s)):{f"metric_{k}":summary(series) for k,series in row.items()}
                                       for s,row in zip(a["seeds"],rows)}
                raw[str(variant)]=rows
            data[str(stage)][str(d)]=dict(aggregate=seq,per_seed=per_seed)
            yield str(stage),str(d),data[str(stage)][str(d)],raw


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write",type=Path,help="Optional report destination")
    args=parser.parse_args()
    start=perf_counter()
    run = run_directory()
    RESULTS = run / "results"
    FOLDER = run / "prereg"
    PRED = RESULTS / "predictions"
    ledger=read(RESULTS/"holdout_completed.json")
    lock=RESULTS/"holdout_opened.json"
    assert ledger["pass_number"]==1 and ledger["lock_sha256"]==sha(lock)
    p=read(FOLDER/"VIS-06_prereg.json")
    assert read(lock)["prereg_sha256"]["VIS-06_prereg.json"]==sha(FOLDER/"VIS-06_prereg.json")
    bootstrap=p["primary"]["bootstrap"]
    split="holdout_factorial"
    a=load(split,ledger,PRED)
    boot=RoomBootstrap(a["scene_id"],bootstrap["replicates"],bootstrap["seed"])
    other,curves,contrasts={},{},{}
    for stage,d,cell,raw in aggregate(a,boot,np.ones(len(a["moved"]),bool)):
        curves.setdefault(stage,{})[d]=cell
        contrasts[(stage,d)]=np.asarray([f["dprime"]-z["dprime"] for f,z in zip(raw["full"],raw["zero"])])
    for stage in curves:
        interactions={}
        for d in ("3","6","10","-1"):
            each=contrasts[(stage,d)]-contrasts[(stage,"0")]
            point=summary(each.mean(axis=0))
            points={str(s):summary(vec) for s,vec in zip(p["train_seeds"],each)}
            interactions[d]=dict(metric_dprime_interaction=point,per_seed=points,
                                all_seed_positive=bool((each[:,0]>0).all()))
        other[stage]=interactions
    primary=other["early"]["-1"]
    point=primary["metric_dprime_interaction"]
    primary["passed"]=bool(point["metric_value"]>0 and point["metric_ci95"][0]>0 and primary["all_seed_positive"])
    primary["opposite_to_vis05"]=bool(point["metric_value"]<0)
    primary["metric_vis05_reference"]=p["primary"]["reference_vis05"]
    b=load("holdout_interference",ledger,PRED)
    nuisance=RoomBootstrap(b["scene_id"],bootstrap["replicates"],bootstrap["seed"])
    tables={}
    subsets={"all":np.ones(len(b["moved"]),bool),
             "blue_only":b["distractor"].astype(bool)&~b["moved"].astype(bool),
             "static_micro":b["micro"].astype(bool)}
    for kind,name in enumerate(("sphere","cube","diamond")):
        subsets[f"blue_only_{name}"]=subsets["blue_only"]&(b["kind"]==kind)
        subsets[f"target_{name}"]=(~b["micro"].astype(bool))&(b["kind"]==kind)
    for name, subset in subsets.items():
        stats={}
        if not subset.any():
            continue
        for stage,d,cell,_ in aggregate(b,nuisance,subset):
            stats.setdefault(stage,{})[d]=cell
        tables[name]=dict(metric_trials=int(subset.sum()),metrics=stats)
    factor_grid={}
    for ns,sigma in enumerate(p["noise_sigma_deg"]):
        for nv,move in enumerate(p["target_movement_m"]):
            subset=(a["sigma"]==ns)&(a["level"]==nv)
            stats={}
            for stage,d,cell,_ in aggregate(a,boot,subset):
                stats.setdefault(stage,{})[d]=cell
            factor_grid[f"{sigma}deg_{move}m"]=dict(metric_trials=int(subset.sum()),metrics=stats)
    tables["factor_grid"]=factor_grid
    result=dict(id="VIS-06",opened_at=read(lock)["opened_at"],completed_at=ledger["completed_at"],
                metric_bootstrap_replicates=bootstrap["replicates"],metric_factorial_rooms=boot.n,
                metric_factorial_trials=len(a["moved"]),metric_interference_rooms=nuisance.n,
                metric_interference_trials=len(b["moved"]),metric_thresholds=dict(zip(p["readouts"],a["thresholds"].tolist())),
                confirmatory=primary,prespecified_auxiliary=dict(factorial=curves,interactions=other,
                 blue_only=tables.pop("blue_only")),exploratory=tables,cache_sha256=ledger["scores_sha256"])
    if args.write:
        if not args.write.resolve().is_relative_to(run) or args.write.exists():
            raise SystemExit("--write must be a new file inside the selected run")
        args.write.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps(primary,ensure_ascii=False,indent=2))
    print(f"Prediction-only recompute: {perf_counter()-start:.3f} s")


if __name__=="__main__":
    main()
