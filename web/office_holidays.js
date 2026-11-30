/* office_holidays.js — the office's festival calendar (pure: no DOM, no network, no clock of its own).
 *
 * `holidayOn(date)` answers which festival's decorations the office wears on a day, or null. The office draws them
 * (web/office_holiday_draw.js) only for a festival whose `ready` is true here: the table already knows more festivals
 * than there are drawings, so a festival with no drawing yet draws nothing (no half-made decorations). A later batch of
 * decorations flips `ready` and adds its drawing, nothing else.
 *
 * A day is read as the viewer's LOCAL calendar day (year, month, day of a Date; or a plain {y, m, d}). No ISO string is
 * ever parsed, so the answer does not depend on the time zone the code runs in. Day arithmetic goes through UTC day
 * numbers, which have no daylight-saving days.
 *
 * Windows (inclusive; "festival day" = the day the festival itself falls on):
 *   newyear        Dec 31 – Jan 1                                       (shared)
 *   lunarNewYear   8 days before the festival day (7 days before 除夕, 除夕 being the day before) – 15th day (元宵)   (TW)
 *   christmas      Dec 1 – Dec 26                                       (US)
 *   thanksgiving   6 days before the 4th Thursday of November – that Thursday                                       (US)
 *   halloween      Oct 24 – Oct 31                                      (US)
 *   midAutumn      5 days before 中秋 – 中秋 (8th month, 15th day)       (TW)
 *   dragonBoat     5 days before 端午 – 端午 (5th month, 5th day)        (TW)
 *   independence   Jul 1 – Jul 4                                        (US)
 *   valentine      Feb 10 – Feb 14                                      (shared)
 * When windows overlap, the one earlier in FESTIVALS wins (that order is the priority). The overlaps that really happen
 * are New Year (never touches Christmas, which ends Dec 26) and Valentine's Day inside the Lunar New Year window; the
 * Lunar New Year wins there, because its window is the long one and the day is a main holiday of the place the office is in.
 *
 * Lunar dates: LUNAR holds, for 2026–2035, the Gregorian date of the Lunar New Year (1st day of the 1st month), the
 * Dragon Boat Festival (5th day of the 5th month) and the Mid-Autumn Festival (15th day of the 8th month), all in China
 * Standard Time / Taiwan time (UTC+8). Source: the Hong Kong Observatory's published "Gregorian-Lunar Calendar Conversion
 * Table" for each year (https://www.hko.gov.hk/en/gts/time/calendar/text/files/T<year>e.txt), read for the first non-leap
 * month 1 / 5 / 8 (2028 has a second 5th month; the festival is in the first one). Checked against Node's ICU Chinese
 * calendar (agrees to the day except 2027 and 2030, where the new moon is within minutes of midnight and ICU's own
 * astronomy lands a day off; the published tables and the almanac say 2027-02-06 and 2030-02-03) in
 * tests_office_holidays.js. Outside 2026–2035 the lunar festivals answer null (never a guess).
 */
