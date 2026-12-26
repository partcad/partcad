#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A run as an animated glTF: each body a node, its geometry once, its poses an animation (docs/design/export-and-render.md, 4.5).

What 'pc qual sim render -t glb' writes of a run whose plugin writes its poses,
and what the 3D view plays: three.js plays a glTF's animations, and the view
loads glTF already. A rigid-body run is small in it - poses, not geometry: each
body's triangles are written once, in the body's own frame, and each frame adds
a position and an orientation per body that moved.

The nodes are PartCAD's units and axes - millimetres, Z up - under one root node
that turns them into glTF's, metres and Y up, the way PartCAD's own glTF export
turns them ('(x, z, -y) / 1000'). A body is a node at its pose where the run
starts, and its animation moves it from frame to frame, linearly; what belongs
to no body - what is welded to the world - and a ground plane the engine added
are nodes that do not move. No credit line and no legend: a glb is no picture
(5.3).
"""

import json
import math
import os
import struct
import sys

import numpy as np

sys.path.append(os.path.dirname(__file__))
import raster_scene  # noqa: E402

# glTF's own numbers (section 5 of the specification).
FLOAT = 5126
UNSIGNED_INT = 5125
ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963
TRIANGLES = 4

# Z up and millimetres, as PartCAD has them, into Y up and metres: a quarter
# turn back about X and a thousandth.
ROOT_ROTATION = [-math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5)]
ROOT_SCALE = [0.001, 0.001, 0.001]

# How finely the bodies are tessellated: as for a picture this many pixels across.
PIXELS = 1024


class _Buffer:
    """The binary chunk, laid out as views and accessors are added."""

    def __init__(self):
        self.data = bytearray()
        self.views = []
        self.accessors = []

    def add(self, array, component, kind, target=None, bounds=False) -> int:
        """'array' as an accessor of 'kind' ('SCALAR', 'VEC3', ...): its index."""
        array = np.ascontiguousarray(array)
        self.data += b"\0" * (-len(self.data) % 4)
        offset = len(self.data)
        self.data += array.tobytes()
        view = {"buffer": 0, "byteOffset": offset, "byteLength": array.nbytes}
        if target is not None:
            view["target"] = target
        self.views.append(view)
        rows = array.reshape(len(array), -1)
        accessor = {"bufferView": len(self.views) - 1, "componentType": component, "count": len(array), "type": kind}
        if bounds and len(array):
            accessor["min"] = [float(v) for v in rows.min(axis=0)]
            accessor["max"] = [float(v) for v in rows.max(axis=0)]
        self.accessors.append(accessor)
        return len(self.accessors) - 1


def _material(group) -> dict:
    """A glTF material of a group as 'appearance' answers it: its colour, and its finish where one is said."""
    parsed = raster_scene.parse_color(group[0]) or ((0xC0, 0xC0, 0xC0), 1.0)
    rgb, alpha = parsed
    linear = raster_scene.srgb_to_linear(np.array(rgb, dtype=np.float64) / 255.0)
    pbr = {"baseColorFactor": [float(c) for c in linear] + [float(alpha)], "metallicFactor": 0.0}
    finish = group[4] if len(group) > 4 else None
    if finish is not None:
        roughness, metallic = (tuple(finish) + (None, None))[:2]
        if roughness is not None:
            pbr["roughnessFactor"] = float(min(max(roughness, 0.0), 1.0))
        if metallic is not None:
            pbr["metallicFactor"] = float(min(max(metallic, 0.0), 1.0))
    material = {"pbrMetallicRoughness": pbr, "doubleSided": not bool(group[1])}
    if alpha < 1.0:
        material["alphaMode"] = "BLEND"
    return material


def _quat_xyzw(quat):
    w, x, y, z = (float(c) for c in quat)
    norm = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    return [x / norm, y / norm, z / norm, w / norm]


def write(path, run, frames, added_groups=(), placed=None) -> dict:
    """Write 'run' ('run_poses.PosedRun') animated through 'frames' (each a feed's frame) to 'path': what it holds.

    'added_groups' are what the engine added that is drawn (a ground plane's
    square, as 'PosedRun.build' makes it), written where they are and never moved.
    'placed' is a state's bodies, for a still scene: each node where it says the
    body is, and one it does not name where the scene has it.
    """
    import run_poses

    buffer = _Buffer()
    materials, meshes, nodes = [], [], []
    root = {"name": "run", "rotation": ROOT_ROTATION, "scale": ROOT_SCALE, "children": []}
    nodes.append(root)
    boxes = [box for box in run.boxes.values()]
    low = np.min([box[0] for box in boxes], axis=0)
    high = np.max([box[1] for box in boxes], axis=0)
    tolerance = raster_scene.tolerance_for(float(np.linalg.norm(high - low)), PIXELS)

    by_owner = {}
    for owner, group in zip(run.owners + [None] * len(added_groups), list(run.groups) + list(added_groups)):
        by_owner.setdefault(owner, []).append(group)

    body_nodes = {}
    for owner, groups in by_owner.items():
        rest = run.rest.get(owner) if owner is not None else None
        turn = run_poses.rotation_of(rest[0]) if rest is not None else np.eye(3)
        shift = np.asarray(rest[1], dtype=np.float64) if rest is not None else np.zeros(3)
        primitives = []
        for group in groups:
            points, normals, corners = raster_scene.triangles(group[2], tolerance)
            if not len(corners):
                continue
            # Into the body's own frame: its node carries where it is.
            local = (np.asarray(points, dtype=np.float64) - shift) @ turn
            facing = np.asarray(normals, dtype=np.float64) @ turn
            materials.append(_material(group))
            primitives.append(
                {
                    "attributes": {
                        "POSITION": buffer.add(local.astype(np.float32), FLOAT, "VEC3", ARRAY_BUFFER, bounds=True),
                        "NORMAL": buffer.add(facing.astype(np.float32), FLOAT, "VEC3", ARRAY_BUFFER),
                    },
                    "indices": buffer.add(
                        np.asarray(corners, dtype=np.uint32).reshape(-1), UNSIGNED_INT, "SCALAR", ELEMENT_ARRAY_BUFFER
                    ),
                    "material": len(materials) - 1,
                    "mode": TRIANGLES,
                }
            )
        if not primitives:
            continue
        meshes.append({"name": owner or "world", "primitives": primitives})
        node = {"name": owner or "world", "mesh": len(meshes) - 1}
        if rest is not None:
            pose = (placed or {}).get(owner) or {}
            node["translation"] = [float(c) for c in pose.get("pos", shift)]
            node["rotation"] = _quat_xyzw(pose.get("quat", rest[0]))
        nodes.append(node)
        root["children"].append(len(nodes) - 1)
        if owner is not None:
            body_nodes[owner] = len(nodes) - 1

    animations = []
    frames = [frame for frame in frames if frame]
    channels, samplers = [], []
    if frames:
        times = np.array([frame["time"] for frame in frames], dtype=np.float32)
        times = times - times[0]
        source = buffer.add(times, FLOAT, "SCALAR", bounds=True)
        for owner, node in sorted(body_nodes.items(), key=lambda item: item[1]):
            rest = run.rest[owner]
            said = {"pos": list(rest[1]), "quat": list(rest[0])}
            positions, turns = [], []
            moved = False
            for frame in frames:
                pose = frame["bodies"].get(owner)
                if pose is not None:
                    said = pose
                    moved = True
                positions.append([float(c) for c in said["pos"]])
                turns.append(_quat_xyzw(said["quat"]))
            if not moved:
                continue
            for path_, values, kind in (("translation", positions, "VEC3"), ("rotation", turns, "VEC4")):
                output = buffer.add(np.asarray(values, dtype=np.float32), FLOAT, kind)
                samplers.append({"input": source, "output": output, "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": path_}})
        if channels:
            animations.append({"name": "run", "channels": channels, "samplers": samplers})

    document = {
        "asset": {"version": "2.0", "generator": "PartCAD"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": buffer.accessors,
        "bufferViews": buffer.views,
        "buffers": [{"byteLength": len(buffer.data) + (-len(buffer.data) % 4)}],
    }
    if animations:
        document["animations"] = animations
    with open(path, "wb") as f:
        f.write(_glb(document, bytes(buffer.data)))
    return {
        "bodies": len(body_nodes),
        "frames": len(frames),
        "channels": len(channels),
        "seconds": float(frames[-1]["time"] - frames[0]["time"]) if frames else 0.0,
    }


def _glb(document, binary) -> bytes:
    # glTF's JSON has no spelling for a number that is no number (review V5 of stage 9:
    # a time past what a float holds was written as 'Infinity', a file no reader takes):
    # refused where the JSON is written, never written.
    try:
        text = json.dumps(document, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except ValueError:
        raise ValueError(
            "the glTF would hold a number that is no number (NaN or infinity), which glTF cannot say"
        ) from None
    text += b" " * (-len(text) % 4)
    binary = binary + b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<I", len(text)) + b"JSON" + text
    if binary:
        chunks += struct.pack("<I", len(binary)) + b"BIN\0" + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks
