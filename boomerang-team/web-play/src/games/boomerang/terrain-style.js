const palettes = {
  meadow: { ground: '#9CCB6E', bush: '#4E9A45', stone: '#8E96A3', liquid: '' },
  blossom: { ground: '#A9CF7A', bush: '#E79AB6', stone: '#99909E', liquid: '' },
  heath: { ground: '#A7B871', bush: '#8D6BA8', stone: '#7F8796', liquid: '' },
  sunset: { ground: '#C9B36A', bush: '#C7783E', stone: '#9B7F73', liquid: '' },
  ruins: { ground: '#A5BE79', bush: '#5E8F4B', stone: '#A59F8E', liquid: '' },
  glacier: { ground: '#E8F2F8', bush: '#9CC3D9', stone: '#9FB2C8', liquid: '' },
  dunes: { ground: '#E3C985', bush: '#7EA35A', stone: '#B99A6E', liquid: '' },
  canyon: { ground: '#D59A62', bush: '#8F9A4E', stone: '#A2654B', liquid: '' },
  oldtown: { ground: '#D6CDBE', bush: '#6DA357', stone: '#B4563F', liquid: '' },
  forest: { ground: '#7FAE5A', bush: '#3F7F3C', stone: '#7A5B42', liquid: '' },
  caldera: { ground: '#6E6266', bush: '#B46A3C', stone: '#4A4862', liquid: 'lava' },
  harbor: { ground: '#E8D8A8', bush: '#7FA65A', stone: '#9A7A5A', liquid: 'water' },
  keeps: { ground: '#9CC86A', bush: '#4F9A45', stone: '#A9A2B2', liquid: 'water' },
};

export const mudColor = '#896344';
export const terrainPalette = (theme) => palettes[theme] || palettes.meadow;

const iceColors = new WeakMap();

// 色带随静态地形缓存，塌陷或墙格始终由各视图按裁判状态覆盖。
export function snowpassIce(map) {
  if (map.mapName !== 'snowpass' || !map.snowballs.length) return null;
  if (iceColors.has(map)) return iceColors.get(map);
  const colors = new Array(map.grid.length);
  const lanes = map.snowballs;
  const north = Math.min(...lanes.map(b => b.laneY - b.r - map.cell));
  const south = Math.max(...lanes.map(b => b.laneY + b.r + map.cell));
  for (let row = 0; row < map.ny; row++) {
    const y = (row + 0.5) * map.cell;
    for (let col = 0; col < map.nx; col++) {
      const i = row * map.nx + col;
      if (map.grid[i] !== 0) continue;
      const x = (col + 0.5) * map.cell;
      if (y >= north && y <= south) colors[i] = '#acd7e8';
      for (const ball of lanes) {
        // 裁判进谷前每步的横向分速度是总速的 1/2，向西分速度为 √3/2。
        const dy = ball.laneY - ball.y, dx = -Math.sqrt(3) * Math.abs(dy);
        const u = Math.max(0, Math.min(1, ((x - ball.x) * dx + (y - ball.y) * dy) / (dx * dx + dy * dy || 1)));
        const onSlope = Math.hypot(x - ball.x - u * dx, y - ball.y - u * dy) <= ball.r;
        const inTrack = x <= ball.x + dx && Math.abs(y - ball.laneY) <= ball.r;
        if (onSlope || inTrack) { colors[i] = '#78b5d1'; break; }
      }
    }
  }
  iceColors.set(map, colors);
  return colors;
}

// 按格裁切，地块塌陷时泥面与脚下的地面一起消失。
export function mudPatch(mud, x, y, cell) {
  const left = Math.max(x, mud.x0), top = Math.max(y, mud.y0);
  const right = Math.min(x + cell, mud.x1), bottom = Math.min(y + cell, mud.y1);
  if (left >= right || top >= bottom) return null;
  return { x: left, y: top, w: right - left, h: bottom - top };
}
