// 《纸上谈兵》的 GLB 使用原图米制坐标。模型、灯光与脚下的高度共用地图导入器的投影。
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { Snowballs } from './snowballs.js';

const downloads = new Map();
export async function loadBattleScene(id) {
  if (!downloads.has(id)) {
    if (downloads.size >= 2) downloads.delete(downloads.keys().next().value);
    const url = import.meta.env.BASE_URL + 'battle-scenes/' + id;
    const get = async (path) => {
      const response = await fetch(path);
      if (!response.ok) throw new Error(path + ' (' + response.status + ')');
      return path.endsWith('.json') ? response.json() : response.arrayBuffer();
    };
    const download = Promise.all([get(url+'.json'), get(url+'.glb'),
      id === 'snowpass' ? get(import.meta.env.BASE_URL + 'battle-scenes/snowball.glb') : null]);
    downloads.set(id, download);
  }
  const download = downloads.get(id);
  let model;
  try {
    const [meta, bytes, ballBytes] = await download;
    const loader = new GLTFLoader();
    model = (await loader.parseAsync(bytes, '')).scene;
    const ball = ballBytes ? (await loader.parseAsync(ballBytes, '')).scene : null;
    return { meta, model, ball };
  } catch (error) {
    if (model) disposeBattleModel(model);
    if (downloads.get(id) === download) downloads.delete(id);
    throw error;
  }
}

export function disposeBattleModel(model) {
  const geometry = new Set(), materials = new Set(), textures = new Set();
  model.traverse(o => {
    if (!o.isMesh) return;
    geometry.add(o.geometry);
    for (const m of [].concat(o.material)) {
      materials.add(m);
      for (const value of Object.values(m)) if (value?.isTexture) textures.add(value);
    }
  });
  for (const t of textures) { t.dispose(); t.source.data?.close?.(); }
  for (const m of materials) m.dispose();
  for (const g of geometry) g.dispose();
}

function surfaceTop(p, x, z) {
  if (p.type === 'ramp') {
    const dx = x - p.from[0], dz = z - p.from[1], along = dx * p.ux + dz * p.uz;
    if (along >= 0 && along <= p.length && Math.abs(dz * p.ux - dx * p.uz) <= p.width / 2)
      return p.h0 + (p.h1 - p.h0) * along / p.length;
  } else if (p.type === 'box') {
    const dx = x - p.c[0], dz = z - p.c[2];
    if (Math.abs(dx * p.cos - dz * p.sin) <= p.h[0] && Math.abs(dx * p.sin + dz * p.cos) <= p.h[2])
      return p.c[1] + p.h[1];
  } else if (p.type === 'mound' || p.type === 'cyl') {
    const d = Math.hypot(x - p.c[0], z - p.c[1]), r0 = p.r0 ?? p.r, r1 = p.r1 ?? r0;
    if (d <= r1) return p.y1;
    if (d <= r0) return p.y0 + (p.y1 - p.y0) * (r0 - d) / (r0 - r1);
  }
  return -Infinity;
}

function terrainHeight(meta, P) {
  const [x0, z0, x1, z1] = meta.bounds;
  const cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
  const ground = meta.ground.map(p => {
    if (p.type === 'box') {
      const a = (p.yaw || 0) * Math.PI / 180;
      return { ...p, sin: Math.sin(a), cos: Math.cos(a) };
    }
    if (p.type === 'ramp') {
      const dx = p.to[0] - p.from[0], dz = p.to[1] - p.from[1], length = Math.hypot(dx, dz);
      return { ...p, ux: dx / length, uz: dz / length, length };
    }
    return p;
  });
  const top = (x, y) => {
    const u = (x - meta.width / 2) / meta.scale, v = (y - meta.height / 2) / meta.scale;
    const sx = cx + (meta.rotate ? v : u), sz = cz + (meta.rotate ? u : -v);
    let h = -Infinity;
    for (const p of ground) h = Math.max(h, surfaceTop(p, sx, sz));
    return h * meta.scale;
  };
  // 在空隙中飞行的镖、跨过裂谷的冲刺和坠落动画从附近岸沿的高度起算。
  const bank = new Float32Array(P.grid.length).fill(NaN), queue = [];
  for (let i = 0; i < bank.length; i++) {
    if (P.grid[i] === 2) continue;
    const h = top((i % P.nx + 0.5) * P.cell, (Math.floor(i / P.nx) + 0.5) * P.cell);
    if (Number.isFinite(h)) { bank[i] = h; queue.push(i); }
  }
  for (let j = 0; j < queue.length; j++) {
    const i = queue[j], col = i % P.nx;
    for (const k of [col > 0 ? i - 1 : -1, col + 1 < P.nx ? i + 1 : -1, i - P.nx, i + P.nx]) {
      if (k >= 0 && k < bank.length && Number.isNaN(bank[k])) { bank[k] = bank[i]; queue.push(k); }
    }
  }
  return (x, y) => {
    const col = Math.max(0, Math.min(P.nx - 1, Math.floor(x / P.cell)));
    const row = Math.max(0, Math.min(P.ny - 1, Math.floor(y / P.cell)));
    const index = row * P.nx + col;
    const h = P.grid[index] === 2 ? -Infinity : top(x, y);
    return Number.isFinite(h) ? h : (bank[index] || 0);
  };
}