(function (root) {
  'use strict';

  // [month, day] of each festival's day, by year.
  const LUNAR = {
    2026: { lny: [2, 17], dragon: [6, 19], mid: [9, 25] },
    2027: { lny: [2, 6], dragon: [6, 9], mid: [9, 15] },
    2028: { lny: [1, 26], dragon: [5, 28], mid: [10, 3] },
    2029: { lny: [2, 13], dragon: [6, 16], mid: [9, 22] },
    2030: { lny: [2, 3], dragon: [6, 5], mid: [9, 12] },
    2031: { lny: [1, 23], dragon: [6, 24], mid: [10, 1] },
    2032: { lny: [2, 11], dragon: [6, 12], mid: [9, 19] },
    2033: { lny: [1, 31], dragon: [6, 1], mid: [9, 8] },
    2034: { lny: [2, 19], dragon: [6, 20], mid: [9, 27] },
    2035: { lny: [2, 8], dragon: [6, 10], mid: [9, 16] },
  };

  const dn = (y, m, d) => Math.round(Date.UTC(y, m - 1, d) / 864e5);        // a calendar day as a number of days
  const fromDn = n => { const t = new Date(n * 864e5); return { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate() }; };

  // The 4th Thursday of November.
  function thanksgiving(y) {
    const first = new Date(Date.UTC(y, 10, 1)).getUTCDay();                  // 0 = Sunday
    return { y, m: 11, d: 1 + ((4 - first + 7) % 7) + 21 };
  }

  const lunarDay = (y, key) => { const t = LUNAR[y]; return t ? { y, m: t[key][0], d: t[key][1] } : null; };
  const span = (from, to) => from && to ? { from: dn(from.y, from.m, from.d), to: dn(to.y, to.m, to.d) } : null;
  const around = (day, before, after) => day ? span(fromDn(dn(day.y, day.m, day.d) - before), fromDn(dn(day.y, day.m, day.d) + after)) : null;

  // In priority order. `window(y)` → {from, to} in day numbers for the window that starts in calendar year y (null: not known).
  const FESTIVALS = [
    { id: 'newyear', region: 'shared', name: { zh: '新年', en: 'New Year' }, ready: true,
      windows: y => [span({ y: y - 1, m: 12, d: 31 }, { y, m: 1, d: 1 }), span({ y, m: 12, d: 31 }, { y: y + 1, m: 1, d: 1 })] },
    { id: 'lunarNewYear', region: 'tw', name: { zh: '農曆新年', en: 'Lunar New Year' }, ready: false,
      windows: y => { const d = lunarDay(y, 'lny'); return [d ? span(fromDn(dn(d.y, d.m, d.d) - 8), fromDn(dn(d.y, d.m, d.d) + 14)) : null]; } },
    { id: 'christmas', region: 'us', name: { zh: '聖誕節', en: 'Christmas' }, ready: true,
      windows: y => [span({ y, m: 12, d: 1 }, { y, m: 12, d: 26 })] },
    { id: 'thanksgiving', region: 'us', name: { zh: '感恩節', en: 'Thanksgiving' }, ready: false,
      windows: y => { const t = thanksgiving(y); return [around(t, 6, 0)]; } },
    { id: 'halloween', region: 'us', name: { zh: '萬聖節', en: 'Halloween' }, ready: false,
      windows: y => [span({ y, m: 10, d: 24 }, { y, m: 10, d: 31 })] },
    { id: 'midAutumn', region: 'tw', name: { zh: '中秋節', en: 'Mid-Autumn Festival' }, ready: false,
      windows: y => [around(lunarDay(y, 'mid'), 5, 0)] },
    { id: 'dragonBoat', region: 'tw', name: { zh: '端午節', en: 'Dragon Boat Festival' }, ready: false,
      windows: y => [around(lunarDay(y, 'dragon'), 5, 0)] },
    { id: 'independence', region: 'us', name: { zh: '美國獨立紀念日', en: 'US Independence Day' }, ready: false,
      windows: y => [span({ y, m: 7, d: 1 }, { y, m: 7, d: 4 })] },
    { id: 'valentine', region: 'shared', name: { zh: '情人節', en: "Valentine's Day" }, ready: false,
      windows: y => [span({ y, m: 2, d: 10 }, { y, m: 2, d: 14 })] },
  ];
  const BY_ID = Object.fromEntries(FESTIVALS.map(f => [f.id, f]));

  // A Date (its local year, month, day) or {y, m, d}.
  function ymd(date) {
    if (date == null) return null;
    if (typeof date === 'object' && !(date instanceof Date) && 'y' in date) return { y: +date.y, m: +date.m, d: +date.d };
    const t = date instanceof Date ? date : new Date(date);
    return isNaN(t) ? null : { y: t.getFullYear(), m: t.getMonth() + 1, d: t.getDate() };
  }

  // The year the New Year banner says: the coming one from Dec 31, the new one on Jan 1; a preview (any other day) says next year.
  function bannerYear(date) {
    const t = ymd(date); if (!t) return null;
    return t.m === 1 ? t.y : t.y + 1;
  }

  // Which festival's window holds this day (the first in priority order), or null.
  function holidayOn(date) {
    const t = ymd(date); if (!t) return null;
    const n = dn(t.y, t.m, t.d);
    for (const f of FESTIVALS) {
      for (const y of [t.y - 1, t.y, t.y + 1]) {
        const ws = f.windows(y);
        if (ws.some(w => w && n >= w.from && n <= w.to)) return { id: f.id, name: f.name, region: f.region, ready: f.ready, year: bannerYear(t) };
      }
    }
    return null;
  }

  const byId = id => BY_ID[id] || null;
  // The festivals the office has drawings for, in priority order (the settings' preview list).
  const readyList = () => FESTIVALS.filter(f => f.ready).map(f => ({ id: f.id, name: f.name, region: f.region }));
  const list = () => FESTIVALS.map(f => ({ id: f.id, name: f.name, region: f.region, ready: f.ready }));
  // The window(s) of a festival in the year a window starts in, as {from, to} {y, m, d} pairs (tests and docs).
  const windowOf = (id, y) => { const f = BY_ID[id]; return f ? f.windows(y).filter(Boolean).map(w => ({ from: fromDn(w.from), to: fromDn(w.to) })) : []; };

  const api = { LUNAR, FESTIVALS, holidayOn, bannerYear, thanksgiving, byId, readyList, list, windowOf, ymd };
  root.SFOfficeHolidays = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : typeof globalThis !== 'undefined' ? globalThis : this);
