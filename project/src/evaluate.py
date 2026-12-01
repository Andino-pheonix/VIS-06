"""Generate sealed holdout shards, open once, and persist inference for CPU replay."""
import csv
import gc
import hashlib
import json
from pathlib import Path
from time import perf_counter

from train import ROOT, RESULTS, LOG, now, read, write, design, render_split, split_check, report
import numpy as np
import torch
import e2_data as data
import e2_model as model

SPLITS=("holdout_factorial","holdout_interference")
PRED=RESULTS/"predictions"


@torch.inference_mode()
def inference(net, bank, variant, seed):
    n=len(bank.arrays["moved"])
    logits=np.empty((len(model.STAGES),len(data.DELAYS),n),np.float32)
    prob=np.empty_like(logits)
    for q,stage in enumerate(model.STAGES):
        for j in range(len(data.DELAYS)):
            for start in range(0,n,model.BATCH):
                idx=np.arange(start,min(n,start+model.BATCH))
                inputs=bank.inputs(idx,np.full(len(idx),j),np.full(len(idx),stage),variant,seed)
                values=net(*inputs)
                logits[q,j,idx]=values.cpu().numpy()
                prob[q,j,idx]=values.sigmoid().cpu().numpy()
    return logits,prob


def cache_split(p,split,catalog,models,selection,update):
    manifest=ROOT/"data"/split/"manifest.json"
    bank=model.DeviceBank(model.read_bank(manifest))
    shape=(2,3,2,len(data.DELAYS),len(bank.arrays["moved"]))
    logits=np.empty(shape,np.float32)
    prob=np.empty_like(logits)
    for record in models:
        variant,seed=record["variant"],record["seed"]
        v=p["variants"].index(variant)
        s=p["train_seeds"].index(seed)
        net=model.Detector().cuda().eval()
        state=torch.load(RESULTS/"checkpoints"/record["file"],map_location="cuda",weights_only=True)
        net.load_state_dict(state["model"])
        del state
        logits[v,s],prob[v,s]=inference(net,bank,variant,seed)
        del net
        update("holdout evaluating",split=split,variant=variant,seed=seed)
    cols={key:bank.arrays[key] for key in ("scene_id","moved","distractor","micro","kind","sigma","level","turn","parent")}
    ids=np.asarray([r["room_id"] for r in catalog["rooms"]])
    cuts=np.asarray([selection["thresholds"][k] for k in p["readouts"]],np.float64)
    # Compare after coercing the thresholds to score dtype, as in E2's scalar NumPy comparison.
    pred=prob>=cuts.astype(prob.dtype)[None,None,:,None,None]
    arrays=dict(logit=logits,prob=prob,decision=pred,room_id=ids[cols["scene_id"]],delays=np.asarray(data.DELAYS),
                model=np.asarray(p["variants"]),seeds=np.asarray(p["train_seeds"]),
                readouts=np.asarray(list(p["readouts"])),thresholds=cuts,**cols)
    data.save_shard(PRED/f"{split}.npz",arrays)
    path=PRED/f"{split}.csv"
    with path.open("x",encoding="utf-8",newline="") as out:
        wr=csv.writer(out)
        wr.writerow(["room_id","trial","parent","target_moved","blue_moved","micro","kind","sigma_index","level",
                     "yaw_deg","pitch_deg","delay","readout","network","seed","logit","probability","decision"])
        for v,s,q,j in np.ndindex(*shape[:-1]):
            for i in range(shape[-1]):
                wr.writerow([arrays["room_id"][i],i,int(cols["parent"][i]),int(cols["moved"][i]),
                             int(cols["distractor"][i]),int(cols["micro"][i]),int(cols["kind"][i]),
                             int(cols["sigma"][i]),int(cols["level"][i]),*map(float,cols["turn"][i]),
                             data.DELAYS[j],arrays["readouts"][q],arrays["model"][v],int(arrays["seeds"][s]),
                             float(logits[v,s,q,j,i]),float(prob[v,s,q,j,i]),int(pred[v,s,q,j,i])])
    return {path.name:data.sha(path),(PRED/f"{split}.npz").name:data.sha(PRED/f"{split}.npz")}


def main():
    started=perf_counter()
    torch.set_num_threads(4)
    torch.backends.cudnn.allow_tf32=True
    lock=RESULTS/"holdout_opened.json"
    if lock.exists():
        raise RuntimeError("Holdout was already opened; use score_cache.py")
    p,f=design()
    valid=read(RESULTS/"dev_validity.json")
    selection=read(RESULTS/"selection_freeze.json")
    assert valid["passed"] and len(valid["rows"])==6 and all(row["passed"] for row in valid["rows"])
    training=RESULTS/"training_runs.json"
    assert selection["prereg_sha256"]==f["sha256"]
    assert selection["validity_sha256"]==data.sha(RESULTS/"dev_validity.json")
    assert selection["training_sha256"]==data.sha(training)
    records=read(training)["runs"]
    assert {(r["variant"],r["seed"]) for r in records}=={(v,s) for v in p["variants"] for s in p["train_seeds"]}
    model_hashes={r["file"]:data.sha(RESULTS/"checkpoints"/r["file"]) for r in records}
    assert all(model_hashes[r["file"]]==r["sha256"] for r in records)
    def update(phase,**extra):
        report(started,phase,completed_runs=6,**extra)
    catalogs={s:read(ROOT/"data"/s/"manifest.json") for s in ("train","dev")}
    for s in SPLITS:
        manifest=ROOT/"data"/s/"manifest.json"
        catalogs[s]=read(manifest) if manifest.exists() else render_split(p,s,update)
    check=split_check(p,catalogs)
    write(ROOT/"data/split_check.json",check)
    held={s:check["splits"][s]["manifest_sha256"] for s in SPLITS}
    prepared=LOG/"s2_sealed_holdout_preparation.json"
    if prepared.exists():
        seal=read(prepared)
        assert seal["manifest_hashes"]==held and seal["prereg_sha256"]==f["sha256"]
    write(RESULTS/"holdout_data_seal.json",dict(sealed_at=now(),manifests=held))
    # Atomic exclusive lock is written before loading any holdout image into the evaluator.
    write(lock,dict(opened_at=now(),pass_number=1,prereg_sha256=f["sha256"],models=model_hashes,
                    selection_sha256=data.sha(RESULTS/"selection_freeze.json"),holdout_manifests=held),exclusive=True)
    PRED.mkdir(exist_ok=True)
    mdigests={}
    score_start=perf_counter()
    for split in SPLITS:
        assert data.sha(ROOT/"data"/split/"manifest.json")==held[split]
        mdigests.update(cache_split(p,split,catalogs[split],records,selection,update))
        gc.collect()
        torch.cuda.empty_cache()
    write(RESULTS/"holdout_completed.json",dict(completed_at=now(),pass_number=1,lock_sha256=data.sha(lock),
          scores_sha256=mdigests,evaluation_s=perf_counter()-score_start,elapsed_s=perf_counter()-started),exclusive=True)
    update("holdout cached; recompute pending")


if __name__=="__main__":
    main()