// 根据裁判波次在原网格上着色/裁切。解锁视线的区域仅限遮住选手的近景像素。
function arenaShader(material, uniforms, depthOnly = false) {
  material.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = 'varying vec3 vBattleWorld;\n' + shader.vertexShader.replace('#include <project_vertex>',
      '#include <project_vertex>\nvBattleWorld = (modelMatrix * vec4(transformed, 1.)).xyz;');
    shader.fragmentShader = `
      varying vec3 vBattleWorld;
      uniform vec2 battleExtent;
      uniform sampler2D battleCells;
      uniform float battleGone, battleWarn, battlePulse;
      uniform vec4 battleSeats[10];
      uniform float battleFeet[10];
    ` + shader.fragmentShader.replace('#include <clipping_planes_fragment>', `
      #include <clipping_planes_fragment>
      vec2 uvBattle = vBattleWorld.xz / battleExtent;
      float wave = -1.;
      if (all(greaterThanEqual(uvBattle,vec2(0.))) && all(lessThan(uvBattle,vec2(1.)))) {
        wave = floor(texture2D(battleCells,uvBattle).r * 255. + .5) - 1.;
        if (wave >= 0. && wave < battleGone) discard;
      }
      ${depthOnly ? '' : `
        for (int i=0;i<10;i++) {
          vec4 seat=battleSeats[i];
          if (seat.w<=0. || gl_FragCoord.z>=seat.z || vBattleWorld.y<=battleFeet[i]+.18) continue;
          vec2 offset=(gl_FragCoord.xy-seat.xy) / seat.w;
          float radial=dot(offset,offset);
          if (radial<1.) {
            float pattern=fract(dot(mod(floor(gl_FragCoord.xy),4.),vec2(.25,.5625)));
            if (pattern < (1.-smoothstep(.42,1.,radial))*.88) discard;
          }
        }`}
    `);
    if (!depthOnly) shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `
      #include <color_fragment>
      if (wave >= 0. && wave == battleWarn) diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.95,.17,.035),battlePulse);
    `);
  };
  material.customProgramCacheKey = () => depthOnly ? 'battle-depth' : 'battle-scene';
}

