"""Serve the VIS-06 course demo. Live scores use newly generated rooms only."""
import argparse
import base64
from dataclasses import dataclass
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import socket
from threading import Lock, Timer
from time import perf_counter
import webbrowser

DIR = Path(__file__).resolve().parent
ROOT = DIR.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["VIS06_WIDTH"] = "512"
for name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[name] = "1"

try:
    import numpy as np
    import torch
    from PIL import Image
    import e2_data as data
    import e2_model as model
    import render_dataset as camera
except ModuleNotFoundError as error:
    print(f"缺少演示依赖：{error.name}。请按 README 的「交互演示」安装。", file=sys.stderr)
    raise SystemExit(2) from None


DELAY_OPTIONS = (0, 6, -1)
TIMELINE = tuple(range(-1, data.EARLY + 1))
INPUT_TIMES = (-1, data.SWEEP)
MODEL_SEED = 0
MAX_BATCH = 80
DEFAULT = {"room": 1, "yaw": 12, "red": True, "blue": False, "delay": 6}


def checked_int(value, lower, upper, name):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{name} 必须是 {lower} 至 {upper} 之间的整数。")
    return value


@dataclass(frozen=True)
class Settings:
    room: int
    yaw: int
    red: bool
    blue: bool
    delay: int

    @classmethod
    def parse(cls, body):
        try:
            room, yaw, red, blue, delay = (body[k] for k in DEFAULT)
        except KeyError as error:
            raise ValueError("设置不完整。") from error
        if type(red) is not bool or type(blue) is not bool or type(delay) is not int or delay not in DELAY_OPTIONS:
            raise ValueError("目标、干扰或眼位延迟设置无效。")
        return cls(checked_int(room, 1, 1_000_000, "房间号"),
                   checked_int(yaw, -18, 18, "扫视转角"), red, blue, delay)


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def write_json(path, value):
    path.write_bytes(json_bytes(value) + b"\n")


