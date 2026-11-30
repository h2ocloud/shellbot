/**
 * The office's festival calendar (web/office_holidays.js), in node.
 *
 *   - ordinary days answer null; Christmas Dec 1–26; New Year Dec 31 – Jan 1 with the banner's year
 *   - the festivals' windows (Lunar New Year −8 … +14, Valentine's, Dragon Boat, Mid-Autumn, Halloween,
 *     Independence Day) and Thanksgiving computed as the 4th Thursday of November, for ten years
 *   - overlaps: New Year before Christmas, Lunar New Year before Valentine's Day (the one overlap that really happens);
 *     nothing else overlaps in 2026–2035
 *   - the lunar table: spot checks, and EVERY entry against the Hong Kong Observatory's published tables (copied below,
 *     read from T<year>e.txt) and against Node's ICU Chinese calendar (a day off allowed where the new moon is within
 *     minutes of midnight: 2027 and 2030)
 *   - years outside the table: the lunar festivals answer null, the fixed ones still work
 *   - the answer is a calendar day, not an instant: the same under three time zones, at 00:30 and 23:30
 *   - festivals without drawings yet are in the table but not `ready`
 * Run: node tests_office_holidays.js
 */
const path = require('path');
const { execFileSync } = require('child_process');
const H = require(path.join(__dirname, 'web/office_holidays.js'));

const sweep = ({ mode }) => {
  const out = [];
  for (let y = 2026; y <= 2035; y++) for (let m = 1; m <= 12; m++) for (let d = 1; d <= new Date(Date.UTC(y, m, 0)).getUTCDate(); d++) {
    const t = mode === 'plain' ? { y, m, d } : mode === 'late' ? new Date(y, m - 1, d, 23, 30) : mode === 'early' ? new Date(y, m - 1, d, 0, 30) : new Date(y, m - 1, d, 12);
    const r = H.holidayOn(t); out.push(r ? r.id : '-');
  }
  return out.join(',');
};
if (process.argv[2] === '--sweep') { console.log(sweep({ mode: process.argv[3] })); process.exit(0); }

