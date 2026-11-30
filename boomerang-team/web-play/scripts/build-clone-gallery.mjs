// 将最高克隆档的补录、火山口和选手素材打进一个可以直接 file:// 打开的 HTML。
import { readFile, writeFile, mkdir, rename } from 'node:fs/promises';
import { gzipSync } from 'node:zlib';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { build } from 'vite';

const web = fileURLToPath(new URL('../', import.meta.url));
const episode = path.join(web, '..');
const manifestPath = path.resolve(process.argv[2] || path.join(episode, 'results/克隆挑战/team-max-replays/manifest.json'));
const output = path.resolve(process.argv[3] || path.join(episode, 'challenge-runs/replay-examples/team-max-clones-3d.html'));
const assets = {};
const publicDir = path.join(web, 'public');
const readText = file => readFile(file, 'utf8');
async function add(key, file, mime, gzip = true) {
  const raw = await readFile(file);
  assets[key] = { mime, gzip, data: (gzip ? gzipSync(raw) : raw).toString('base64') };
}
const manifest = JSON.parse(await readText(manifestPath));
if (!Array.isArray(manifest.entries) || !manifest.entries.length) throw new Error('回放清单为空');
const record = ({ id, seed, digest, steps }) => ({ id, seed, digest, steps });
const entries = manifest.entries.map(({ opponent, botId = opponent, opponentVersion = 'team', displayName, clones, outcome, file, exact, original, replay }) =>
  ({ opponent, botId, opponentVersion, displayName, clones, outcome, file, exact, original: record(original), replay: record(replay) }));
const matchups = new Set();
for (const item of entries) {
  const key = item.opponent + '/' + item.outcome;
  if (matchups.has(key) || !['win', 'loss'].includes(item.outcome)) throw new Error('回放项目重复或胜负无效 ' + key);
  if (!['team', 'solo-radio'].includes(item.opponentVersion)) throw new Error('未知选手版本 ' + item.opponentVersion);
  matchups.add(key);
  await add(item.file, path.resolve(path.dirname(manifestPath), item.file), 'text/plain;charset=utf-8');
}
const sceneDir = path.join(publicDir, 'gen/ep11/scenes');
const scene = JSON.parse(await readText(path.join(sceneDir, 'caldera.json')));
for (const name of ['caldera.json', 'caldera.bin', scene.tex, scene.glow].filter(Boolean)) {
  const mime = { '.json': 'application/json', '.bin': 'application/octet-stream', '.webp': 'image/webp' }[path.extname(name)];
  await add('ep11/scenes/' + name, path.join(sceneDir, name), mime, mime !== 'image/webp');
}
// 海选和团队版共用同一套 13 个角色。只打包本次出场的模型和对应选手的头像。
const roster = JSON.parse(await readText(path.join(publicDir, 'gen/ep11/data.json'))).bots;
const active = new Set(['astra', ...entries.map(entry => entry.botId)]);
const names = {};
for (const bot of roster.filter(bot => bot.group === 'solo' && active.has(bot.id))) {
  names[bot.id] = { model: bot.model, short: bot.short };
  const voxel = 'ep11/vox/' + bot.charKey + '.json';
  const avatar = 'img/avatars/' + bot.avatar + '.webp';
  await add(voxel, path.join(publicDir, 'gen', voxel), 'application/json');
  await add(avatar, path.join(publicDir, avatar), 'image/webp', false);
}
for (const id of active) if (!names[id]) throw new Error('没有选手 ' + id + ' 的资源');
try {
  await add('team-max-replays.zip', path.join(path.dirname(output), 'team-max-replays.zip'), 'application/zip', false);
} catch (e) { if (e.code !== 'ENOENT') throw e; }
const bundled = await build({
  root: web, configFile: false, publicDir: false,
  plugins: [{
    name: 'local-replay-assets', enforce: 'pre',
    resolveId(id) { if (id.endsWith('/common/wasm')) return '\0clone-assets'; },
    load(id) {
      if (id === '\0clone-assets') return 'export const genUrl = key => window.cloneAssetUrl(key); export function loadModule() { throw Error("回放使用已记录的状态"); }';
    },
  }],
  build: {
    target: 'es2022', write: false, minify: 'esbuild',
    lib: { entry: path.join(web, 'src/games/boomerang/clone-gallery.ts'), name: 'CloneGallery', formats: ['iife'] },
  },
});
const outputBundle = Array.isArray(bundled) ? bundled[0] : bundled;
const script = outputBundle.output.find(file => file.type === 'chunk').code;
const credits = [await readText(path.join(episode, '../boomerang/renderer/assets/avatars/NOTICE.md')),
  await readText(path.join(episode, '../LICENSE')), await readText(path.join(web, 'node_modules/three/LICENSE'))].join('\n\n');
const escapeScript = text => text.replace(/<\/script/gi, '<\\/script');
const html = (await readText(path.join(web, 'scripts/clone-gallery.html')))
  .replace('@@PAYLOAD@@', () => escapeScript(JSON.stringify({ entries, assets, names })))
  .replace('@@CODE@@', () => escapeScript(script))
  .replace('@@CREDITS@@', () => credits);
await mkdir(path.dirname(output), { recursive: true });
async function publish(target, content) {
  const staging = target + '.' + process.pid + '.tmp';
  await writeFile(staging, content);
  await rename(staging, target);
}
await publish(output, html);
if (path.basename(output) === 'team-max-clones-3d.html') {
  const sample = path.join(path.dirname(output), 'astra-vs-6-kimi-3d.html');
  try {
    const old = await readText(sample);
    const title = '团体赛 Astra · 最高档回放库';
    const linked = old.includes('href="team-max-clones-3d.html"')
      ? old.replace('>团体赛版 · 最高档回放库</a>', '>' + title + '</a>')
      : old.replace('</header>', '<a href="team-max-clones-3d.html" style="color:#235d86;font-size:14px">' + title + '</a></header>');
    if (linked !== old) await publish(sample, linked);
  } catch (e) { if (e.code !== 'ENOENT') throw e; }
}
console.log(output, '·', entries.length, '局');
