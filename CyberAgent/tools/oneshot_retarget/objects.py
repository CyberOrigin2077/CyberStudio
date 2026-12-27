"""Build F501 body-frame object templates for independent segment simulations.

Source MJCF geometry and inertial properties are retained, except for the
explicitly estimated chair additions and the three GLB-only tree components.
All poses use native F501 body coordinates in metres with xyzw quaternions.
Only static MJCF and geometry assets are read. No motion references are loaded.
"""

import hashlib
import json
import os
import shutil
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np
import trimesh

from .common import sha
from .paths import INPUTS

SOURCE = INPUTS / "assets/F501_MuJoCo/scene.xml"
GLB = INPUTS / "assets/objects"

TREES = {"green": 0.025, "small": 0.012, "base": 0.035}

ALIASES = {"phone": "receiver", "chair": "chair0", "gluegun": "gluegun_body"}


def fmt(values):
    return " ".join(format(float(x), ".14g") for x in np.ravel(values))


@lru_cache(maxsize=1)
def _source():
    tree = ET.parse(SOURCE).getroot()
    model = mj.MjModel.from_xml_path(str(SOURCE))
    data = mj.MjData(model)
    mj.mj_fwdPosition(model, data)
    return tree, model, data


def _store_file(path, folder, filename):
    dest = folder / "meshes" / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if sha(dest) != sha(path):
            raise ValueError(f"Asset name collision: {dest}")
    else:
        shutil.copyfile(path, dest)
    return dest.relative_to(folder).as_posix()


def _asset_dependencies(root, body, source_tree, folder, manifest):
    source_assets = {(x.tag, x.get("name")): x for x in source_tree.find("asset")}
    assets = root.find("asset")
    visited = set()

    def add(tag, name):
        key = tag, name
        if key in visited:
            return
        visited.add(key)
        original = source_assets.get(key)
        if original is None:
            raise ValueError(f"Missing source asset {key}")
        element = deepcopy(original)
        for child in original.iter():
            for ref in ("mesh", "material", "texture"):
                if child.get(ref):
                    add(ref, child.get(ref))
        if element.get("file"):
            path = (SOURCE.parent / element.get("file")).resolve()
            if not path.is_relative_to(SOURCE.parent):
                raise ValueError("Scene asset outside its library")
            relative = _store_file(path, folder, f"source_{tag}_{name}{path.suffix}")
            directory = root.find("compiler").get(
                "texturedir" if tag == "texture" else "meshdir", "."
            )
            element.set(
                "file",
                Path(os.path.relpath(folder / relative, folder / directory)).as_posix(),
            )
            manifest.append(
                {"source": str(path), "sha256": sha(path), "file": element.get("file")}
            )
        prior = assets.find(f"{tag}[@name='{name}']")
        if prior is not None:
            if ET.tostring(prior) != ET.tostring(element):
                raise ValueError(f"Conflicting existing asset {key}")
        else:
            assets.append(element)

    for element in body.iter():
        for tag in ("mesh", "material"):
            if element.get(tag):
                add(tag, element.get(tag))


def _mesh_asset(root, folder, name, mesh, maxhullvert=64):
    path = folder / "meshes" / f"{name}.obj"
    path.parent.mkdir(parents=True, exist_ok=True)
    content = trimesh.exchange.obj.export_obj(
        mesh, include_color=False, include_texture=False
    )
    if path.exists() and path.read_text() != content:
        raise ValueError(f"Existing generated mesh differs: {path}")
    path.write_text(content)
    directory = root.find("compiler").get("meshdir", ".")
    relative = Path(os.path.relpath(path, folder / directory)).as_posix()
    ET.SubElement(
        root.find("asset"),
        "mesh",
        name=name,
        file=relative,
        inertia="shell",
        maxhullvert=str(maxhullvert),
    )
    return {
        "file": path.relative_to(folder).as_posix(),
        "sha256": sha(path),
        "vertices": len(mesh.vertices),
        "faces": len(mesh.faces),
    }