export class BattleTerrain {
  constructor(rp, pack, scene) {
    this.rp = rp; this.pieceList = []; this.meta = pack.meta; this.model = pack.model;
    const P = rp.P, meta = this.meta, [x0,z0,x1,z1] = meta.bounds;
    this.heightAt = terrainHeight(meta, P);
    this.root = new THREE.Group();
    this.root.position.set(meta.width / 2, 0, meta.height / 2);
    this.root.rotation.y = meta.rotate ? -Math.PI / 2 : 0;
    this.root.scale.setScalar(meta.scale);
    this.model.position.set(-(x0+x1)/2, 0, (z0+z1)/2);
    this.root.add(this.model); scene.add(this.root);
    const encoded = Uint8Array.from(P.wave, w => w + 1);
    const texture = this.waveTexture = new THREE.DataTexture(encoded, P.nx, P.ny, THREE.RedFormat);
    texture.needsUpdate = true;
    this.uniforms = {
      battleExtent: { value: new THREE.Vector2(meta.width, meta.height) }, battleCells: { value: texture },
      battleGone: { value: 0 }, battleWarn: { value: -1 }, battlePulse: { value: 0 },
      battleSeats: { value: Array.from({ length: 10 }, () => new THREE.Vector4(0,0,0,0)) },
      battleFeet: { value: new Float32Array(10) },
    };
    this.depth = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
    arenaShader(this.depth, this.uniforms, true);
    this.model.traverse(mesh => {
      if (!mesh.isMesh) return;
      mesh.receiveShadow = true;
      // 地表贴花与底面仅隔数毫米，向底面投影会在浅角度上形成成排的暗纹。
      mesh.castShadow = !/^(water|mud|path)/i.test(mesh.name);
      mesh.customDepthMaterial = this.depth;
      for (const material of [].concat(mesh.material)) {
        material.shadowSide = THREE.BackSide;
        arenaShader(material, this.uniforms);
      }
    });
    this.ballModel = pack.ball;
    this.snowballs = new Snowballs(scene, rp, this.heightAt, this.ballModel);
    this.projected = new THREE.Vector3();
  }

  addLights(scene, cx, cz, span) {
    const m = this.meta, l = m.sun;
    scene.background = new THREE.Color(m.sky[0]);
    scene.fog = new THREE.Fog(m.sky[0], span * 2.7, span * 6);
    scene.add(new THREE.HemisphereLight(m.ambient, '#beb6a9', m.amb_strength * Math.PI));
    const sun = this.sun = new THREE.DirectionalLight(new THREE.Color(...l.color), l.energy);
    const az = l.az * Math.PI / 180, el = l.el * Math.PI / 180;
    const dir = new THREE.Vector3(Math.cos(az)*Math.cos(el), Math.sin(el), -Math.sin(az)*Math.cos(el));
    dir.applyQuaternion(this.root.quaternion);
    sun.target.position.set(cx, this.heightAt(cx, cz), cz);
    sun.position.copy(sun.target.position).addScaledVector(dir, 2 * span);
    sun.castShadow = true;
    const cam = sun.shadow.camera, radius = span * 0.85;
    cam.left = cam.bottom = -radius; cam.right = cam.top = radius;
    cam.near = span * 0.3; cam.far = span * 4;
    sun.shadow.mapSize.set(2048, 2048); sun.shadow.normalBias = 0.022; sun.shadow.bias = -0.00025;
    scene.add(sun, sun.target);
  }

  update(gt) {
    const t = Math.max(0, Math.min(gt, this.rp.T)), frame = this.rp.P.frames[Math.floor(t)];
    this.uniforms.battleGone.value = frame.fallen;
    this.uniforms.battleWarn.value = frame.warn;
    this.uniforms.battlePulse.value = .32 + .22 * Math.sin(gt * .7);
    this.snowballs.update(t);
  }

  revealSeats(poses, camera, canvas) {
    camera.updateMatrixWorld();
    const p = this.projected, seats = this.uniforms.battleSeats.value;
    for (let i = 0; i < seats.length; i++) {
      const pose = poses[i];
      seats[i].w = 0;
      if (!pose || pose.visible === false || pose.slice || (pose.ground ?? 1) < .2) continue;
      const feet = this.uniforms.battleFeet.value[i] = this.heightAt(pose.x, pose.y) + (pose.z || 0);
      const y = feet + .65;
      p.set(pose.x, y, pose.y).project(camera);
      const screenX = (.5 + .5*p.x)*canvas.width, screenY = (.5 + .5*p.y)*canvas.height, depth = .5 + .5*p.z;
      p.set(pose.x + .8, y, pose.y).project(camera);
      const radius = Math.max(3, Math.hypot((.5+.5*p.x)*canvas.width-screenX, (.5+.5*p.y)*canvas.height-screenY));
      seats[i].set(screenX, screenY, depth - .000006, radius);
    }
  }

  dispose() {
    this.root.removeFromParent();
    disposeBattleModel(this.model);
    this.snowballs.dispose();
    if (this.ballModel) disposeBattleModel(this.ballModel);
    this.waveTexture.dispose(); this.depth.dispose(); this.sun?.dispose();
  }
}
