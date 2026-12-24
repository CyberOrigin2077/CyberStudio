"""What the `cyberstudio attributes` commands print. The same lines go to a terminal and to a pipe; colour is added
only where the stream can show it. Standard library only."""

from typing import Any, Dict, List

from ..term import Style, bar, table, wrap

_NA = {"wide": "w", "table": "t", "flat": "f", "inside": "b", "other": "-"}


def _share(a: int, b: int) -> str:
    return f"{100.0 * a / b:.1f}%" if b else "n/a"


def _held(st: Style, held: int, trials: int) -> str:
    text = f"{held:2d}"
    return st.ok(text) if held * 2 >= trials else st.dim(text) if held == 0 else text


def matrix_view(st: Style, o: Dict[str, Any]) -> List[str]:
    t = o["totals"]
    lines = [st.bold("Hand attributes") + st.dim(f"  layer `{o['layer']}` {st.dot()} evidence {o['evidence']} {st.dot()} simulation only"), ""]
    lines += wrap(f"{t['attributes']} ways for one CyberDex hand to take an object from a table, each tried on {t['objects']} objects of the package. "
                  f"A cell is one attribute on one object: close, lift {o['lift_mm']} mm, hold {o['hold_s']:g} s. "
                  f"{t['ran']} of {t['cells']} cells could be tried; the other {t['na']} say why not.", st.width - 2, "  ")
    lines += ["", st.bold("Held, of %d trials per cell" % (len(o["pad_friction"]) * len(o["score_starts_mm"])))]
    shapes = list(o["shapes"])
    per_shape = len(o["attributes"]) // len(shapes)
    pad = " " * 14
    lines.append("  " + pad + "  ".join(o["shapes"][s]["title"].ljust(per_shape * 3 - 1) for s in shapes))
    lines.append("  " + pad + st.dim("  ".join(" ".join(f"{a['approach']:<{per_shape // 2 * 3 - 1}}" for a in o["attributes"][k * per_shape:(k + 1) * per_shape:per_shape // 2]) for k in range(len(shapes)))))
    lines.append("  " + pad + st.dim("  ".join(" ".join((a["axis"][0] + a["region"][0]).upper() for a in o["attributes"][k * per_shape:(k + 1) * per_shape]) for k in range(len(shapes)))))
    for row in o["objects"]:
        cells = []
        for a in o["attributes"]:
            c = row["cells"][a["id"]]
            cells.append(_held(st, c["improved"]["held"], c["improved"]["trials"]) if c["status"] == "run" else st.dim(" " + _NA.get(c["kind"], "-")))
        groups = "  ".join(" ".join(cells[k * per_shape:(k + 1) * per_shape]) for k in range(len(shapes)))
        mine = t["by_object"][row["id"]]
        lines.append(f"  {row.get('name', row['id'])[:13]:<14}{groups}  " + st.dim(_share(mine["held"], mine["trials"]).rjust(6) if mine["run"] else "  none"))
    lines += [st.dim(line) for line in wrap("Columns: N narrow or W wide axis, C centre or E end. Not applicable: "
                                            + ", ".join(f"{_NA[k]} {v[0].lower() + v[1:]}" for k, v in o["reasons"].items()) + ".", st.width - 2, "  ")]
    lines += ["", st.bold("Trials held")]
    lines += table(st, ["", "default settings", "after the search"], [
        ["all", f"{t['held']['baseline']} of {t['trials']}  {_share(t['held']['baseline'], t['trials'])}", f"{t['held']['improved']} of {t['trials']}  {_share(t['held']['improved'], t['trials'])}"],
        *[[f"pad friction {mu:g}", str(t["by_friction"]["baseline"][j]), f"{t['by_friction']['improved'][j]}  " + bar(st, t["by_friction"]["improved"][j] * len(o["pad_friction"]) / t["trials"], 12)]
          for j, mu in enumerate(o["pad_friction"])],
        ["cells that hold in at least half", str(t["half"]["baseline"]), str(t["half"]["improved"])],
        ["cells that never hold", str(t["never"]["baseline"]), str(t["never"]["improved"])],
    ])
    lines += ["", st.bold("Next")]
    if not o["physics_available"]:
        what, _, command = o["physics_missing"].partition(" Install with: ")
        lines += [st.warn(line) for line in wrap(what.replace("Physics levels need", "Running a cell needs") + (" Install with:" if command else ""), st.width - 2, "  ")]
        lines += ["    " + command, ""] if command else []
    first = next((row["id"] for row in o["objects"] if t["by_object"][row["id"]]["best"]), o["objects"][0]["id"])
    best = t["by_object"][first]["best"] or o["attributes"][0]["id"]
    lines += table(st, [], [
        [(f"cyberstudio attributes cell {first} {best}", "cyan"), "run one cell again on this machine, a few seconds"],
        [("cyberstudio attributes cell <object> <attribute> --search", "cyan"), "search its settings again as well"],
        [("cyberstudio attributes matrix --out pick.json", "cyan"), "the whole matrix again, minutes on every core"],
        [("cyberstudio run", "cyan"), "then open /attributes: the matrix with a picture of every cell"],
    ])
    lines += ["", *[st.dim(line) for line in wrap("Simulation only, and not a claim about a real hand: the servo gains are placeholders and the pad friction is swept, not measured. "
                                                  + ("" if o.get("same_code", True) else "The code of this copy differs from the code that made the shipped matrix. "), st.width)]]
    return lines


def _plan_line(st: Style, name: str, d: Dict[str, Any], pads: List[float]) -> List[Any]:
    return [name, f"{d['held']} of {d['trials']}", "  ".join(f"{mu:g}: {n}" for mu, n in zip(pads, d["by_friction"])),
            ", ".join(f"{n} {stage}" for stage, n in sorted(d["stages"].items(), key=lambda kv: -kv[1]))]


def cell_view(st: Style, out: Dict[str, Any], pads: List[float], name: str) -> List[str]:
    c = out["cell"]
    lines = [st.bold(f"{name} {st.dot()} {out['attribute']}") + st.dim(f"  evidence {out['evidence']} {st.dot()} MuJoCo {out['engine']['mujoco']} {st.dot()} {out['seconds']} s"), ""]
    if c["status"] != "run":
        lines += wrap(f"Not applicable: {c['reason']}.", st.width - 2, "  ")
    else:
        s = c["setting"]
        lines += table(st, ["", "held", "by pad friction", "where the trials end"], [
            _plan_line(st, "default settings", c["baseline"], pads),
            _plan_line(st, f"depth {s['depth_mm']} mm, squeeze {s['squeeze_mm']} mm" + (" (the default)" if s["is_default"] else ""), c["improved"], pads)])
        lines += ["", "  " + st.dim(f"The fingers close on {c['width_mm']} mm. " + ("The settings were searched again here." if out["searched"] else "The setting is the one the shipped matrix chose."))]
    if "same" in out:
        shipped = out["shipped"]
        if out["same"]:
            lines += ["", "  " + st.ok("Same counts as the shipped matrix.")]
        else:
            was = f"{shipped['improved']['held']} of {shipped['improved']['trials']} held" if shipped.get("status") == "run" else "not applicable"
            lines += ["", *[st.warn(line) for line in wrap(f"Differs from the shipped matrix, which has {was} for this cell. Another MuJoCo version, another processor or changed code can each do that.", st.width - 2, "  ")]]
    return lines


def compare_view(st: Style, doc: Dict[str, Any], shipped: Dict[str, Any], differ: List[str]) -> List[str]:
    cells = sum(len(o["cells"]) for o in doc["objects"])
    if not differ:
        return ["", "  " + st.ok(f"All {cells} cells have the same counts as the shipped matrix.")]
    lines = ["", *[st.warn(line) for line in wrap(f"{len(differ)} of {cells} cells differ from the shipped matrix (MuJoCo {doc['engine']['mujoco']} here, {shipped.get('engine', {}).get('mujoco', '?')} there):", st.width - 2, "  ")]]
    return lines + ["    " + name for name in differ[:12]] + (["    ..."] if len(differ) > 12 else [])
