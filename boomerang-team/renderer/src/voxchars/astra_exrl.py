"""Astra EXRL uses the same voxel data in the custom bot upload and in replays."""
import json
from functools import lru_cache
from pathlib import Path

from voxkit import from_json, team_scarf


@lru_cache(maxsize=1)
def _asset():
    path = Path(__file__).resolve().parents[3] / "custombots" / "astra-exrl.json"
    return json.loads(path.read_text(encoding="utf-8"))


KEY = _asset()["key"]
LABEL = _asset()["label"]
COLOR = _asset()["color"]
NOTES = ("淡紫色", ["银白弯角与长发", "束带长袍与黑披肩", "淡紫龙翼与云灵"])


def build(team=None):
    model = from_json(_asset())
    model.skin = model.pal["skin"]
    team_scarf(model, team)
    return model
