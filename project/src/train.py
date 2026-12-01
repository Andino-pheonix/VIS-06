"""VIS-06 preregistered generation and development-only training."""
import gc
import json
import os
from pathlib import Path
import subprocess
from datetime import datetime
from time import perf_counter

from run_config import ARTIFACTS, ROOT as REPO, run_directory

ROOT = run_directory()
LOG = ROOT/"logs"
RESULTS = ROOT/"results"
PREREG = ROOT/"prereg"
os.environ["VIS06_WIDTH"] = "512"
for name in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
    os.environ[name]="1"

import numpy as np
import torch
import e2_data as data
import e2_model as model


def now():
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path,value,exclusive=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    if exclusive:
        with path.open("x",encoding="utf-8") as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
            stream.write("\n")
    else:
        data.dump(path,value)


def design():
    f=read(PREREG/"freeze.json")
    for name, digest in f["sha256"].items():
        if data.sha(PREREG/name)!=digest:
            raise RuntimeError(f"Preregistration changed: {name}")
    p=read(PREREG/"VIS-06_prereg.json")
    assert p["dimensions"]==[data.W,data.H]
    assert p["batch_size"]==model.BATCH and p["epochs"]==model.EPOCHS
    assert tuple(p["delays"])==data.DELAYS and tuple(p["readouts"].values())==model.STAGES
    return p,f


def gpu_used():
    try:
        return int(subprocess.check_output(["nvidia-smi","--id=0","--query-gpu=memory.used",
                                            "--format=csv,noheader,nounits"],text=True,timeout=5).strip())
    except (ValueError,OSError,subprocess.SubprocessError):
        return None


def report(start,phase,**fields):
    write(LOG/"s2_progress.json",dict(phase=phase,updated_at=now(),elapsed_s=perf_counter()-start,
        torch_peak_mib=torch.cuda.max_memory_allocated()/2**20,nvidia_smi_used_mib=gpu_used(),**fields))


def render_split(p, split, update):
    spec=p["rooms"][split]
    kind={"holdout_factorial":"holdout4","holdout_interference":"holdout5"}.get(split,split)
    folder=ROOT/"data"/split
    folder.mkdir(parents=True,exist_ok=True)
    if (folder/"manifest.json").exists():
        raise FileExistsError(folder/"manifest.json")
    started=now()
    tick=perf_counter()
    records=[]
    for i in range(spec["rooms"]):
        seed=spec["seed"]
        scene=data.room(seed,i)
        cases=data.specs(seed,i,kind)
        rgb=np.asarray([[data.render_program(scene,c,t) for t in (-1,data.SWEEP)] for c in cases])
        fingerprint=data.room_hash(scene)
        packed=data.package(cases,rgb,fingerprint)
        data.validate(packed,kind)
        path=folder/f"{split}-{i:03d}.npz"
        data.save_shard(path,packed)
        records.append(dict(file=path.name,room_id=f"{seed}:{i}",fingerprint=fingerprint,sha256=data.sha(path),trials=len(cases)))
        if (i+1)%4==0:
            update("rendering",split=split,rooms_done=i+1,rooms_total=spec["rooms"])
    trials=sum(r["trials"] for r in records)
    assert trials==spec["trials"]
    catalog=dict(split=split,seed=spec["seed"],rooms=records,trials=trials,started_at=started,finished_at=now(),
                 elapsed_s=perf_counter()-tick)
    write(folder/"manifest.json",catalog,exclusive=True)
    return catalog


def split_check(p,catalogs):
    historic = read(REPO / "demo/demo_seeds.json")["demo_fingerprints"].values()
    assert len({p["rooms"][s]["seed"] for s in p["rooms"]})==len(p["rooms"])
    seen_ids=set()
    seen_fingerprints={fingerprint for group in historic for fingerprint in group}
    checked_fingerprints = len(seen_fingerprints)
    totals={}
    for split, manifest in catalogs.items():
        ids={r["room_id"] for r in manifest["rooms"]}
        fingerprints={r["fingerprint"] for r in manifest["rooms"]}
        n=p["rooms"][split]["rooms"]
        if len(ids)!=n or len(fingerprints)!=n or ids & seen_ids or fingerprints & seen_fingerprints:
            raise ValueError(f"Room overlap: {split}")
        seen_ids.update(ids)
        seen_fingerprints.update(fingerprints)
        totals[split]=dict(rooms=n,trials=manifest["trials"],manifest_sha256=data.sha(ROOT/"data"/split/"manifest.json"))
    return dict(checked_at=now(),disjoint=True,demo_fingerprints_checked=checked_fingerprints,splits=totals)