@lru_cache(maxsize=3)
def _glb_parts(name):
    path = GLB / f"{name}.glb"
    scene = trimesh.load(path, force="scene", process=False)
    parts = []
    # Multi-material GLBs can acquire fresh random node suffixes on every
    # import. Use source geometry keys and transforms to make visual order,
    # sampled surfaces, hull summation and inertial export reproducible.
    instances = [scene.graph.get(node) for node in scene.graph.nodes_geometry]
    for transform, key in sorted(
        instances, key=lambda instance: (instance[1], tuple(instance[0].ravel()))
    ):
        mesh = scene.geometry[key].copy()
        mesh.apply_transform(transform)
        mat = getattr(mesh.visual, "material", None)
        color = getattr(mat, "baseColorFactor", None)
        if color is None:
            color = getattr(mat, "main_color", [160, 160, 160, 255])
        color = np.asarray(color, dtype=float)
        if color.max() > 1:
            color /= 255
        parts.append((mesh, color))
    return path, parts


def _inertial(body, mass, center, tensor):
    prior = body.find("inertial")
    if prior is not None:
        body.remove(prior)
    ET.SubElement(
        body,
        "inertial",
        mass=fmt([mass]),
        pos=fmt(center),
        fullinertia=fmt(
            [
                tensor[0, 0],
                tensor[1, 1],
                tensor[2, 2],
                tensor[0, 1],
                tensor[0, 2],
                tensor[1, 2],
            ]
        ),
    )


def _box_inertia(mass, extent):
    return np.diag(
        mass
        / 12
        * np.array(
            [
                extent[1] ** 2 + extent[2] ** 2,
                extent[0] ** 2 + extent[2] ** 2,
                extent[0] ** 2 + extent[1] ** 2,
            ]
        )
    )


def _curved_piece_hulls(part, tolerance=0.03):
    """Limit concavity filling by longitudinally clipping a closed wood part."""
    center = part.vertices.mean(0)
    _, _, axes = np.linalg.svd(part.vertices - center, full_matrices=False)
    axis = axes[0]
    extent = (part.vertices - center) @ axis
    edges = part.edges_unique
    edge_low, edge_high = extent[edges[:, 0]], extent[edges[:, 1]]

    def section_vertices(low, high):
        points = [part.vertices[(extent >= low) & (extent <= high)]]
        for cut in (low, high):
            cross = ((edge_low < cut) & (edge_high > cut)) | (
                (edge_low > cut) & (edge_high < cut)
            )
            fraction = (cut - edge_low[cross]) / (edge_high[cross] - edge_low[cross])
            a, b = edges[cross].T
            points.append(
                part.vertices[a]
                + fraction[:, None] * (part.vertices[b] - part.vertices[a])
            )
        return np.concatenate(points)

    for count in (1, 2, 4, 8, 16, 32):
        cuts = np.linspace(extent.min(), extent.max(), count + 1)
        hulls = []
        for low, high in zip(cuts[:-1], cuts[1:]):
            vertices = section_vertices(low, high)
            if len(vertices) >= 4:
                hulls.append(trimesh.convex.convex_hull(vertices))
        ratio = sum(h.volume for h in hulls) / part.volume
        if ratio <= 1 + tolerance:
            return hulls, float(ratio)
    raise ValueError(f"Could not bound wooden-part convexification error: {ratio}")


