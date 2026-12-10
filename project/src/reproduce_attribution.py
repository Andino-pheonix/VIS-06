"""Reproduce the exploratory attribution ladder, stress tests, and hybrid local refinement.

Implements the complete prior-generation (64x48) untrained attribution pipeline described in
Section 4 of REPORT.md without external dependencies:
  1. Untrained attribution ladder: raw frame difference, noisy-command geometry,
     background-strip visual rotation estimation, and oracle rotation geometry (Top-K=100).
  2. Stress-test generator across 6 perturbations paired with an unperturbed control:
     camera translation (small/large), low wall texture (25%/0%), background-strip
     distractors (masked at scoring time with oracle sanity check), and large saccades
     beyond the global search bounds (+-18 deg yaw, +-8 deg pitch).
  3. Command-anchored local visual refinement (+-5 deg around noisy command) with
     residual-normalized sharpness and background-loss fallback gates calibrated on dev rooms.

Modes:
  --mode quick (default): fast CPU verification on 4 eval rooms (96 trials/condition) +
                          schema/value check of artifacts/prior_gen_attribution.json (~10s).
  --mode full           : full 12 dev + 32 eval rooms (768 trials/condition) matching the
                          archived untrained ladder (raw/command/visual/oracle) and stress protocol.
"""
from __future__ import annotations

import argparse
from itertools import product
import json
import math
from pathlib import Path
from statistics import NormalDist
import time

import numpy as np
import torch
from torch.nn import functional as fn

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
NORMAL = NormalDist()

# 64x48 prior-generation pinhole eye camera constants (FOV 64 deg horizontal)
H, W = 48, 64
CX, CY = (W - 1) / 2.0, (H - 1) / 2.0
F = (W / 2.0) / np.tan(np.deg2rad(64.0 / 2.0))
_Y, _X = np.indices((H, W), dtype=np.float32)
RAYS = np.stack(((_X - CX) / F, (CY - _Y) / F, np.ones_like(_X)), axis=-1)
EYE = np.array([0.0, 1.5, 0.0], dtype=np.float32)
ROOM_LOW = np.array([-4.8, 0.0, -2.0], dtype=np.float32)
TARGET_RADIUS = 0.25

SIG = (0.0, 0.5, 1.0, 2.0)
MOVE = (0.14, 0.24, 0.36)
TOP_K = 100
SATURATION = 0.12
COARSE = tuple(product(range(-18, 19, 2), range(-8, 9, 2)))
REFINEMENT = (1.0, 0.5, 0.25)
LIMITS = (18.0, 8.0)
LOCAL_RADIUS = 5.0
LOCAL_COARSE = tuple(product(range(-5, 6, 1), range(-5, 6, 1)))
LOCAL_REFINE = (0.5, 0.25)
BATCH = 6

LADDER_DEV_SEED, LADDER_EVAL_SEED = 25121001, 25121002
STRESS_DEV_SEED, STRESS_EVAL_SEED = 25121011, 25121012


def output_path(arg: Path) -> Path:
    path = arg.resolve()
    protected = (ARTIFACTS, ROOT / "figures", ROOT / "_archive")
    if any(path.is_relative_to(folder.resolve()) for folder in protected):
        raise ValueError("Choose an output directory outside artifacts, figures, and _archive")
    return path


def rot_np(angles: np.ndarray) -> np.ndarray:
    yaw, pitch = np.deg2rad(angles)
    c, s = np.cos(yaw), np.sin(yaw)
    d, t = np.cos(pitch), np.sin(pitch)
    return np.array([[c, -s * t, s * d], [0.0, d, t], [-s, -c * t, c * d]], dtype=np.float32)


def rot_torch(angles: torch.Tensor) -> torch.Tensor:
    yaw, pitch = (angles.float() * np.pi / 180.0).unbind(-1)
    c, s, d, t = yaw.cos(), yaw.sin(), pitch.cos(), pitch.sin()
    return torch.stack((c, -s * t, s * d, torch.zeros_like(c), d, t, -s, -c * t, c * d), -1).unflatten(-1, (3, 3))


