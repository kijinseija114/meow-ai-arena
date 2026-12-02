// 用裁判网格绘制未烘焙场景的团战地图。每波地块共用一次实例化绘制。
import * as THREE from 'three';
import { Snowballs } from './snowballs.js';
import { mudColor, mudPatch, snowpassIce, terrainPalette } from '../terrain-style.js';

export class GridTerrain {
  constructor(rp, scene) {
    this.rp = rp;
    this.pieceList = [];
    this.root = new THREE.Group();
    scene.add(this.root);
    const P = rp.P, cell = P.cell, pal = terrainPalette(P.theme);
    const ice = snowpassIce(P);
    scene.background = new THREE.Color(pal.liquid === 'water' ? '#496d80' : '#54657a');
    const waves = new Map();
    for (let y = 0; y < P.ny; y++) {
      for (let x = 0; x < P.nx; x++) {
        const i = y * P.nx + x, tile = P.grid[i];
        if (tile === 2) continue;
        const wave = P.wave[i] ?? -1;
        if (!waves.has(wave)) waves.set(wave, []);
        const boxes = waves.get(wave), left = x * cell, top = y * cell;
        const h = tile === 1 ? 0.86 : tile === 3 ? 0.08 : 0;
        const color = tile === 1 ? pal.stone : tile === 3 ? pal.bush : ice?.[i] ?? pal.ground;
        const tone = 0.96 + ((x * 31 + y * 17 + x * y) % 9) / 100;
        boxes.push([left + cell / 2, (h - 0.75) / 2, top + cell / 2, cell, h + 0.75, cell, color, tone]);
        if (tile === 1) continue;
        for (const mud of P.mud) {
          const p = mudPatch(mud, left, top, cell);
          if (p) boxes.push([p.x + p.w / 2, h + 0.006, p.y + p.h / 2, p.w, 0.012, p.h, mudColor, tone]);
        }
      }
    }
    this.groups = new Map();
    this.box = new THREE.BoxGeometry();
    const tile = new THREE.Object3D();
    for (const [wave, boxes] of waves) {
      const group = new THREE.InstancedMesh(this.box, new THREE.MeshLambertMaterial(), boxes.length);
      boxes.forEach(([x, y, z, w, h, d, color, tone], i) => {
        tile.position.set(x, y, z); tile.scale.set(w, h, d); tile.updateMatrix();
        group.setMatrixAt(i, tile.matrix);
        group.setColorAt(i, new THREE.Color(color).multiplyScalar(tone));
      });
      group.receiveShadow = true; group.castShadow = true;
      this.groups.set(wave, group);
      this.root.add(group);
    }
    this.snowballs = new Snowballs(this.root, rp);
  }

  addLights(scene, cx, cz, span) {
    const sky = new THREE.HemisphereLight(0xf2f8ff, 0xb7a186, 1.6);
    const sun = new THREE.DirectionalLight(0xfff2d9, 2.1);
    sun.position.set(cx - span * 0.4, span, cz - span * 0.3);
    sun.target.position.set(cx, 0, cz);
    sun.castShadow = true;
    const camera = sun.shadow.camera;
    camera.left = camera.bottom = -span; camera.right = camera.top = span;
    camera.far = span * 3;
    sun.shadow.mapSize.set(2048, 2048); sun.shadow.normalBias = 0.02;
    scene.add(sky, sun, sun.target);
    this.sun = sun;
  }

  update(gt) {
    const rp = this.rp, t = Math.max(0, Math.min(gt, rp.T));
    const index = Math.floor(t), f = rp.P.frames[index];
    for (const [wave, group] of this.groups) {
      group.visible = wave < 0 || wave >= f.fallen;
      group.material.emissive.setHex(wave >= 0 && wave === f.warn ? 0xcf461e : 0);
      group.material.emissiveIntensity = 0.4 + 0.25 * Math.sin(gt * 0.7);
    }
    this.snowballs.update(t);
  }

  dispose() {
    this.root.removeFromParent();
    this.box.dispose();
    for (const group of this.groups.values()) { group.dispose(); group.material.dispose(); }
    this.snowballs.dispose();
    this.sun?.dispose();
  }
}