class Demo:
    def __init__(self, device, audit_dir=None):
        self.device = device
        self.audit_dir = audit_dir
        self.lock = Lock()
        self.batch_room = 1
        self.threshold = np.float32(data.read(ROOT / "artifacts/selection_freeze.json")["thresholds"]["early"])
        checks = data.read(DIR / "demo_seeds.json")
        self.seeds = checks["demo_seeds"]
        design = data.read(ROOT / "artifacts/VIS-06_prereg.json")
        registered = {name: row["seed"] for name, row in design["rooms"].items()}
        if (checks["vis06_registered_room_seeds"] != registered
                or set(self.seeds.values()) & set(registered.values())
                or len(set(self.seeds.values())) != len(self.seeds)):
            raise ValueError("演示种子与冻结房间划分冲突。")
        self.frozen = self.frozen_summary()
        torch.set_num_threads(4)
        hashes = data.read(ROOT / "artifacts/holdout_opened.json")["models"]
        self.networks = {}
        for variant in ("full", "zero"):
            filename = f"{variant}_{MODEL_SEED}.pt"
            path = ROOT / "artifacts/checkpoints" / filename
            if data.sha(path) != hashes[filename]:
                raise ValueError(f"权重的 SHA-256 校验失败：{filename}")
            network = model.Detector().to(device).eval()
            network.load_state_dict(torch.load(path, map_location="cpu", weights_only=True)["model"])
            self.networks[variant] = network

    def frozen_summary(self):
        archive = data.read(ROOT / "artifacts/main_test.json")
        test = archive["confirmatory"]["metric_dprime_interaction"]
        trap = archive["prespecified_auxiliary"]["blue_only"]
        accuracy = archive["prespecified_auxiliary"]["factorial"]["early"]["-1"]["aggregate"]
        return {
            "missing_accuracy": {mode: accuracy[mode]["metric_accuracy"]["metric_value"] for mode in ("full", "zero")},
            "effect": test["metric_value"], "ci": test["metric_ci95"],
            "rooms": archive["metric_factorial_rooms"], "trials": archive["metric_factorial_trials"],
            "trap_trials": trap["metric_trials"],
            "trap_accuracy": {
                str(delay): {mode: trap["metrics"]["early"][str(delay)]["aggregate"][mode]
                             ["metric_accuracy"]["metric_value"] for mode in ("full", "zero")}
                for delay in DELAY_OPTIONS
            },
        }

    def render_case(self, namespace, settings):
        seed = self.seeds[namespace]
        scene = data.room(seed, settings.room)
        # Take the spherical blue-distractor scenario so both balls can be shown.
        case = next(row for row in data.specs(seed, settings.room, "holdout5")
                    if row["kind"] == 0 and row["distractor"] and row["moved"] == settings.red)
        case = dict(case)
        case["turn"] = np.asarray([settings.yaw, 0], dtype=np.float32)
        if not settings.blue:
            case["nuisance_step"] = np.zeros_like(case["nuisance_step"])
        frames = np.stack([data.render_program(scene, case, t) for t in INPUT_TIMES])
        return scene, case, frames

    @lru_cache(maxsize=16)
    def interactive(self, room, yaw, red, blue):
        return self.render_case("interactive", Settings(room, yaw, red, blue, 0))

    def prepare(self, settings):
        return self.interactive(settings.room, settings.yaw, settings.red, settings.blue)

    def preview(self, settings):
        started = perf_counter()
        scene, case, frames = self.prepare(settings)
        facing = np.array([case["start"] + data.progress(t) * case["turn"] for t in TIMELINE])
        directions = np.array([camera.rotation(angles)[:, 2] for angles in facing])
        display_times = tuple(range(-1, data.SWEEP + 1))
        projected = [camera.project(camera.EYE + directions, camera.EYE, facing[TIMELINE.index(t)]).tolist()
                     for t in display_times]

        def encode_frame(frame):
            stream = io.BytesIO()
            Image.fromarray(frame).save(stream, format="PNG", compress_level=2)
            return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")

        # Only these two cached endpoint arrays are passed to the detector.
        sweep = [frames[0], *(data.render_program(scene, case, t) for t in range(data.SWEEP)), frames[1]]
        fixed_case = dict(case, turn=np.zeros_like(case["turn"]))
        if not settings.yaw:
            fixed = None  # Both cameras already have the same fixed pose.
        elif not (settings.red or settings.blue):
            fixed = []  # Same starting pixels throughout when nothing in the room moves.
        else:
            fixed = [encode_frame(data.render_program(scene, fixed_case, t)) for t in display_times[1:]]
        fixed_tracks = []
        for name, step in (("target", "step"), ("nuisance", "nuisance_step")):
            if np.any(case[step]):
                centers = np.array([case[name] + data.progress(t) * case[step] for t in display_times])
                fixed_tracks.append({"kind": name,
                                     "points": camera.project(centers, camera.EYE, case["start"]).tolist()})
        return {
            "frames": [encode_frame(frame) for frame in sweep], "fixed_after_start": fixed,
            "fixed_tracks": fixed_tracks, "display_times": display_times,
            "input_times": INPUT_TIMES, "timeline": TIMELINE, "readout": data.EARLY,
            "gaze_path_px": projected, "fovea_px": float(camera.F * np.tan(np.deg2rad(2))),
            "yaw": facing[:, 0].tolist(), "horizontal_fov": camera.CAM["horizontal_fov_deg"],
            "room_width": float(scene[0][0]), "room_depth": float(scene[0][2]),
            "objects": [[float(center[0]), float(center[2]), float(radius)] for center, radius, _ in scene[3]],
            "balls": [{"x": float(case[name][0]), "z": float(case[name][2]),
                       "dx": float(case[change][0]), "moved": bool(np.linalg.norm(case[change]) > 0)} for name, change in
                      (("target", "step"), ("nuisance", "nuisance_step"))],
            "preview_ms": (perf_counter() - started) * 1000,
        }

    @torch.inference_mode()
    def infer(self, cases, rgb, delay, audit=False):
        packed = data.package(cases, rgb, "")
        packed["scene_id"] = np.arange(len(cases))
        bank = model.DeviceBank(packed, device=self.device)
        take = np.arange(len(cases))
        delays = np.full(len(cases), data.DELAYS.index(delay))
        stages = np.full(len(cases), data.EARLY)
        scores, tapped = {}, {}
        clock = perf_counter()
        with self.lock:
            for mode, network in self.networks.items():
                args = bank.inputs(take, delays, stages, mode, MODEL_SEED)
                hook = None
                if audit:
                    def capture_input(_layer, actual_args):
                        tapped[mode] = np.stack([arg[0].detach().cpu().numpy().copy() for arg in actual_args[:2]])
                    hook = network.register_forward_pre_hook(capture_input)
                try:
                    scores[mode] = network(*args).sigmoid().cpu().numpy()
                finally:
                    if hook is not None:
                        hook.remove()
            elapsed_ms = (perf_counter() - clock) * 1000
            if audit and self.audit_dir and not (self.audit_dir / "network_inputs.npz").exists():
                self.audit_dir.mkdir(parents=True, exist_ok=True)
                np.savez_compressed(self.audit_dir / "network_inputs.npz",
                                    render_rgb=rgb[0], full=tapped["full"], zero=tapped["zero"])
        return scores, elapsed_ms

    def score(self, settings):
        _, case, frames = self.prepare(settings)
        audit = self.audit_dir is not None and settings == Settings.parse(DEFAULT)
        scores, ms = self.infer([case], frames[None], settings.delay, audit)
        return {
            "truth": bool(case["moved"]), "threshold": float(self.threshold), "inference_ms": ms,
            "results": {name: {"probability": float(values[0]), "moved": bool(values[0] >= self.threshold)}
                        for name, values in scores.items()},
        }

    def batch(self, settings, count):
        with self.lock:
            start = self.batch_room
            self.batch_room += count
        began = perf_counter()
        trap, hit = [], {variant: [] for variant in self.networks}
        # Include every movement combination. Start with the blue-only condition.
        combinations = ((False, True), (True, False), (False, False), (True, True))
        for offset in range(0, count, 8):
            cases, frames, expected = [], [], []
            for i in range(offset, min(offset + 8, count)):
                red, blue = combinations[i % len(combinations)]
                _, case, rgb = self.render_case("batch", Settings(start + i, settings.yaw, red, blue, settings.delay))
                cases.append(case)
                frames.append(rgb)
                expected.append(red)
                trap.append(blue and not red)
            scores, _ = self.infer(cases, np.stack(frames), settings.delay)
            for mode, probabilities in scores.items():
                hit[mode].extend((probabilities >= self.threshold) == np.asarray(expected))
        mask = np.asarray(trap)
        return {
            "trials": count, "trap_trials": int(mask.sum()), "rooms": [start, start + count - 1],
            "yaw": settings.yaw, "delay": settings.delay, "wall_ms": (perf_counter() - began) * 1000,
            "metrics": {mode: {"accuracy": float(np.mean(correct)),
                               "trap_accuracy": float(np.asarray(correct)[mask].mean())}
                        for mode, correct in hit.items()},
        }


