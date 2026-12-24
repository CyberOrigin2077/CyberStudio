"""The furnished room the 3D views stand in.

    python salon.py --room salon.glb         writes web/assets/salon/salon.glb

The room was modelled in Blender (christmas_salon_scene.blend) and exported as GLB by the Christmas Salon demo. This makes the
file smaller for the web: pictures without transparency become JPEG, normals take one byte per axis, and pictures that salon.js
replaces with a plain colour are left out. One thing is repaired. Seven materials name a grey height picture as their normal
map, which tilts the light and leaves black specks; the normal map is worked out from the heights. Needs numpy and Pillow."""
from __future__ import annotations

import argparse
import io
import json
import re
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageFile

OUT = Path(__file__).resolve().parents[2] / "cyberstudio/web/assets/salon/salon.glb"
ImageFile.MAXBLOCK = 1 << 24     # a fine normal map does not fit the buffer Pillow starts with
PLAIN = ("Mat_SnowFlockedPine", "Mat_SnowWhiteFur", "Mat_EastWallPaint")   # salon.js gives these a colour of their own


def normals_of(heights):
    """The normal map of a grey picture of heights, which repeats on all sides."""
    h = np.asarray(heights.convert("L"), float) / 255
    across, down = (np.roll(h, -1, i) - np.roll(h, 1, i) for i in (1, 0))
    n = np.stack([-across, down, np.ones_like(h)], 2)
    return Image.fromarray(np.round((n / np.linalg.norm(n, axis=2, keepdims=True) + 1) * 127.5).astype("u1"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--room", type=Path, required=True)
    raw = ap.parse_args().room.read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    doc, data = json.loads(raw[20:20 + size]), raw[28 + size:]
    for m in doc["materials"]:
        if m["name"].startswith(PLAIN):
            m.get("pbrMetallicRoughness", {}).pop("baseColorTexture", None)
        m["name"] = re.sub(r"[^ -~]+", "", m["name"])

    def slots(node):
        for key, value in node.items():
            if isinstance(value, dict):
                if key.lower().endswith("texture"):
                    yield value
                yield from slots(value)

    used = sorted({s["index"] for m in doc["materials"] for s in slots(m)})
    for m in doc["materials"]:
        for s in slots(m):
            s["index"] = used.index(s["index"])
    doc["textures"] = [doc["textures"][i] for i in used]
    pictures = sorted({t["source"] for t in doc["textures"]})
    for t in doc["textures"]:
        t["source"] = pictures.index(t["source"])
    doc["images"] = [doc["images"][i] for i in pictures]

    blob, views = bytearray(), []

    def put(content, **more):
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(content), **more})
        blob.extend(content)
        return len(views) - 1

    old = doc["bufferViews"]
    piece = lambda i: data[old[i].get("byteOffset", 0):old[i].get("byteOffset", 0) + old[i]["byteLength"]]   # noqa: E731
    normals = {p["attributes"]["NORMAL"] for m in doc["meshes"] for p in m["primitives"] if "NORMAL" in p["attributes"]}
    for i, a in enumerate(doc["accessors"]):
        view = old[a["bufferView"]]
        assert not a.get("byteOffset") and "byteStride" not in view
        if i in normals:
            n = np.frombuffer(piece(a["bufferView"]), "<f4").reshape(-1, 3)
            four = np.zeros((len(n), 4), "i1")
            four[:, :3] = np.round(n * 127)
            a["bufferView"] = put(four.tobytes(), byteStride=4, target=34962)
            a.update(componentType=5120, normalized=True)
            a.pop("min", None), a.pop("max", None)
        else:
            a["bufferView"] = put(piece(a["bufferView"]), **({"target": view["target"]} if "target" in view else {}))
    for image in doc["images"]:
        content = piece(image["bufferView"])
        picture = Image.open(io.BytesIO(content))
        if image["name"].endswith("_bump"):
            picture, image["name"] = normals_of(picture), image["name"].replace("_bump", "_normal")
        if picture.mode in ("RGB", "L", "I;16") or picture.getextrema()[-1] == (255, 255):
            out = io.BytesIO()
            fine = "normal" in image["name"]
            picture.convert("RGB").save(out, "JPEG", quality=94 if fine else 90, subsampling=0 if fine else 2, optimize=True)
            if out.tell() < len(content):
                content, image["mimeType"] = out.getvalue(), "image/jpeg"
        image["bufferView"] = put(content)
    doc["bufferViews"], doc["buffers"] = views, [{"byteLength": len(blob)}]
    for key in ("extensionsUsed", "extensionsRequired"):
        doc[key] = sorted({*doc.get(key, []), "KHR_mesh_quantization"})
    head = json.dumps(doc, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(blob)) + struct.pack("<I4s", len(head), b"JSON") + head
                    + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    print(f"{len(raw) / 1e6:.1f} MB -> {OUT.stat().st_size / 1e6:.1f} MB, {len(doc['images'])} pictures")


if __name__ == "__main__":
    main()
