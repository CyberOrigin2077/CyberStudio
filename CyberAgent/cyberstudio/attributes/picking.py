"""One placement/planning path for the gallery, the local chooser and Codex."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache

from . import library, spec

ORDER = ("tripod","pinch2","pinch5")
PAIRS = {(round(d*1000), round(s*1000)): (d,s) for d,s in spec.SETTINGS}


@lru_cache(maxsize=8)
def scene_for(slug):
    # MuJoCo state is shared only inside matrix._LOCK.
    from .scene import Scene
    from .grasp import measure
    obj, _, _ = library.package(slug)
    scene = Scene(obj)
    scene.settle()
    return scene,measure(scene)


def plan_for(slug, attr, pair):
    from . import matrix
    scene,geo=scene_for(slug)
    d,s=PAIRS[pair]
    return scene,matrix.plan(scene,*matrix.hand(),attr,geo,depth=d,squeeze=s)


@lru_cache(maxsize=96)
def options(slug):
    from . import matrix
    with matrix._LOCK:
        s,geo=scene_for(slug)
        if not s.rest_still:
            return [],'rest'
        candidates=[]
        for attr in spec.ATTRIBUTES:
            valid=[]
            for depth in (25,15,35):
                # Feasibility is checked on the approach and the open hand.
                # Squeeze only changes the close target after those checks.
                _,plan=plan_for(slug,attr,(depth,12))
                if plan['status']=='ok':
                    valid.extend([depth,amount] for amount in (12,5,20))
            if valid:
                candidates.append(dict(attr,pairs=valid))
        size=1000*min(max(geo['hi'][2],0),max(geo['hi'][0]-geo['lo'][0],0))
        preferred="pinch5" if size>48 else "tripod"
        candidates.sort(key=lambda a:(a['approach']!='top',a['region']!='centre',
                                      a['axis']!='narrow',a['shape']!=preferred,ORDER.index(a['shape'])))
        return candidates,'' if candidates else 'grasp'


def search(slug, choices):
    """Select on separate exploratory starts. The scored conditions are never read here."""
    from . import matrix
    # Try three distinct finger families where possible. At most two
    # parameter sets per family, all from the regular protocol.
    pool=[]
    for shape in ORDER:
        variants=[a for a in choices if a['shape']==shape]
        if not variants:
            continue
        attr=variants[0]
        pool.append((attr,tuple(attr['pairs'][0])))
        alt=next((p for p in attr['pairs'] if p==[15,5]),attr['pairs'][-1])
        pool.append((attr,tuple(alt)))
    # One representative tuning start at each friction, never a scored offset.
    candidates=[]
    with matrix._LOCK:
        for attr,pair in pool:
            scene,pl=plan_for(slug,attr,pair)
            if pl['status']!='ok':
                continue
            summary=matrix._summary(matrix._trials(scene,pl,spec.SEARCH_STARTS_MM[:1]))
            candidates.append(dict(attribute=attr['id'],depth_mm=pair[0],squeeze_mm=pair[1],
                                   held=summary['held'],clean=summary['clean'],trials=summary['trials']))
    if not candidates:
        raise ValueError("No viable grasp")
    best=max(candidates,key=lambda c:(c['held'],c['clean']))
    result={k:best[k] for k in ('attribute','depth_mm','squeeze_mm')}
    return result,dict(candidates=len(candidates),starts_mm=spec.SEARCH_STARTS_MM[:1],attempts=candidates)