def _tree(root, name, folder):
    path, parts = _glb_parts(name)
    body = ET.Element("body", name=name)
    files = []
    for i, (mesh, color) in enumerate(parts):
        key = f"series_{name}_visual_{i}"
        files.append(_mesh_asset(root, folder, key, mesh))
        ET.SubElement(
            body,
            "geom",
            name=key,
            type="mesh",
            mesh=key,
            rgba=fmt(color),
            mass="0",
            contype="0",
            conaffinity="0",
            group="1",
        )
    merged = trimesh.util.concatenate([m for m, _ in parts])
    hull = merged.convex_hull
    key = f"series_{name}_estimated_hull"
    files.append(_mesh_asset(root, folder, key, hull))
    ET.SubElement(
        body,
        "geom",
        name=key,
        type="mesh",
        mesh=key,
        rgba="0 0 0 0",
        mass="0",
        group="3",
        friction=".65 .003 .0001",
    )
    # Volume/inertia of the hull are a modelling prior, not measured physics.
    mass = TREES[name]
    props = hull.mass_properties
    tensor = np.array(props.inertia) * (mass / props.mass)
    _inertial(body, mass, props.center_mass, tensor)
    return body, {
        "parameter_status": "estimated_glb_only",
        "source_glb": str(path),
        "source_glb_sha256": sha(path),
        "generated_meshes": files,
        "mass_kg": mass,
        "collision_method": "single convex hull; fills concavities between branches",
        "friction_status": "estimated .65 .003 .0001",
        "inertia_status": "uniform convex hull scaled to estimated mass",
        "local_visual_bounds_m": merged.bounds.tolist(),
        "warnings": [
            "No original F501 tree MJCF or measured mass/friction was found.",
            "Convex hull is a coarse rigid contact envelope, not deformable foliage.",
        ],
    }


@lru_cache(maxsize=1)
def _chair_parts():
    from scipy.spatial import cKDTree

    path = SOURCE.parent / "meshes/chair0_1.obj"
    wood = trimesh.load(path, force="mesh", process=True)
    accepted = []
    hulls = []
    for part in wood.split(only_watertight=False):
        if any(
            np.allclose(part.bounds, other.bounds, atol=1e-6, rtol=0)
            and cKDTree(other.vertices).query(part.vertices)[0].max() < 1e-6
            for other in accepted
        ):
            continue
        accepted.append(part)
        pieces, ratio = _curved_piece_hulls(part)
        hulls.extend((piece, ratio, len(accepted) - 1) for piece in pieces)
    back = trimesh.load(
        SOURCE.parent / "meshes/chair0_2.obj", force="mesh", process=True
    ).convex_hull
    return hulls, back


def _chair(root, body, folder):
    hulls, back = _chair_parts()
    added = []
    for i, (mesh, ratio, piece) in enumerate(hulls):
        name = f"v6_chair0_wood_{i:03d}"
        record = _mesh_asset(root, folder, name, mesh, maxhullvert=512)
        ET.SubElement(
            body,
            "geom",
            name=name,
            type="mesh",
            mesh=name,
            group="3",
            mass="0",
            rgba="0 0 0 0",
            friction=".85 .003 .0001",
        )
        added.append(dict(**record, source_piece=piece, hull_volume_ratio=ratio))
    name = "v6_chair0_back"
    added.append(_mesh_asset(root, folder, name, back, maxhullvert=512))
    ET.SubElement(
        body,
        "geom",
        name=name,
        type="mesh",
        mesh=name,
        group="3",
        mass="0",
        rgba="0 0 0 0",
        friction=".85 .003 .0001",
    )
    # The source contains only a dense seat collision. Complete inertia is a
    # documented uniform visual-envelope approximation at an estimated 6 kg.
    lo = np.minimum.reduce([a.bounds[0] for a, _, _ in hulls] + [back.bounds[0]])
    hi = np.maximum.reduce([a.bounds[1] for a, _, _ in hulls] + [back.bounds[1]])
    mass = 6.0
    _inertial(body, mass, (lo + hi) / 2, _box_inertia(mass, hi - lo))
    return dict(
        parameter_status="estimated_chair_completion",
        mass_kg=mass,
        inertia_status="6 kg uniform whole-chair bounding box estimate",
        collision_revision="native_source_wood_segmented_v6",
        added_collisions=added,
        warnings=[
            "Original chair collision only covers the seat.",
            "Wooden convex sections add at most three percent volume per piece.",
            "Woven back is a single convex envelope. Mass and inertia are estimates.",
        ],
    )