def warp(pre: torch.Tensor, base: torch.Tensor, end: torch.Tensor):
    b, _, h, w = pre.shape
    r = torch.as_tensor(RAYS, device=pre.device).reshape(1, h * w, 3)
    rays = r @ (rot_torch(end).transpose(-1, -2) @ rot_torch(base))
    x = CX + F * rays[..., 0] / rays[..., 2]
    y = CY - F * rays[..., 1] / rays[..., 2]
    g = torch.stack(((x + 0.5) * 2.0 / w - 1.0, (y + 0.5) * 2.0 / h - 1.0), -1).reshape(b, h, w, 2)
    vis = ((x >= 1) & (x <= w - 2) & (y >= 1) & (y <= h - 2)).reshape(b, 1, h, w)
    return fn.grid_sample(pre, g, align_corners=False, padding_mode="border"), vis


def room(seed: int, index: int):
    rng = np.random.default_rng(np.random.SeedSequence([seed, index, 0]))
    bound = np.array([4.8, rng.uniform(2.8, 3.8), rng.uniform(5.7, 8.5)], np.float32)
    phases = rng.uniform(0, 6.28, (3, 3)).astype(np.float32)
    colors = np.array([[142, 150, 161], [116, 104, 92], [150, 159, 166]], np.float32)
    colors += rng.uniform(-25, 25, colors.shape)
    objects = []
    for side in (-1, 1):
        for _ in range(4):
            center = np.array([side * rng.uniform(0.94, 2.4), rng.uniform(0.35, 1.72), rng.uniform(1.65, 5.3)], np.float32)
            col = rng.uniform([65, 91, 90], [211, 216, 200]).astype(np.float32)
            objects.append((center, rng.uniform(0.17, 0.43), col))
    return bound, phases, colors, objects


def sphere_hit(rays: np.ndarray, origin: np.ndarray, center: np.ndarray, radius: float) -> np.ndarray:
    offset = center - origin
    a = (rays * rays).sum(axis=-1)
    b = rays @ offset
    disc = b * b - a * (offset @ offset - radius * radius)
    depth = (b - np.sqrt(np.maximum(disc, 0.0))) / a
    return np.where((disc >= 0.0) & (depth > 0.0), depth, np.inf)


def render(scene, origin: np.ndarray, angles: np.ndarray, target: np.ndarray, target_color: np.ndarray,
           *, wall_tex_scale: float = 1.0, extra_spheres=()) -> np.ndarray:
    rays = RAYS @ rot_np(angles).T
    bound, phases, colors, objects = scene
    far_wall = np.where(rays >= 0, bound, ROOM_LOW)
    times = np.divide(far_wall - origin, rays, out=np.full_like(rays, np.inf), where=np.abs(rays) > 1e-8)
    axis = times.argmin(axis=-1)
    depth = times.min(axis=-1)
    hit = origin + rays * depth[..., None]
    wall_texture = 13.0 * np.sin((hit * [2.6, 2.3, 1.9] + phases[axis]).sum(axis=-1))
    wall_texture += 6.0 * np.sin(hit[..., 0] * 5.0) * np.sin(hit[..., 2] * 4.0 + hit[..., 1] * 4.0)
    rgb = colors[axis] + (wall_tex_scale * wall_texture)[..., None]
    all_objs = [*objects, *extra_spheres, (target, TARGET_RADIUS, target_color)]
    for center, radius, color in all_objs:
        hit_depth = sphere_hit(rays, origin, center, radius)
        mask = hit_depth < depth
        if np.any(mask):
            normal = (origin + rays[mask] * hit_depth[mask, None] - center) / radius
            shade = np.clip(normal @ np.array([-0.4, 0.6, -0.65]), -0.6, 1.0)
            pattern = 0.08 * np.sin(11.0 * normal[:, 0] + 7.0 * normal[:, 1])
            rgb[mask] = color * (0.74 + 0.24 * shade + pattern)[:, None]
            depth[mask] = hit_depth[mask]
    return np.clip(np.rint(rgb), 0, 255).astype(np.uint8)