class Handler(BaseHTTPRequestHandler):
    # The demo needs only these three static assets.
    assets = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
              "/app.js": ("app.js", "text/javascript")}

    def send_content(self, body, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/info":
            demo = self.server.demo
            self.send_content(json_bytes({"default": DEFAULT, "device": demo.device,
                                          "frozen": demo.frozen}), "application/json")
        elif self.path in self.assets:
            name, mime = self.assets[self.path]
            self.send_content((DIR / name).read_bytes(), mime)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path not in ("/api/preview", "/api/score", "/api/batch"):
            self.send_error(404)
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("请以 JSON 发送设置。")
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 4096:
                raise ValueError("设置大小无效。")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("设置格式无效。")
            settings = Settings.parse(body)
            demo = self.server.demo
            if self.path == "/api/preview":
                result = demo.preview(settings)
            elif self.path == "/api/score":
                result = demo.score(settings)
            else:
                result = demo.batch(settings, checked_int(body.get("count"), 4, MAX_BATCH, "轮数"))
            self.send_content(json_bytes(result), "application/json")
        except ValueError as error:
            self.send_content(json_bytes({"error": str(error)}), "application/json", 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            print(repr(error), file=sys.stderr)
            self.send_content(json_bytes({"error": "演示计算失败，请查看启动窗口。"}), "application/json", 500)


class DemoServer(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--audit-dir", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("当前环境没有可用的 CUDA，请使用默认 CPU。")
    if args.audit_dir:
        args.audit_dir = args.audit_dir.resolve()
        if not args.audit_dir.is_relative_to(ROOT / "_archive" / "demo_verify"):
            parser.error("输入核对只能写入 _archive/demo_verify。")
    try:
        demo = Demo(args.device, args.audit_dir)
    except (FileNotFoundError, ValueError) as error:
        parser.exit(2, f"无法打开演示数据：{error}\n")
    for port in range(8770, 8870):
        try:
            server = DemoServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        parser.exit(2, "本机未找到空闲的演示端口。\n")
    server.demo = demo
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"VIS-06 演示已就绪：{url} ({args.device.upper()})", flush=True)
    if not args.no_browser:
        Timer(.15, webbrowser.open, args=(url,)).start()
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