def append_object(
    root: ET.Element, name: str, folder: Path, dynamic=True, pose_xyzw=None
) -> dict:
    """Append one exact-name body and relative assets to an existing MJCF root.

    Caller supplies asset/worldbody and compiler angle=radian. Static mode
    freezes the entire body tree. Dynamic mode retains internal source joints,
    but imports no global source actuator, tendon, sensor or contact clauses.
    The caller owns hand/object controllers and global integration settings.
    """
    folder = Path(folder).resolve()
    if name in ALIASES:
        raise ValueError(f"Use exact source body name {ALIASES[name]!r}, not {name!r}")
    if root.find("asset") is None or root.find("worldbody") is None:
        raise ValueError("root must contain asset and worldbody")
    compiler = root.find("compiler")
    if compiler is None or compiler.get("angle", "degree") != "radian":
        raise ValueError("root compiler must use angle=radian")
    if compiler.get("strippath", "false") == "true":
        raise ValueError("compiler strippath=true would discard local mesh folders")
    if any(
        compiler.get(key, ".").rstrip("/") not in ("", ".", "meshes")
        for key in ("meshdir", "texturedir")
    ):
        raise ValueError(
            "Portable assets require meshdir/texturedir '.', absent, or 'meshes'"
        )
    if root.find(f".//body[@name='{name}']") is not None:
        raise ValueError(f"Body already exists: {name}")
    source_tree, model, data = _source()
    original = source_tree.find(f"./worldbody/body[@name='{name}']")
    info = {
        "name": name,
        "dynamic": bool(dynamic),
        "schema": "christmas_v6_object_v1",
        "coordinate_frame": "native F501 body local, metres, pose quaternion xyzw",
        "source_scene_sha256": sha(SOURCE),
        "copied_assets": [],
        "warnings": [],
    }
    if original is None:
        if name not in TREES:
            raise ValueError(f"No source object: {name}")
        body, extra = _tree(root, name, folder)
        info.update(extra)
        fallback = np.array([0, 0, 0, 0, 0, 0, 1.0])
    else:
        body = deepcopy(original)
        bid = model.body(name).id
        fallback = np.r_[data.xpos[bid], np.roll(data.xquat[bid], -1)]
        info.update(
            source_world_pose_xyzw=fallback.tolist(),
            source_mass_kg=float(model.body_mass[bid]),
            source_explicit_inertial=original.find("inertial") is not None,
            source_inertia_diagonal_kg_m2=model.body_inertia[bid].tolist(),
            parameter_status="source_mjcf",
        )
        _asset_dependencies(root, body, source_tree, folder, info["copied_assets"])
        for sub in body.iter("body"):
            sbid = model.body(sub.get("name")).id
            if sub.find("inertial") is None and model.body_mass[sbid] > 0:
                ET.SubElement(
                    sub,
                    "inertial",
                    mass=fmt([model.body_mass[sbid]]),
                    pos=fmt(model.body_ipos[sbid]),
                    quat=fmt(model.body_iquat[sbid]),
                    diaginertia=fmt(model.body_inertia[sbid]),
                )
            for joint in sub.findall("joint"):
                jid = model.joint(joint.get("name")).id
                dof = model.jnt_dofadr[jid]
                joint.set("armature", fmt([model.dof_armature[dof]]))
                joint.set("frictionloss", fmt([model.dof_frictionloss[dof]]))
                joint.set("damping", fmt([model.dof_damping[dof]]))
            geoms = np.flatnonzero(model.geom_bodyid == sbid)
            if len(geoms) != len(sub.findall("geom")):
                raise ValueError("Unexpected source geom/body mapping")
            for ordinal, (element, gid) in enumerate(zip(sub.findall("geom"), geoms)):
                if not element.get("name"):
                    element.set("name", f"{sub.get('name')}_geom_{ordinal:03d}")
                collision = bool(model.geom_contype[gid] or model.geom_conaffinity[gid])
                element.set("group", "3" if collision else "1")
                element.set("contype", "1" if collision else "0")
                element.set("conaffinity", "7" if collision else "0")
                if collision:
                    element.set("friction", fmt(model.geom_friction[gid]))
                    element.set("condim", str(int(model.geom_condim[gid])))
                    element.set("solimp", fmt(model.geom_solimp[gid]))
                    element.set("margin", fmt([model.geom_margin[gid]]))
                    element.set("gap", fmt([model.geom_gap[gid]]))
                    element.set("priority", str(int(model.geom_priority[gid])))
        if name == "chair0":
            info.update(_chair(root, body, folder))
        if name == "gluegun_body":
            info["warnings"].append(
                "Internal trigger_hinge is retained in dynamic mode without an imported actuator; caller owns trigger control."
            )
    # Root pose uses raw body coordinates, never a mesh COM or collision centre.
    pose, pose_source = fallback, "native_source_initial_pose"
    if pose_xyzw is not None:
        pose, pose_source = np.asarray(pose_xyzw, dtype=float), "caller"
    if pose is None:
        pose, pose_source = fallback, "source_initial_world_pose"
    if (
        pose.shape != (7,)
        or not np.isfinite(pose).all()
        or np.linalg.norm(pose[3:]) < 1e-12
    ):
        raise ValueError(
            "pose_xyzw must contain finite xyz and a nonzero xyzw quaternion"
        )
    pose = pose.copy()
    pose[3:] /= np.linalg.norm(pose[3:])
    for key in ("euler", "quat", "axisangle", "xyaxes", "zaxis", "pos", "mocap"):
        body.attrib.pop(key, None)
    body.set("pos", fmt(pose[:3]))
    body.set("quat", fmt(np.roll(pose[3:], 1)))
    for sub in body.iter("body"):
        for joint in list(sub):
            if joint.tag == "freejoint" or (
                joint.tag == "joint" and (not dynamic or sub is body)
            ):
                sub.remove(joint)
        for element in sub.findall("geom"):
            collision = element.get("group") == "3"
            element.set("contype", ("1" if dynamic else "2") if collision else "0")
            element.set("conaffinity", ("7" if dynamic else "1") if collision else "0")
            if collision:
                element.set("solref", ".004 1")
                if element.get("condim") is None:
                    element.set("condim", "3")
                if element.get("solimp") is None:
                    element.set("solimp", ".9 .95 .001 .5 2")
    if dynamic:
        body.insert(0, ET.Element("freejoint", name=f"{name}_free"))
    root.find("worldbody").append(body)
    info.update(
        pose_xyzw=pose.tolist(),
        pose_source=pose_source,
        body_names=[b.get("name") for b in body.iter("body")],
        joints=[
            j.get("name")
            for b in body.iter("body")
            for j in b
            if j.tag in ("joint", "freejoint")
        ],
        visual_geoms=sum(g.get("group") == "1" for g in body.iter("geom")),
        collision_geoms=sum(g.get("group") == "3" for g in body.iter("geom")),
        internal_source_xml_sha256=hashlib.sha256(
            ET.tostring(original) if original is not None else b""
        ).hexdigest(),
    )
    return info