def rng_for(seed: int, room_id: int, stream: int, index: int):
    return np.random.default_rng(np.random.SeedSequence([seed, room_id, stream, index]))


def generate_bank(seed: int, n_rooms: int, cond: str = "control") -> dict:
    records, rgb_est, rgb_score = [], [], []
    for room_idx in range(n_rooms):
        sc = room(seed, room_idx)
        parents = [(s, j) for s in range(len(SIG)) for j in range(len(MOVE))]
        for parent, (sigma, level) in enumerate(parents):
            g = rng_for(seed, room_idx, 17, parent)
            cmd_rng = rng_for(seed, room_idx, 21, parent)
            sg = rng_for(seed, room_idx, 91 if cond != "strip_masked" else 109, parent)
            start = g.uniform([-4, -2], [4, 2]).astype(np.float32)
            turn = (g.uniform([8, 2], [14, 3.5]) * g.choice([-1, 1], 2)).astype(np.float32)
            target = g.uniform([-0.22, 1.33, 2.70], [0.22, 1.74, 3.35]).astype(np.float32)
            color = g.uniform([185, 65, 62], [251, 139, 117]).astype(np.float32)
            direction = g.uniform(0, 2 * np.pi)
            step = (MOVE[level] * np.array([np.cos(direction), np.sin(direction), 0.0])).astype(np.float32)
            err_cmd = cmd_rng.normal(0, SIG[sigma], 2).astype(np.float32)

            origin_pre, origin_post = EYE.copy(), EYE.copy()
            wall_scale = 1.0
            extra_pre, extra_post = (), ()

            if cond == "trans_small":
                origin_post = EYE + (sg.uniform([0.10, 0.015, 0.02], [0.18, 0.035, 0.06]) * sg.choice([-1, 1], 3)).astype(np.float32)
            elif cond == "trans_large":
                origin_post = EYE + (sg.uniform([0.22, 0.03, 0.05], [0.38, 0.07, 0.14]) * sg.choice([-1, 1], 3)).astype(np.float32)
            elif cond == "lowtex_25":
                wall_scale = 0.25
            elif cond == "lowtex_00":
                wall_scale = 0.0
            elif cond == "strip_masked":
                mid_r = rot_np(start + 0.5 * turn)
                d_up = RAYS[9, 32] @ mid_r.T
                d_dn = RAYS[38, 32] @ mid_r.T
                d_up /= np.linalg.norm(d_up)
                d_dn /= np.linalg.norm(d_dn)
                right_axis = np.array([1.0, 0.0, 0.0], np.float32) @ mid_r.T
                shift_vec = (float(sg.choice([-1.0, 1.0])) * sg.uniform(0.55, 0.85) * right_axis).astype(np.float32)
                c_up = EYE + 2.55 * d_up - 0.5 * shift_vec
                c_dn = EYE + 2.55 * d_dn - 0.5 * shift_vec
                extra_pre = ((c_up, 0.42, np.array([35.0, 195.0, 245.0], np.float32)),
                             (c_dn, 0.42, np.array([235.0, 215.0, 55.0], np.float32)))
                extra_post = ((c_up + shift_vec, 0.42, np.array([35.0, 195.0, 245.0], np.float32)),
                              (c_dn + shift_vec, 0.42, np.array([235.0, 215.0, 55.0], np.float32)))
            elif cond == "large_turn":
                start = sg.uniform([-2.0, -1.0], [2.0, 1.0]).astype(np.float32)
                if parent % 2 == 0:
                    turn = np.array([sg.uniform(20.0, 25.0) * sg.choice([-1.0, 1.0]),
                                     sg.uniform(2.0, 3.5) * sg.choice([-1.0, 1.0])], np.float32)
                else:
                    turn = np.array([sg.uniform(8.0, 14.0) * sg.choice([-1.0, 1.0]),
                                     sg.uniform(9.5, 12.5) * sg.choice([-1.0, 1.0])], np.float32)
                mid_ray = np.array([0.0, 0.0, 1.0], np.float32) @ rot_np(start + 0.5 * turn).T
                target = (EYE + float(sg.uniform(2.75, 3.30)) * mid_ray
                          + sg.uniform([-0.15, -0.12, 0.0], [0.15, 0.12, 0.0]).astype(np.float32)).astype(np.float32)

            pre_s = render(sc, origin_pre, start, target, color, wall_tex_scale=wall_scale)
            ps_s = render(sc, origin_post, start + turn, target, color, wall_tex_scale=wall_scale)
            pm_s = render(sc, origin_post, start + turn, target + step, color, wall_tex_scale=wall_scale)
            if cond == "strip_masked":
                pre_e = render(sc, origin_pre, start, target, color, extra_spheres=extra_pre)
                ps_e = render(sc, origin_post, start + turn, target, color, extra_spheres=extra_post)
                pm_e = render(sc, origin_post, start + turn, target + step, color, extra_spheres=extra_post)
            else:
                pre_e, ps_e, pm_e = pre_s, ps_s, pm_s

            rgb_est.extend(((pre_e, ps_e), (pre_e, pm_e)))
            rgb_score.extend(((pre_s, ps_s), (pre_s, pm_s)))
            for moved in (0, 1):
                records.append({"room": room_idx, "moved": moved, "sigma": sigma,
                                "start": start, "turn": turn, "command": turn + err_cmd})

    out = {k: np.asarray([r[k] for r in records]) for k in ("room", "moved", "sigma", "start", "turn", "command")}
    out["rgb_est"] = np.asarray(rgb_est, dtype=np.uint8)
    out["rgb_score"] = np.asarray(rgb_score, dtype=np.uint8)
    return out


