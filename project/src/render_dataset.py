"""Pinhole eye camera and procedural VIS-06 rooms."""
import hashlib
import os
import numpy as np

CAM = {"horizontal_fov_deg": 64}
W = int(os.environ.get("VIS06_WIDTH", "512"))
if W not in (64, 256, 512):
    raise ValueError("VIS06_WIDTH must be 64, 256 or 512")
H = W * 3 // 4
CX, CY = (W - 1) / 2, (H - 1) / 2
F = (W/2) / np.tan(np.deg2rad(CAM["horizontal_fov_deg"]/2))
Y, X = np.indices((H,W), dtype=np.float32)
RAYS = np.stack(((X-CX)/F, (CY-Y)/F, np.ones_like(X)), axis=-1)
TARGET_RADIUS = 0.25
EYE = np.array([0., 1.5, 0.], dtype=np.float32)
ROOM_LOW = np.array([-4.8, 0., -2.], np.float32)


def rotation(angles):
    """Camera to world rotation, x right, y up, z forward."""
    yaw, pitch = np.deg2rad(angles)
    c, s = np.cos(yaw), np.sin(yaw)
    d, t = np.cos(pitch), np.sin(pitch)
    return np.array([[c, -s*t, s*d], [0, d, t], [-s, -c*t, c*d]], np.float32)


def project(points, origin, angles):
    cam = (points-origin) @ rotation(angles)
    return np.stack((CX+F*cam[..., 0]/cam[..., 2],
                     CY-F*cam[..., 1]/cam[..., 2]), axis=-1)


def room(seed, index):
    rng = np.random.default_rng(np.random.SeedSequence([seed, index, 0]))
    bound = np.array([4.8, rng.uniform(2.8, 3.8), rng.uniform(5.7, 8.5)], np.float32)
    phases = rng.uniform(0, 6.28, (3, 3)).astype(np.float32)
    colors = np.array([[142, 150, 161], [116, 104, 92], [150, 159, 166]], np.float32)
    colors += rng.uniform(-25, 25, colors.shape)
    objects = []
    for side in (-1, 1):
        for _ in range(4):
            center = np.array([side*rng.uniform(0.94, 2.4), rng.uniform(0.35, 1.72),
                               rng.uniform(1.65, 5.3)], np.float32)
            col = rng.uniform([65, 91, 90], [211, 216, 200]).astype(np.float32)
            objects.append((center, rng.uniform(0.17, 0.43), col))
    return bound, phases, colors, objects


def room_hash(scene):
    digest = hashlib.sha256()
    for array in scene[:3]:
        digest.update(array.tobytes())
    for center, radius, color in scene[3]:
        digest.update(center.tobytes())
        digest.update(np.float64(radius).tobytes())
        digest.update(color.tobytes())
    return digest.hexdigest()


def sphere_hit(rays, origin, center, radius):
    offset = center - origin
    a = (rays*rays).sum(axis=-1)
    b = rays @ offset
    disc = b*b-a*(offset @ offset-radius*radius)
    depth = (b-np.sqrt(np.maximum(disc, 0)))/a
    return np.where((disc >= 0) & (depth > 0), depth, np.inf)


def render(scene, origin, angles, target=None, target_color=None):
    rays = RAYS @ rotation(angles).T
    bound, phases, colors, objects = scene
    far_wall = np.where(rays >= 0, bound, ROOM_LOW)
    times = np.divide(far_wall-origin, rays, out=np.full_like(rays, np.inf),
                      where=np.abs(rays) > 1e-8)
    axis = times.argmin(axis=-1)
    depth = times.min(axis=-1)
    hit = origin + rays * depth[..., None]
    wall_texture = 13*np.sin((hit * [2.6, 2.3, 1.9]+phases[axis]).sum(axis=-1))
    wall_texture += 6*np.sin(hit[..., 0]*5.0)*np.sin(hit[..., 2]*4.0+hit[..., 1]*4.0)
    rgb = colors[axis] + wall_texture[..., None]
    object_id = np.zeros((H,W), np.uint8)
    if target is not None:
        objects = [*objects, (target, TARGET_RADIUS, target_color)]
    for index, (center, radius, color) in enumerate(objects, start=1):
        hit_depth = sphere_hit(rays, origin, center, radius)
        mask = hit_depth < depth
        normal = (origin + rays[mask]*hit_depth[mask,None]-center)/radius
        shade = np.clip(normal @ np.array([-.4,.6,-.65]), -.6, 1)
        pattern = .08*np.sin(11*normal[:,0]+7*normal[:,1])
        rgb[mask] = color*(.74+.24*shade+pattern)[:,None]
        depth[mask] = hit_depth[mask]
        object_id[mask] = 255 if index > len(scene[3]) else index
    return np.clip(np.rint(rgb),0,255).astype(np.uint8), depth, object_id
