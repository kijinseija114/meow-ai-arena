import { BoomerangView } from './view';
import { parseReplayText } from './engine';
import { avatarForName, charKeyForName } from './data';
import { sfx } from './sfx';

type Outcome = 'win' | 'loss';
type Version = 'team' | 'solo-radio';
const versionLabel: Record<Version, string> = { team: '团体赛版', 'solo-radio': '个人赛改造版' };
interface RecordInfo { id: number; seed: number; digest: string; steps: number }
interface Entry {
  opponent: string; clones: number; outcome: Outcome; file: string; exact: boolean;
  botId: string; opponentVersion: Version; displayName?: string;
  original: RecordInfo; replay: RecordInfo;
}
interface Payload {
  entries: Entry[];
  names: Record<string, { model: string; short: string }>;
  assets: Record<string, { mime: string; data: string; gzip: boolean }>;
}
declare global { interface Window { cloneAssetUrl: (key: string) => string } }

const el = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id)! as T;
const root = document.body.dataset;
const payload: Payload = JSON.parse(el('payload').textContent!);
el('payload').remove();
const { entries, names, assets } = payload;
const status = el('status');
const opponent = el<HTMLSelectElement>('opponent');
const buttons = { win: el<HTMLButtonElement>('win'), loss: el<HTMLButtonElement>('loss') };
const play = el<HTMLButtonElement>('play'), reset = el<HTMLButtonElement>('reset');
const progress = el<HTMLInputElement>('timeline'), clock = el<HTMLOutputElement>('clock');
const speed = el<HTMLSelectElement>('speed'), download = el<HTMLAnchorElement>('download');
const urls = new Map<string, string>(), loading = new Map<string, Promise<void>>();

async function unpack(key: string): Promise<Blob> {
  const a = assets[key];
  if (!a) throw new Error('缺少资源 ' + key);
  const bytes = Uint8Array.from(atob(a.data), c => c.charCodeAt(0));
  const packed = new Blob([bytes], { type: a.mime });
  if (!a.gzip) return packed;
  const expanded = packed.stream().pipeThrough(new DecompressionStream('gzip'));
  return new Blob([await new Response(expanded).arrayBuffer()], { type: a.mime });
}

function preload(key: string) {
  if (!loading.has(key)) {
    loading.set(key, unpack(key).then(blob => { urls.set(key, URL.createObjectURL(blob)); }));
  }
  return loading.get(key)!;
}
window.cloneAssetUrl = key => {
  const url = urls.get(key);
  if (!url) throw new Error('资源尚未载入 ' + key);
  return url;
};
const sceneKeys = Object.keys(assets).filter(key => key.startsWith('ep11/scenes/'));
let view: BoomerangView;
let selection = 0, endStep = 0, recordedUrl = '';
let current: Entry;

function controls(gt: number) {
  if (root.ready !== 'true') return;
  const shown = Math.max(0, Math.min(endStep, gt));
  progress.value = String(Math.round(shown));
  root.frame = progress.value;
  clock.textContent = (shown / 20).toFixed(2) + ' / ' + (endStep / 20).toFixed(2) + ' 秒';
  play.textContent = view.playing ? '暂停' : gt >= endStep ? '重播' : '播放';
  play.setAttribute('aria-pressed', String(view.playing));
}