def bg_mask(device: torch.device) -> torch.Tensor:
    bg = torch.zeros((1, 1, H, W), dtype=torch.bool, device=device)
    bg[:, :, 4:16:2, 4:W - 4:2] = True
    bg[:, :, 32:44:2, 4:W - 4:2] = True
    return bg


def reg_cost(pre, post, base, end_cands, bg):
    b, c = end_cands.shape[:2]
    rp, rq = pre.repeat_interleave(c, 0), post.repeat_interleave(c, 0)
    rb = base.repeat_interleave(c, 0)
    tr, valid = warp(rp, rb, end_cands.reshape(-1, 2))
    valid = valid & bg
    overlap = valid.sum((1, 2, 3))
    cost = ((tr - rq).abs().clamp(max=SATURATION) * valid).sum((1, 2, 3)) / overlap.clamp(min=1)
    return cost.masked_fill(overlap < bg.sum() / 2, float("inf")).reshape(b, c)


@torch.inference_mode()
def estimate_global(pre: torch.Tensor, post: torch.Tensor):
    bg = bg_mask(pre.device)
    gp, gq = pre.mean(1, keepdim=True), post.mean(1, keepdim=True)
    pool = torch.tensor(COARSE, dtype=torch.float32, device=pre.device)[None].expand(len(pre), -1, -1)
    rows = torch.arange(len(pre), device=pre.device)
    zero = torch.zeros((len(pre), 2), dtype=torch.float32, device=pre.device)
    lim = torch.tensor(LIMITS, device=pre.device)
    for step in (*REFINEMENT, None):
        cost = reg_cost(gp, gq, zero, pool, bg)
        best = pool[rows, cost.argmin(1)]
        if step is None:
            break
        offs = torch.tensor(list(product((-step, 0.0, step), repeat=2)), device=pre.device)
        pool = (best[:, None] + offs).clamp(min=-lim, max=lim)
    return best


