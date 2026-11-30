"""Replay HUD reads the surviving aircraft count and the visible hull snapshot."""
from pathlib import Path
import shutil
import subprocess
import unittest

if __package__:
    from .render import exterior_scenery, observed, wing_pose
else:
    from render import exterior_scenery, observed, wing_pose


class ReplayHUDTests(unittest.TestCase):
    def test_boundary_light_obeys_surface_contact_and_legacy_scenery_is_offshore(self):
        size=60000
        for item in exterior_scenery({"size":size}):
            x,y,r=item["x"],item["y"],item["radius"]
            self.assertTrue(x+r<0 or y+r<0 or x-r>size or y-r>size)
        self.assertEqual(exterior_scenery({"size":size,"scenery":[]}),[])
        ships=[dict(seat=i,team=i,hp=80) for i in range(2)]
        events=[dict(type="boundary",owner=i,side="north",x=12000,y=size) for i in range(2)]
        frame=dict(ships=ships,visible=[[True,False],[False,True]],
                   ghosts=[[None,None],[None,None]],alive=[True,True],
                   aircraft=[],plane_visibility=[[],[]],events=events)
        self.assertEqual(observed(frame,"all")["events"],events)
        self.assertEqual(observed(frame,"0")["events"],events[:1])
        self.assertEqual(observed(frame,"1")["events"],events[1:])

    def test_fighter_patrol_and_bank_follow_replay_time(self):
        group = dict(kind="fighter",owner=0,id=0,vx=0,vy=0,heading=0,x=9000,y=8000)
        a, b = wing_pose(group,0), wing_pose(group,1)
        self.assertEqual((a["x"],a["y"],a["heading"]),(9520,8000,90))
        self.assertGreater(a["bank"],0)
        self.assertNotEqual((a["x"],a["y"]),(b["x"],b["y"]))
        self.assertEqual(b,wing_pose(group,1))
        flying = wing_pose(dict(group,vx=5000),1,-50)
        self.assertEqual((flying["x"],flying["y"],flying["heading"]),(9000,8000,0))
        self.assertLess(flying["bank"],0)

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
const fighter={kind:'fighter',owner:0,id:0,vx:0,vy:0,heading:0,x:9000,y:8000};
assert.equal(scene.wingPose(fighter,0).x,9520);
assert.equal(scene.wingPose(fighter,0).heading,90);
assert.ok(scene.wingPose(fighter,1).y>8000);
assert.deepEqual(scene.wingPose(fighter,1),scene.wingPose(fighter,1));
scene.reducedMotion={matches:true};
assert.deepEqual(scene.wingPose(fighter,1),scene.wingPose(fighter,2));
assert.ok(scene.wingPose({...fighter,vx:5000,turnRate:-50},1).bank<0);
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
let smoke=0,planes=0;
scene.ring=()=>{}; scene.damagedTail=()=>smoke++; scene.plane=()=>planes++;
for (const [hp,count,expected] of [[30,6,0],[15.1,4,0],[15,3,1],[5,1,1],[0,0,0]]) {
  const objects=[]; smoke=0; planes=0;
  scene.airGroups(ctx,[{...fighter,hp,count}],objects,.5);
  objects.forEach(o=>o.draw());
  assert.equal(smoke,expected); assert.equal(planes,count);
}
scene.shipStatus(ctx,ship,false);
scene.shipStatus(ctx,ship,true);
assert.match(labels[0], /63%/);
assert.doesNotMatch(labels[1], /%/);
"""
        subprocess.run(["node", "-e", code], cwd=Path(__file__).parent, check=True)