async function select(entry: Entry) {
  const request = ++selection;
  current = entry;
  view.play(false);
  Object.assign(root, { ready: 'loading', seats: '', digest: '', frame: '', opponent: entry.opponent,
    botId: entry.botId, opponentVersion: entry.opponentVersion, outcome: entry.outcome });
  play.disabled = reset.disabled = progress.disabled = true;
  download.setAttribute('aria-disabled', 'true'); download.removeAttribute('href');
  if (recordedUrl) { URL.revokeObjectURL(recordedUrl); recordedUrl = ''; }
  clock.textContent = ''; progress.value = '0'; play.textContent = '播放'; play.setAttribute('aria-pressed', 'false');
  for (const outcome of ['win', 'loss'] as const) {
    buttons[outcome].setAttribute('aria-pressed', String(entry.outcome === outcome));
    buttons[outcome].disabled = !entries.some(e => e.opponent === entry.opponent && e.outcome === outcome);
  }
  opponent.value = entry.opponent;
  const foe = names[entry.botId];
  el('matchup').textContent = '火山口 · Astra 对 ' + entry.clones + ' 个 ' + foe.short + '（' + versionLabel[entry.opponentVersion] + '）';
  el('source').textContent = '原局 #' + entry.original.id + ' · 种子 ' + entry.original.seed +
    (entry.original.seed === entry.replay.seed ? '' : ' · 补录种子 ' + entry.replay.seed);
  el('provenance').textContent = entry.exact ? '补录 · 终局摘要一致' : '补录 · 同胜负，过程可能不同';
  status.hidden = false; status.textContent = '正在载入 ' + foe.short + ' 的回放…';
  try {
    const models = ['astra', entry.botId];
    const needed = [...sceneKeys, ...models.flatMap(id => ['ep11/vox/' + charKeyForName(id) + '.json', 'img/avatars/' + avatarForName(id) + '.webp'])];
    const [record] = await Promise.all([unpack(entry.file), ...needed.map(preload)]);
    if (request !== selection) return;
    const text = await record.text();
    if (request !== selection) return;
    const replay = parseReplayText(text);
    const solo = replay.players.filter(p => p.name === 'astra');
    if (solo.length !== 1 || replay.players.length !== entry.clones + 1 ||
        replay.players.some(p => p !== solo[0] && (p.name !== entry.botId || p.team === solo[0].team)) ||
        !replay.end || replay.end.digest !== entry.replay.digest || replay.end.steps !== entry.replay.steps ||
        replay.seed !== entry.replay.seed || replay.mapName !== 'caldera' || replay.end.winner < 0 ||
        (replay.end.winner === solo[0].team) !== (entry.outcome === 'win')) {
      throw new Error('回放的阵容、种子或终局与清单不符');
    }
    let clone = 0;
    const seats = replay.players.map(p => ({
      key: p.charKey, color: p.color, label: p === solo[0] ? 'Astra' : foe.short + ' ' + (++clone),
      avatar: window.cloneAssetUrl('img/avatars/' + avatarForName(p.name) + '.webp'),
    }));
    const loaded = await view.load(replay, seats, {
      slotOfTeam: solo[0].team === 0 ? [0, 1] : [1, 0], teamHex: ['#3986f6', '#dc593f'],
      teamNames: ['GPT Astra', foe.short], groupTeamCards: true, startGt: 0,
    });
    if (!loaded || request !== selection) return;
    endStep = replay.end.steps; progress.max = String(endStep);
    recordedUrl = URL.createObjectURL(record);
    download.href = recordedUrl; download.download = entry.file.split('/').pop()!;
    download.setAttribute('aria-disabled', 'false');
    Object.assign(root, { ready: 'true', seats: String(replay.players.length), digest: replay.end.digest });
    status.hidden = true;
    play.disabled = reset.disabled = progress.disabled = false;
    controls(0);
  } catch (error) {
    if (request !== selection) return;
    root.ready = 'error'; status.textContent = '载入失败 · ' + (error as Error).message;
  }
}

function init() {
  const archive = 'team-max-replays.zip';
  if (assets[archive]) {
    void preload(archive).then(() => { el<HTMLAnchorElement>('download-all').href = window.cloneAssetUrl(archive); });
  }
  for (const version of ['team', 'solo-radio'] as const) {
    const group = document.createElement('optgroup');
    group.label = versionLabel[version];
    const opponents = new Map(entries.filter(entry => entry.opponentVersion === version).map(entry => [entry.opponent, entry]));
    for (const [id, entry] of opponents) {
      const name = entry.displayName || names[entry.botId].model;
      const multipleVersions = entries.some(other => other.botId === entry.botId && other.opponent !== id);
      group.append(new Option(multipleVersions && !name.includes(group.label) ? name + ' · ' + group.label : name, id));
    }
    if (group.children.length) opponent.append(group);
  }
  view = new BoomerangView(el('stage'));
  view.onFrame = controls;
  view.onCue = (kind, mine) => sfx.play(kind, mine ? 1 : .65);
  opponent.onchange = () => {
    const matches = entries.filter(e => e.opponent === opponent.value);
    void select(matches.find(e => e.outcome === current.outcome) || matches[0]);
  };
  for (const outcome of ['win', 'loss'] as const) {
    buttons[outcome].onclick = () => {
      const next = entries.find(e => e.opponent === opponent.value && e.outcome === outcome);
      if (next && (next !== current || root.ready === 'error')) void select(next);
    };
  }
  play.onclick = () => {
    if (!view.playing && view.gt >= endStep) view.seek(0);
    view.play(!view.playing); controls(view.gt);
  };
  progress.oninput = () => { view.play(false); view.seek(Number(progress.value)); controls(view.gt); };
  reset.onclick = () => view.resetCamera();
  speed.onchange = () => { view.speed = Number(speed.value); };
  void select(entries[0]);
}
try { init(); } catch (error) {
  root.ready = 'error'; status.textContent = '无法启动 3D 回放 · ' + (error as Error).message;
}
