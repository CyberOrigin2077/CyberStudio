"""ego 线物体适配器（独立于 tasks/track/objects.py）。"""
_ADAPTERS = {}


def get(name: str):
    return _ADAPTERS[name]