@torch.inference_mode()
def estimate_local(pre: torch.Tensor, post: torch.Tensor, old: torch.Tensor, cmd: torch.Tensor):
    bg = bg_mask(pre.device)
    gp, gq = pre.mean(1, keepdim=True), post.mean(1, keepdim=True)
    rows = torch.arange(len(pre), device=pre.device)
    lo, hi = cmd - LOCAL_RADIUS, cmd + LOCAL_RADIUS
    pool = cmd[:, None] + torch.tensor(LOCAL_COARSE, dtype=torch.float32, device=pre.device)[None]
    for step in (*LOCAL_REFINE, None):
        cost = reg_cost(gp, gq, old, old[:, None] + pool, bg)
        idx = cost.argmin(1)
        best, best_cost = pool[rows, idx], cost[rows, idx]
        if step is None:
            break
        offs = torch.tensor(list(product((-step, 0.0, step), repeat=2)), device=pre.device)
        pool = (best[:, None] + offs).clamp(min=lo[:, None], max=hi[:, None])
    probes = torch.cat([cmd[:, None], best[:, None] + torch.tensor([[-1, 0], [1, 0], [0, -1], [0, 1]], dtype=torch.float32)[None]], dim=1)
    pc = reg_cost(gp, gq, old, old[:, None] + probes, bg)
    sharp = pc[:, 1:].min(dim=1).values - best_cost
    bad = ~torch.isfinite(best_cost) | ~torch.isfinite(sharp)
    return (torch.where(bad[:, None], cmd, best),
            torch.where(bad, torch.ones_like(best_cost), best_cost),
            pc[:, 0],
            torch.where(bad, torch.zeros_like(sharp), sharp))


def auc_score(scores: np.ndarray, truth: np.ndarray) -> float:
    pos, neg = scores[truth], scores[~truth]
    delta = pos[:, None] - neg[None, :]
    return float(((delta > 0).sum() + 0.5 * (delta == 0).sum()) / (len(pos) * len(neg)))


def topk_score(err: torch.Tensor, valid: torch.Tensor) -> np.ndarray:
    box = (slice(6, -6), slice(8, -8))
    mask = valid[:, 0].cpu().numpy()
    vals = err.mean(1).cpu().numpy()
    out = np.empty(len(vals), dtype=np.float64)
    for i, (e, m) in enumerate(zip(vals, mask, strict=True)):
        elig = e[box][m[box]]
        out[i] = float(np.partition(elig, -TOP_K)[-TOP_K:].mean()) if len(elig) >= TOP_K else float(elig.mean())
    return out


def rel_err_deg(est: torch.Tensor, old: torch.Tensor, turn: torch.Tensor, zero_base: bool = False) -> np.ndarray:
    ref = rot_torch(old + turn).transpose(-1, -2) @ rot_torch(old)
    pred = rot_torch(est).transpose(-1, -2) if zero_base else (rot_torch(old + est).transpose(-1, -2) @ rot_torch(old))
    return torch.rad2deg(torch.acos((((pred * ref).sum((-1, -2)) - 1.0) / 2.0).clamp(-1.0, 1.0))).numpy()


