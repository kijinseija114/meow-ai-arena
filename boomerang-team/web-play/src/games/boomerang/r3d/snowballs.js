import * as THREE from 'three';

export class Snowballs {
  constructor(root, rp, heightAt, template) {
    this.rp = rp; this.heightAt = heightAt; this.template = template;
    this.snow = rp.P.snowballs.map(({ r }) => {
      if (template) {
        const ball = template.clone();
        ball.scale.setScalar(r / 1.5);
        ball.traverse(o => {
          if (o.isMesh) {
            o.castShadow = o.receiveShadow = true;
            for (const material of [].concat(o.material)) material.shadowSide = THREE.BackSide;
          }
        });
        root.add(ball);
        return ball;
      }
      const geo = new THREE.IcosahedronGeometry(r, 1);
      const normals = geo.getAttribute('normal');
      const colors = [];
      for (let i = 0; i < normals.count; i++) {
        const icy = normals.getX(i) * normals.getY(i) > 0.22;
        const color = new THREE.Color(icy ? '#b6d8ea' : '#f5fbff');
        colors.push(color.r, color.g, color.b);
      }
      geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
      const ball = new THREE.Mesh(geo, new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true }));
      ball.castShadow = true; ball.receiveShadow = true;
      root.add(ball);
      return ball;
    });
  }

  sample(i, t) {
    const rp = this.rp, index = Math.floor(t), a = rp.P.frames[index].snowballs?.[i];
    if (!a) return rp.P.snowballs[i];
    const b = rp.P.frames[Math.min(index + 1, rp.T)].snowballs?.[i] || a;
    const frac = t - index;
    return { x: a.x + (b.x - a.x) * frac, y: a.y + (b.y - a.y) * frac, state: a.state };
  }

  update(t) {
    this.snow.forEach((mesh, i) => {
      const spawn = this.rp.P.snowballs[i], { x, y, state } = this.sample(i, t);
      mesh.visible = state !== 2;
      if (!mesh.visible) return;
      let height = this.heightAt?.(x, y) ?? 0;
      if (this.heightAt && state === 1) {
        // 与离线渲染共用 20 Hz 下的重力轨迹。由回放重算，倒带和单步无需特殊处理。
        for (let age = 1; age <= 15; age++) {
          const prior = this.sample(i, Math.max(0, t - age));
          height = Math.max(height, this.heightAt(prior.x, prior.y) - 4.905 * (age / 20) ** 2);
        }
      }
      mesh.position.set(x, spawn.r + height, y);
      mesh.rotation.set((y - spawn.y) / spawn.r, 0, (spawn.x - x) / spawn.r, 'ZXY');
    });
  }

  dispose() {
    for (const mesh of this.snow) {
      mesh.removeFromParent();
      if (!this.template) { mesh.geometry.dispose(); mesh.material.dispose(); }
    }
  }
}