let fails = 0;
function check(name, ok, detail) {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(detail === undefined ? '' : detail)}`);
  if (!ok) fails++;
}
const day = (y, m, d) => ({ y, m, d });
const idOn = (y, m, d) => { const r = H.holidayOn(day(y, m, d)); return r ? r.id : null; };
const pad = n => String(n).padStart(2, '0');
const iso = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;

// ---- ordinary days and the fixed festivals ----
console.log('fixed festivals');
check('an ordinary day is null (Mar 15, Aug 20, Nov 10)', idOn(2027, 3, 15) === null && idOn(2026, 8, 20) === null && idOn(2026, 11, 10) === null);
check('Nov 30 is null (the day before Christmas starts)', idOn(2026, 11, 30) === null);
check('Christmas: Dec 1 and Dec 25 and Dec 26 are in, Dec 27 and Dec 30 are not', idOn(2026, 12, 1) === 'christmas' && idOn(2026, 12, 25) === 'christmas' && idOn(2026, 12, 26) === 'christmas' && idOn(2026, 12, 27) === null && idOn(2026, 12, 30) === null);
check('New Year: Dec 31 and Jan 1 are in, Jan 2 is not', idOn(2026, 12, 31) === 'newyear' && idOn(2027, 1, 1) === 'newyear' && idOn(2027, 1, 2) === null);
check('the banner year: Dec 31 says the coming year, Jan 1 the new one', H.holidayOn(day(2026, 12, 31)).year === 2027 && H.holidayOn(day(2027, 1, 1)).year === 2027 && H.bannerYear(day(2026, 11, 30)) === 2027);
check('Christmas never overlaps New Year (it ends Dec 26) and New Year comes first in the priority order', H.FESTIVALS.findIndex(f => f.id === 'newyear') < H.FESTIVALS.findIndex(f => f.id === 'christmas')
  && [2026, 2027, 2030].every(y => idOn(y, 12, 26) === 'christmas' && idOn(y, 12, 31) === 'newyear'));
check('Independence Day: Jul 1–4', idOn(2027, 6, 30) === null && idOn(2027, 7, 1) === 'independence' && idOn(2027, 7, 4) === 'independence' && idOn(2027, 7, 5) === null);
check('Halloween: Oct 24–31', idOn(2026, 10, 23) === null && idOn(2026, 10, 24) === 'halloween' && idOn(2026, 10, 31) === 'halloween' && idOn(2026, 11, 1) === null);
check("Valentine's Day: Feb 10–14 (2028: the Lunar New Year window ends Feb 9, nothing after Feb 14)", idOn(2028, 2, 9) === 'lunarNewYear' && idOn(2028, 2, 10) === 'valentine' && idOn(2028, 2, 14) === 'valentine' && idOn(2028, 2, 15) === null);

// ---- Thanksgiving ----
console.log('Thanksgiving');
const TG = { 2026: 26, 2027: 25, 2028: 23, 2029: 22, 2030: 28, 2031: 27, 2032: 25, 2033: 24, 2034: 23, 2035: 22 };   // known: the 4th Thursday of November
check('the 4th Thursday of November, 2026–2035', Object.entries(TG).every(([y, d]) => { const t = H.thanksgiving(+y); return t.m === 11 && t.d === d && new Date(Date.UTC(+y, 10, d)).getUTCDay() === 4; }), Object.keys(TG).map(y => H.thanksgiving(+y).d));
check('2025 and 2024 too (Nov 27, Nov 28)', H.thanksgiving(2025).d === 27 && H.thanksgiving(2024).d === 28);
check('the window: the Friday before through Thursday itself, nothing after', idOn(2026, 11, 19) === null && idOn(2026, 11, 20) === 'thanksgiving' && idOn(2026, 11, 26) === 'thanksgiving' && idOn(2026, 11, 27) === null
  && idOn(2028, 11, 16) === null && idOn(2028, 11, 17) === 'thanksgiving' && idOn(2028, 11, 23) === 'thanksgiving' && idOn(2028, 11, 24) === null);

// ---- the lunar table ----
console.log('lunar table');
// Read from the Hong Kong Observatory's "Gregorian-Lunar Calendar Conversion Table" (T<year>e.txt): the first non-leap 1/1, 5/5, 8/15.
const HKO = {
  2026: ['2026-02-17', '2026-06-19', '2026-09-25'], 2027: ['2027-02-06', '2027-06-09', '2027-09-15'], 2028: ['2028-01-26', '2028-05-28', '2028-10-03'],
  2029: ['2029-02-13', '2029-06-16', '2029-09-22'], 2030: ['2030-02-03', '2030-06-05', '2030-09-12'], 2031: ['2031-01-23', '2031-06-24', '2031-10-01'],
  2032: ['2032-02-11', '2032-06-12', '2032-09-19'], 2033: ['2033-01-31', '2033-06-01', '2033-09-08'], 2034: ['2034-02-19', '2034-06-20', '2034-09-27'],
  2035: ['2035-02-08', '2035-06-10', '2035-09-16'],
};
const mine = y => ['lny', 'dragon', 'mid'].map(k => iso(y, ...H.LUNAR[y][k]));
check('the table has 2026–2035, three dates each', Object.keys(H.LUNAR).join() === '2026,2027,2028,2029,2030,2031,2032,2033,2034,2035' && Object.values(H.LUNAR).every(t => t.lny && t.dragon && t.mid));
check('every entry equals the Hong Kong Observatory table (30 dates)', Object.keys(HKO).every(y => mine(+y).join() === HKO[y].join()), Object.keys(HKO).filter(y => mine(+y).join() !== HKO[y].join()).map(y => [y, mine(+y), HKO[y]]));
check('the dates the task named: Lunar New Year 2027-02-06 and 2028-01-26, Dragon Boat 2027-06-09, Mid-Autumn 2027-09-15', mine(2027)[0] === '2027-02-06' && mine(2028)[0] === '2028-01-26' && mine(2027)[1] === '2027-06-09' && mine(2027)[2] === '2027-09-15');
check('2028 has two 5th months: the Dragon Boat is in the first (May 28, not Jun 27)', mine(2028)[1] === '2028-05-28');
{   // Node's ICU Chinese calendar, Taiwan time: the same lunar day, within one day (new moon near midnight in 2027 and 2030)
  const f = new Intl.DateTimeFormat('en-u-ca-chinese', { timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric' });
  let icu = null;
  try { const p = f.formatToParts(new Date(Date.UTC(2027, 0, 1, 12))); icu = p.some(x => x.type === 'month'); } catch (e) { icu = null; }
  if (!icu) console.log('  [SKIP] this Node has no ICU Chinese calendar');
  else {
    const at = (y, key) => { const t = H.LUNAR[y][key]; return Date.UTC(y, t[0] - 1, t[1], 12); };
    const lunar = ms => { const p = Object.fromEntries(f.formatToParts(new Date(ms)).map(x => [x.type, x.value])); return p.month + '/' + p.day; };
    const want = { lny: '1/1', dragon: '5/5', mid: '8/15' }, bad = [], off = [];
    for (const y of Object.keys(H.LUNAR)) for (const k of Object.keys(want)) {
      const ms = at(+y, k);
      if (lunar(ms) === want[k]) continue;
      if (lunar(ms - 864e5) === want[k] || lunar(ms + 864e5) === want[k]) off.push(`${y} ${k}`); else bad.push(`${y} ${k} -> ${lunar(ms)}`);
    }
    check('against ICU (Taiwan time): 28 or more of 30 agree to the day, none is more than one day away', bad.length === 0 && off.length <= 2, { bad, off });
    check('…the only ICU disagreements are the near-midnight new moons of 2027 and 2030', off.every(s => s === '2027 lny' || s === '2030 lny'), off);
  }
}
check('Lunar New Year window: 8 days before through the 15th day', H.windowOf('lunarNewYear', 2027)[0].from.d === 29 && H.windowOf('lunarNewYear', 2027)[0].from.m === 1 && H.windowOf('lunarNewYear', 2027)[0].to.m === 2 && H.windowOf('lunarNewYear', 2027)[0].to.d === 20);
check('…2027: Jan 28 null, Jan 29 in (7 days before 除夕 Feb 5), Feb 20 in, Feb 21 null', idOn(2027, 1, 28) === null && idOn(2027, 1, 29) === 'lunarNewYear' && idOn(2027, 2, 20) === 'lunarNewYear' && idOn(2027, 2, 21) === null);
check('…2028 (Jan 26): Jan 18 starts it, Feb 9 ends it, Jan 17 is not and Feb 10 is Valentine\'s Day', idOn(2028, 1, 17) === null && idOn(2028, 1, 18) === 'lunarNewYear' && idOn(2028, 2, 9) === 'lunarNewYear' && idOn(2028, 2, 10) === 'valentine');
check('…a window that crosses into March (2034: Feb 19 + 14 = Mar 5)', idOn(2034, 3, 5) === 'lunarNewYear' && idOn(2034, 3, 6) === null);
check('Dragon Boat 2027: Jun 4 starts, Jun 9 ends, Jun 3 and Jun 10 are not', idOn(2027, 6, 3) === null && idOn(2027, 6, 4) === 'dragonBoat' && idOn(2027, 6, 9) === 'dragonBoat' && idOn(2027, 6, 10) === null);
check('Mid-Autumn 2027: Sep 10 starts, Sep 15 ends', idOn(2027, 9, 9) === null && idOn(2027, 9, 10) === 'midAutumn' && idOn(2027, 9, 15) === 'midAutumn' && idOn(2027, 9, 16) === null);
check('Mid-Autumn 2028 is in October (Oct 3)', idOn(2028, 9, 27) === null && idOn(2028, 9, 28) === 'midAutumn' && idOn(2028, 10, 3) === 'midAutumn' && idOn(2028, 10, 4) === null);
check('outside the table the lunar festivals answer null, never a guess (2025, 2036, 2040); the fixed ones still work', [2025, 2036, 2040].every(y => idOn(y, 2, 1) === null && idOn(y, 2, 10) === 'valentine' && idOn(y, 6, 1) === null && idOn(y, 9, 15) === null && idOn(y, 12, 25) === 'christmas'));

// ---- overlaps ----
console.log('overlaps');
check("Valentine's Day inside the Lunar New Year window: the Lunar New Year wins (2026: Feb 14 is in Feb 9–Mar 3; 2027: Jan 29–Feb 20)", idOn(2026, 2, 14) === 'lunarNewYear' && idOn(2027, 2, 14) === 'lunarNewYear');
check("…and Valentine's Day itself is on a day of its own where there is no window (2028: Feb 10–14)", idOn(2028, 2, 12) === 'valentine');
{   // every day 2026-2035: which festivals' windows hold it; list the days with more than one
  const pairs = new Map();
  for (let n = Date.UTC(2026, 0, 1) / 864e5; n <= Date.UTC(2035, 11, 31) / 864e5; n++) {
    const t = new Date(n * 864e5), y = t.getUTCFullYear(), m = t.getUTCMonth() + 1, d = t.getUTCDate(), hit = [];
    for (const f of H.FESTIVALS) if ([y - 1, y, y + 1].some(wy => f.windows(wy).some(w => w && n >= w.from && n <= w.to))) hit.push(f.id);
    if (hit.length > 1) { const k = hit.join('+'); pairs.set(k, (pairs.get(k) || 0) + 1); }
  }
  check("the only overlap in 2026–2035 is the Lunar New Year window with Valentine's Day (and the answer is the first of them)", [...pairs.keys()].join() === 'lunarNewYear+valentine', [...pairs]);
}

// ---- which have drawings ----
console.log('ready');
check('the table knows nine festivals; two have drawings (Christmas, New Year)', H.list().length === 9 && H.readyList().map(f => f.id).join() === 'newyear,christmas', H.readyList());
check("a festival with no drawing yet is still answered (so a later batch only flips `ready`) but says ready: false", H.holidayOn(day(2027, 6, 9)).id === 'dragonBoat' && H.holidayOn(day(2027, 6, 9)).ready === false && H.holidayOn(day(2026, 12, 25)).ready === true);
const Draw = require(path.join(__dirname, 'web/office_holiday_draw.js'));
check('the festivals marked ready are exactly the ones the drawings know (nothing half-made, nothing orphaned)', H.readyList().map(f => f.id).sort().join() === Object.keys(Draw.SETS).sort().join() && H.list().every(f => f.ready === Draw.has(f.id)), { ready: H.readyList().map(f => f.id), draws: Object.keys(Draw.SETS) });
check('every festival has a Chinese and an English name and a region', H.list().every(f => /[一-鿿]/.test(f.name.zh) && f.name.en && !/[一-鿿]/.test(f.name.en) && ['tw', 'us', 'shared'].includes(f.region)));

// ---- a calendar day, not an instant ----
console.log('time zones');
const plain = sweep({ mode: 'plain' });
check('local noon, 00:30 and 23:30 give the same days as {y, m, d}, here', ['noon', 'early', 'late'].every(m => sweep({ mode: m }) === plain));
for (const tz of ['Pacific/Auckland', 'America/Los_Angeles', 'Asia/Taipei']) {
  let ok = true, why = '';
  for (const m of ['noon', 'early', 'late']) {
    try { const out = execFileSync(process.execPath, [__filename, '--sweep', m], { env: { ...process.env, TZ: tz }, encoding: 'utf8' }).trim(); if (out !== plain) { ok = false; why = `${tz} ${m}`; } } catch (e) { ok = false; why = String(e).slice(0, 120); }
  }
  check(`under TZ=${tz} (noon, 00:30, 23:30) the same answer for every day of 2026–2035`, ok, why);
}
check('a Date and the same day as a number agree; garbage is null', H.holidayOn(new Date(2026, 11, 25, 9)).id === 'christmas' && H.holidayOn(new Date(2026, 11, 25, 9).getTime()).id === 'christmas' && H.holidayOn('nope') === null && H.holidayOn(null) === null);

console.log(fails ? `\n${fails} failed` : '\nALL PASS');
process.exit(fails ? 1 : 0);