def freeze_new_run():
    template = ARTIFACTS / "VIS-06_prereg.json"
    archive = read(ARTIFACTS / "holdout_opened.json")
    if data.sha(template) != archive["prereg_sha256"][template.name]:
        raise RuntimeError("Public protocol checksum mismatch")
    official = read(template)
    demo = read(REPO / "demo/demo_seeds.json")
    excluded = ({row["seed"] for row in official["rooms"].values()}
                | set(demo["demo_seeds"].values())
                | set(demo["historical_and_pilot_seeds_checked"]))
    try:
        base = int(os.environ["VIS06_ROOM_SEED"])
    except (KeyError, ValueError):
        raise SystemExit("请设置 VIS06_ROOM_SEED 为新实验的整数起始种子。") from None
    if not 1 <= base <= 2**32 - 4 or set(range(base, base + 4)) & excluded:
        raise SystemExit("请选择与正式、历史及演示房间错开的种子。")
    if ROOT.exists():
        raise SystemExit("训练需要一个尚不存在的 runs/ 子目录。")
    ROOT.mkdir(parents=True, exist_ok=False)
    for offset, spec in enumerate(official["rooms"].values()):
        spec["seed"] = base + offset
    design_path = PREREG / template.name
    write(design_path, official, exclusive=True)
    write(PREREG / "freeze.json",
          {"frozen_at": now(), "sha256": {template.name: data.sha(design_path)}},
          exclusive=True)


def main():
    start=perf_counter()
    torch.set_num_threads(4)
    torch.backends.cudnn.allow_tf32=True
    if not torch.cuda.is_available():
        raise SystemExit("完整训练需要 CUDA 版 PyTorch 和可用的 NVIDIA 显卡。")
    freeze_new_run()
    p,f=design()
    write(LOG/"s2_train_started.json",dict(started_at=now(),prereg_sha256=f["sha256"]),exclusive=True)
    if (RESULTS/"holdout_opened.json").exists():
        raise RuntimeError("Holdout already opened")
    def update(phase,**fields):
        report(start,phase,**fields)
    try:
        catalogs={s:render_split(p,s,update) for s in ("train","dev")}
        write(ROOT/"data/split_check.json",split_check(p,catalogs))
        update("loading development and training")
        model.CP=RESULTS/"checkpoints"
        model.CP.mkdir(parents=True,exist_ok=True)
        train,dev=(model.DeviceBank(model.read_bank(ROOT/"data"/s/"manifest.json")) for s in ("train","dev"))
        full=[]
        runs=[]
        for v in p["variants"]:
            for seed in p["train_seeds"]:
                tick=perf_counter()
                torch.cuda.reset_peak_memory_stats()
                check=lambda row: update("training",variant=v,seed=seed,completed_runs=len(runs),**row)
                record,pred=model.fit(train,dev,v,seed,check)
                record.update(seconds=perf_counter()-tick,peak_mib=torch.cuda.max_memory_allocated()/2**20,
                              smi_used_mib=gpu_used())
                runs.append(record)
                if v=="full":
                    full.append(pred)
                write(RESULTS/"training_runs.json",dict(runs=runs,checkpoints="checkpoints",updated_at=now()))
                update("run complete",completed_runs=len(runs),variant=v,seed=seed,loss=record["history"][-1]["loss"])
                del pred
                gc.collect()
        gate=[dict(variant=r["variant"],seed=r["seed"],metric_auc=r["history"][-1]["pure_auc"],
                   passed=r["history"][-1]["pure_auc"]>=p["validity"]["roc_auc_min"]) for r in runs]
        passed=all(r["passed"] for r in gate)
        write(RESULTS/"dev_validity.json",dict(rows=gate,passed=passed,recorded_at=now(),rooms=list(range(8,16)),
              threshold=p["validity"]["roc_auc_min"]),exclusive=True)
        if not passed:
            update("blocked: development gate",completed_runs=len(runs),validity=gate)
            raise SystemExit("开发集未通过有效性门槛。")
        cal=dev.arrays["scene_id"]<8
        y=dev.arrays["moved"][cal].astype(bool)
        thresholds={name:model.pick_threshold(np.stack(full)[:,q][:,:,cal].reshape(-1),
                    np.tile(y,3*len(data.DELAYS)))[0] for q,name in enumerate(p["readouts"])}
        write(RESULTS/"selection_freeze.json",dict(frozen_at=now(),thresholds=thresholds,prereg_sha256=f["sha256"],
              training_sha256=data.sha(RESULTS/"training_runs.json"),validity_sha256=data.sha(RESULTS/"dev_validity.json"),
              elapsed_s=perf_counter()-start),exclusive=True)
        update("development frozen",completed_runs=len(runs),thresholds=thresholds)
    except BaseException as exc:
        update("failed: develop",error=repr(exc))
        raise


if __name__=="__main__":
    main()