@torch.inference_mode()
def evaluate_bank(bank: dict, tau_rel_sharp: float = 0.342, tau_cost: float = 0.03485) -> dict:
    n = len(bank["moved"])
    scores = {k: np.zeros(n, dtype=np.float64) for k in ("raw", "command_geometry", "visual_geometry", "oracle_geometry", "hybrid_v2_geometry")}
    vis_err, hyb_err, fb_flags = np.zeros(n), np.zeros(n), np.zeros(n, dtype=bool)
    for s in range(0, n, BATCH):
        sl = slice(s, s + BATCH)
        re = torch.as_tensor(bank["rgb_est"][sl]).permute(0, 1, 4, 2, 3).float() / 255.0
        rs = torch.as_tensor(bank["rgb_score"][sl]).permute(0, 1, 4, 2, 3).float() / 255.0
        old = torch.as_tensor(bank["start"][sl], dtype=torch.float32)
        turn = torch.as_tensor(bank["turn"][sl], dtype=torch.float32)
        cmd = torch.as_tensor(bank["command"][sl], dtype=torch.float32)

        vg = estimate_global(re[:, 0], re[:, 1])
        lb, bc, cc, sh = estimate_local(re[:, 0], re[:, 1], old, cmd)
        accept = ((sh / bc.clamp(min=1e-4)) >= tau_rel_sharp) & (bc <= tau_cost) & (bc <= cc)
        hc = torch.where(accept[:, None], lb, cmd)

        vis_err[sl] = rel_err_deg(vg, old, turn, zero_base=True)
        hyb_err[sl] = rel_err_deg(hc, old, turn, zero_base=False)
        fb_flags[sl] = (~accept).numpy()

        scores["raw"][sl] = topk_score((rs[:, 1] - rs[:, 0]).abs(), torch.ones_like(rs[:, 0, :1], dtype=torch.bool))
        for name, (b_a, e_a) in (
            ("command_geometry", (old, old + cmd)),
            ("visual_geometry", (torch.zeros_like(vg), vg)),
            ("oracle_geometry", (old, old + turn)),
            ("hybrid_v2_geometry", (old, old + hc)),
        ):
            al, va = warp(rs[:, 0], b_a, e_a)
            scores[name][sl] = topk_score((rs[:, 1] - al).abs(), va)

    truth = bank["moved"].astype(bool)
    return {
        "n_trials": n,
        "visual_error_median_deg": round(float(np.median(vis_err)), 4),
        "hybrid_error_median_deg": round(float(np.median(hyb_err)), 4),
        "hybrid_fallback_pct": round(float(100.0 * fb_flags.mean()), 2),
        "auc": {k: round(auc_score(v, truth), 4) for k, v in scores.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("quick", "full"), default="quick")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "repro_out")
    args = parser.parse_args()
    dest = output_path(args.output_dir)
    dest.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)

    t0 = time.perf_counter()
    archived = json.loads((ARTIFACTS / "prior_gen_attribution.json").read_text(encoding="utf-8-sig"))
    n_rooms = 4 if args.mode == "quick" else 32

    # 1. Attribution ladder (raw, noisy command geometry, visual geometry, oracle geometry, hybrid v2 geometry)
    ladder_bank = generate_bank(LADDER_EVAL_SEED, n_rooms, "control")
    ladder_res = evaluate_bank(ladder_bank)

    # 2. Stress conditions paired with control (large_turn, lowtex_00, strip_masked, trans_small)
    stress_conds = ("control", "large_turn", "lowtex_00", "strip_masked", "trans_small") if args.mode == "quick" else (
        "control", "large_turn", "lowtex_25", "lowtex_00", "strip_masked", "trans_small", "trans_large"
    )
    stress_res = {c: evaluate_bank(generate_bank(STRESS_EVAL_SEED, n_rooms, c)) for c in stress_conds}

    report = {
        "mode": args.mode,
        "rooms_per_condition": n_rooms,
        "trials_per_condition": n_rooms * 24,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "archived_reference_file": "artifacts/prior_gen_attribution.json",
        "archived_ladder_auc": {k: archived["ladder"][k]["auc"] for k in ("raw", "command_geometry", "visual_geometry", "oracle_geometry")},
        "reproduced_ladder": ladder_res,
        "reproduced_stress": stress_res,
    }
    if args.mode == "full":
        diffs = {k: abs(ladder_res["auc"][k] - archived["ladder"][k]["auc"])
                 for k in ("raw", "command_geometry", "visual_geometry", "oracle_geometry")}
        report["full_ladder_max_abs_diff"] = round(max(diffs.values()), 6)
        report["full_ladder_matches_archive"] = max(diffs.values()) <= 5e-4

    out_file = dest / "attribution_repro.json"
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
