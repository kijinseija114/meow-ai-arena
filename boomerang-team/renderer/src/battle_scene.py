"""《纸上谈兵》地图的图模、原图坐标和可行走地形高度，渲染与 HUD 共用。"""
from functools import lru_cache
import importlib.util
import json
import math
from pathlib import Path

TEAM = Path(__file__).resolve().parents[2]
ASSETS = TEAM / "web-play" / "public" / "battle-scenes"


@lru_cache(maxsize=1)
def _terrain():
    path = TEAM.parent / "battle" / "renderer" / "src" / "terrain.py"
    spec = importlib.util.spec_from_file_location("battle_source_terrain", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Battlefield:
    def __init__(self, data, glb, flipped):
        self.data, self.glb = data, glb
        x0, z0, x1, z1 = data["bounds"]
        self.center = ((x0+x1)/2, (z0+z1)/2)
        self.width, self.height = data["width"], data["height"]
        self.scale = data["scale"]
        self.angle = (-math.pi/2 if data["rotate"] else 0.0) + (math.pi if flipped else 0.0)
        self.cs, self.sn = round(math.cos(self.angle)), round(math.sin(self.angle))
        self.top_at = _terrain().top_at
        self.elevation = lru_cache(maxsize=8192)(self._elevation)

    def _elevation(self, x, y):
        u = (x - self.width/2) / self.scale
        v = (self.height/2 - y) / self.scale
        sx = self.center[0] + self.cs*u + self.sn*v
        sz = self.center[1] - self.sn*u + self.cs*v
        heights = (self.top_at(p, sx, sz) for p in self.data["ground"])
        return self.scale * max((h for h in heights if h is not None), default=0.0)


def load(rp):
    # 自定义地图名来自回放，查找限定在资源目录内。
    if not rp.mapname.isascii() or not rp.mapname.isalnum():
        return None
    path = ASSETS / (rp.mapname + ".json")
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data["width"], data["height"]) != (rp.Wm, rp.Hm):
        return None
    return Battlefield(data, path.with_suffix(".glb"), rp.blueleft)
