"""Replay HUD reads the surviving aircraft count and the visible hull snapshot."""
from pathlib import Path
import shutil
import subprocess
import unittest

if __package__:
    from .render import observed
else:
    from render import observed


class ReplayHUDTests(unittest.TestCase):
    def test_blender_observer_uses_last_contact_and_excludes_hidden_wings(self):
        ships = [dict(seat=0, team=0, hp=40), dict(seat=1, team=1, hp=12)]
        old = dict(seat=1, team=1, hp=28)
        frame = dict(ships=ships, visible=[[True,False],[False,True]],
                     ghosts=[[None,old],[None,None]], alive=[True,True],
                     events=[], plane_visibility=[[],[dict(owner=1,id=0)]],
                     aircraft=[dict(owner=1,id=0,count=2)])
        view = observed(frame, "0")
        self.assertEqual(view["ships"][1], dict(old, ghost=True))
        self.assertEqual(view["aircraft"], [])
        self.assertEqual(observed(frame, "1")["aircraft"][0]["count"], 2)

    @unittest.skipUnless(shutil.which("node"), "browser scene tests require Node.js")
    def test_canvas_status_tracks_counts_and_never_labels_ghost_hp(self):
        code = r"""
const assert = require('node:assert/strict');
global.window = {};
require('./sea-scene.js');
const scene = new window.WarshipScene.SeaScene(null);
scene.point = (x,y) => [x,y];
scene.planeUnit = scene.shipUnit = () => 1;
scene.planePosition = (_,i) => ({x:i,y:i,z:1});
scene.scale = 1;
scene.names = ['P1'];
scene.teamOf = () => 0;
const fills = [], labels = [];
const ctx = {
    fillRect() { fills.push(this.fillStyle); }, fillText(text) { labels.push(text); },
    measureText() { return {width:40}; }, save() {}, restore() {}
};
for (const count of [6,5,4,3,0,3,2]) {
    fills.length = 0;
    scene.statusRects = [];
    scene.wingStatus(ctx, {x:0,y:0,z:1,count});
    assert.equal(fills.filter(c=>c==='#A6F1CE').length, count);
    assert.equal(fills.filter(c=>c==='#58727C').length, count ? 6-count : 0);
}
const ship = {x:20,y:20,seat:0,kind:'cl',hp:43.7,max_hp:69.7};
scene.shipStatus(ctx,ship,false);
scene.shipStatus(ctx,ship,true);
assert.match(labels[0], /63%/);
assert.doesNotMatch(labels[1], /%/);
"""
        subprocess.run(["node", "-e", code], cwd=Path(__file__).parent, check=True)