def build(output, names, *, dynamic_names=None, poses=None):
    """Build a new standalone scene; do not overwrite an existing directory."""
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.mkdir(parents=True)
    root = ET.Element("mujoco", model="F501_v6_static_models")
    ET.SubElement(root, "compiler", angle="radian", autolimits="true")
    ET.SubElement(root, "option", timestep=".002", gravity="0 0 -9.81")
    ET.SubElement(root, "asset")
    ET.SubElement(root, "worldbody")
    dynamic_names = set(names if dynamic_names is None else dynamic_names)
    items = [
        append_object(root, n, output, n in dynamic_names, (poses or {}).get(n))
        for n in names
    ]
    scene = output / "scene.xml"
    ET.indent(root)
    ET.ElementTree(root).write(scene, encoding="utf-8", xml_declaration=True)
    model = mj.MjModel.from_xml_path(str(scene))
    receipt = {
        "schema": "christmas_v6_objects_v1",
        "objects": items,
        "scene_sha256": sha(scene),
        "nq": model.nq,
        "nv": model.nv,
        "nu": model.nu,
        "validated_mujoco_version": mj.__version__,
    }
    (output / "objects.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return scene


CATALOG_NAMES = (
    "receiver",
    "igniter",
    "chair0",
    "box2",
    "lid",
    "gluegun_body",
    "base",
    "green",
    "small",
    "bottle",
    "tel",
    "table",
)


def geometry_bounds(model, data, name):
    """Compute a root-local AABB of every active primitive and child collision."""
    root = model.body(name).id
    root_r = data.xmat[root].reshape(3, 3)
    points = []
    count = 0
    for g in range(model.ngeom):
        body = int(model.geom_bodyid[g])
        while body and body != root:
            body = int(model.body_parentid[body])
        if body != root or not (model.geom_contype[g] or model.geom_conaffinity[g]):
            continue
        p = root_r.T @ (data.geom_xpos[g] - data.xpos[root])
        r = root_r.T @ data.geom_xmat[g].reshape(3, 3)
        kind = int(model.geom_type[g])
        size = model.geom_size[g]
        if kind == mj.mjtGeom.mjGEOM_MESH:
            mesh = int(model.geom_dataid[g])
            start = int(model.mesh_vertadr[mesh])
            n = int(model.mesh_vertnum[mesh])
            points.append(model.mesh_vert[start : start + n] @ r.T + p)
            count += 1
            continue
        if kind == mj.mjtGeom.mjGEOM_BOX:
            extent = abs(r) @ size
        elif kind == mj.mjtGeom.mjGEOM_CYLINDER:
            extent = size[0] * np.sqrt(r[:, 0] ** 2 + r[:, 1] ** 2) + size[1] * abs(
                r[:, 2]
            )
        elif kind == mj.mjtGeom.mjGEOM_CAPSULE:
            extent = np.full(3, size[0]) + size[1] * abs(r[:, 2])
        elif kind == mj.mjtGeom.mjGEOM_ELLIPSOID:
            extent = np.sqrt((r * r) @ (size * size))
        elif kind == mj.mjtGeom.mjGEOM_SPHERE:
            extent = np.repeat(size[0], 3)
        else:
            raise ValueError(f"Unsupported collision primitive {kind}")
        points.append(np.array([p - extent, p + extent]))
        count += 1
    if not points:
        raise ValueError(f"No collision geometry for {name}")
    points = np.concatenate(points)
    body_mass = 0.0
    for b in range(model.nbody):
        test = b
        while test and test != root:
            test = int(model.body_parentid[test])
        if test == root:
            body_mass += float(model.body_mass[b])
    lo = points.min(0)
    hi = points.max(0)
    return dict(
        min=lo.tolist(),
        max=hi.tolist(),
        center=((lo + hi) / 2).tolist(),
        extent=(hi - lo).tolist(),
        mass=body_mass,
        root_mass=float(model.body_mass[root]),
        collision_geoms=count,
        passive_joint_bounds="AABB at the model joint defaults",
    )


def build_catalog(output):
    output = Path(output)
    scene = build(
        output, CATALOG_NAMES, poses={n: [0, 0, 0, 0, 0, 0, 1] for n in CATALOG_NAMES}
    )
    model = mj.MjModel.from_xml_path(str(scene))
    data = mj.MjData(model)
    mj.mj_fwdPosition(model, data)
    objects = {name: geometry_bounds(model, data, name) for name in CATALOG_NAMES}
    metadata = json.loads((output / "objects.json").read_bytes())
    for item in metadata["objects"]:
        target = objects[item["name"]]
        target["parameter_status"] = item["parameter_status"]
        target["warnings"] = item.get("warnings", [])
    result = dict(
        schema="christmas_v6_native_geometry_v1",
        coordinate_frame="native F501 body frame; XYZ metres; no reference-motion transforms",
        objects=objects,
        source_scene_sha256=sha(SOURCE),
        script_sha256=sha(Path(__file__)),
        source_policy="Static F501 MJCF/meshes and standalone tree GLB geometry only",
        notes=[
            "Dimensions are collision envelopes; decorative bows may extend beyond them.",
            "Source mass and friction parameters are asset priors, not measurements from the recording.",
            "Tree objects use the unchanged static GLB node coordinates. Their physical parameters are estimated.",
        ],
    )
    (output / "geometry.json").write_text(json.dumps(result, indent=2) + "\n")
    files = {
        str(p.relative_to(output)): sha(p) for p in output.rglob("*") if p.is_file()
    }
    (output / "ready.json").write_text(
        json.dumps(
            dict(schema=result["schema"], hashes=files, objects=list(objects)), indent=2
        )
        + "\n"
    )
    return result
