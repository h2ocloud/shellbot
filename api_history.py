"""Api mixin — scroll-history overlay domain（God-class 分批拆解 第一批）.

上滾歷史的完整鏈路：transcript 來源（AI 分頁 source of truth）→ pyte
alt-screen 重建 → tmux capture，共用 _dedupe_history_lines 去重管線；
含 history_audit 自檢與 pyte SGR 樣式重建。行為與 main.py 內時期
byte-identical，僅搬家。回歸測試：tests_history_dedup.py。
"""

import json
import os
import re
import sqlite3
import subprocess
import time
import unicodedata
from pathlib import Path

import agent_status
import tmux_sessions
from sf_log import _swallow  # noqa: F401


class HistoryApiMixin:
    _ANSI_STRIP_RE = re.compile(
        r'\x1b\[[0-9;?!<>=]*[@-~]'
        r'|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)'
        r'|\x1b[()][A-Z0-9]'
        r'|\x1b[=>78cN]'
    )

    _NORM_WHITESPACE_RE = re.compile(r'\s+')

    _TMUX_STATUS_RE = re.compile(r'^\s*\[sf_[^\]]+\]\s+\d+:\S+.*\[\d+,\d+\]')

    @staticmethod
    def _visual_width(s: str) -> int:
        """Approx terminal cell width. CJK/fullwidth count 2, control 0,
        everything else 1. Used for dedup thresholds so CJK lines (4 chars
        = 8 cells) aren't mis-treated as 'too short to dedup'."""
        w = 0
        for ch in s:
            o = ord(ch)
            if o < 0x20 or o == 0x7f:
                continue
            ea = unicodedata.east_asian_width(ch)
            w += 2 if ea in ("W", "F") else 1
        return w

    _PYTE_FG_SGR = {
        'black': '30', 'red': '31', 'green': '32', 'brown': '33',
        'blue': '34', 'magenta': '35', 'cyan': '36', 'white': '37',
        'brightblack': '90', 'brightred': '91', 'brightgreen': '92',
        'brightbrown': '93', 'brightblue': '94', 'brightmagenta': '95',
        'brightcyan': '96', 'brightwhite': '97',
    }

    _PYTE_BG_SGR = {
        'black': '40', 'red': '41', 'green': '42', 'brown': '43',
        'blue': '44', 'magenta': '45', 'cyan': '46', 'white': '47',
        'brightblack': '100', 'brightred': '101', 'brightgreen': '102',
        'brightbrown': '103', 'brightblue': '104', 'brightmagenta': '105',
        'bfightmagenta': '105',
        'brightcyan': '106', 'brightwhite': '107',
    }

    @classmethod
    def _pyte_char_sgr(cls, c):
        """(sgr_params, paints_bg) for one pyte Char. sgr_params is ''
        when the char is unstyled; paints_bg says whether a trailing
        space in this style is visible (bg color / reverse video) and
        therefore must survive rstrip.

        Fidelity vs tmux -e: everything pyte models is reconstructed
        (bold/italics/underscore/blink/reverse/strikethrough, 16-color
        names, 256/truecolor as hex). KNOWN GAP — dim (SGR 2): pyte
        0.8.2's Char has no faint field, the attribute is dropped at
        parse time, so dim text (Claude Code's muted grays) renders at
        full brightness from the pyte source. Unfixable at this layer;
        if a "亮度不對" report carries source=pyte, this is why."""
        parts = []
        paints = False
        if getattr(c, 'bold', False):
            parts.append('1')
        if getattr(c, 'italics', False):
            parts.append('3')
        if getattr(c, 'underscore', False):
            parts.append('4')
        if getattr(c, 'blink', False):
            parts.append('5')
        if getattr(c, 'reverse', False):
            parts.append('7')
            paints = True
        if getattr(c, 'strikethrough', False):
            parts.append('9')
        fg = getattr(c, 'fg', 'default') or 'default'
        if fg != 'default':
            if fg in cls._PYTE_FG_SGR:
                parts.append(cls._PYTE_FG_SGR[fg])
            elif len(fg) == 6:
                try:
                    parts.append('38;2;%d;%d;%d' % (
                        int(fg[0:2], 16), int(fg[2:4], 16), int(fg[4:6], 16)))
                except ValueError:
                    pass
        bg = getattr(c, 'bg', 'default') or 'default'
        if bg != 'default':
            if bg in cls._PYTE_BG_SGR:
                parts.append(cls._PYTE_BG_SGR[bg])
                paints = True
            elif len(bg) == 6:
                try:
                    parts.append('48;2;%d;%d;%d' % (
                        int(bg[0:2], 16), int(bg[2:4], 16), int(bg[4:6], 16)))
                    paints = True
                except ValueError:
                    pass
        return ';'.join(parts), paints

    @classmethod
    def _pyte_row_text(cls, row, cols, ansi):
        """Render one pyte buffer row (StaticDefaultDict col -> Char).

        NOTE: a pyte history row is a DICT — iterating it yields int
        column keys, not Chars. The old `for c in row` + getattr(c,
        'data', ' ') therefore rendered every history row as pure
        spaces, so the alt-screen pyte source always failed the length
        gate and silently fell through to tmux (whose normal-screen
        scrollback doesn't have the alt-screen content — the exact
        "上滾看到不對的歷史" complaint). Index by column instead.
        """
        cells = []
        for col in range(cols):
            try:
                c = row[col]
            except Exception:
                break
            ch = getattr(c, 'data', ' ')
            if ch == '':
                continue
            if ch is None:
                ch = ' '
            if ansi:
                sgr, paints = cls._pyte_char_sgr(c)
            else:
                sgr, paints = '', False
            cells.append((sgr, paints, ch))
        while cells and cells[-1][2] == ' ' and not cells[-1][1]:
            cells.pop()
        out = []
        cur = ''
        for sgr, _, ch in cells:
            if ansi and sgr != cur:
                out.append('\x1b[0m' if not sgr else '\x1b[0;' + sgr + 'm')
                cur = sgr
            out.append(ch)
        if cur:
            out.append('\x1b[0m')
        return ''.join(out)

    @classmethod
    def _pyte_history_text(cls, slot, ansi: bool = False) -> str:
        """Render a bridge slot's pyte buffer as text — scrollback history
        followed by the current visible screen. With ansi=True each row
        carries SGR codes rebuilt from pyte Char attributes, so the
        overlay shows the same colors tmux -e would give.

        pyte.HistoryScreen exposes:
          - screen.history.top   deque of {col: Char} rows (older rows)
          - screen.history.bottom deque (after-current rows; usually empty)
          - screen.buffer        {row: {col: Char}} for the current screen
          - screen.display       list[str] of currently rendered rows

        Raises nothing — caller falls back to tmux on any failure.
        """
        try:
            cols = slot.screen.columns
        except Exception:
            cols = 200
        out = []
        try:
            top = slot.screen.history.top
        except Exception:
            top = []
        for row in top:
            try:
                rendered = cls._pyte_row_text(row, cols, ansi)
            except Exception:
                continue
            out.append((cls._ANSI_STRIP_RE.sub('', rendered) if ansi else rendered, rendered))
        if ansi:
            try:
                buf = slot.screen.buffer
                lines = slot.screen.lines
            except Exception:
                buf, lines = {}, 0
            for y in range(lines):
                row = buf.get(y) if hasattr(buf, 'get') else None
                if row is None:
                    out.append(('', ''))
                    continue
                try:
                    rendered = cls._pyte_row_text(row, cols, True)
                except Exception:
                    continue
                out.append((cls._ANSI_STRIP_RE.sub('', rendered), rendered))
        else:
            try:
                display = slot.screen.display
            except Exception:
                display = []
            for row in display:
                if isinstance(row, str):
                    out.append((row.rstrip(), row.rstrip()))
                else:
                    try:
                        rendered = cls._pyte_row_text(row, cols, False)
                        out.append((rendered, rendered))
                    except Exception:
                        pass
        while out and not out[-1][0].strip():
            out.pop()
        while out and not out[0][0].strip():
            out.pop(0)
        return '\n'.join(rendered for _, rendered in out)

    _BOX_RULE_RE = re.compile(r'[\s\u2500-\u257f|+=_-]+')

    _NORM_NOSPACE_RE = re.compile(r'\s+')

    @classmethod
    def _collapse_redraw_frames(cls, lines, win: int = 100, min_drop: int = 15,
                                max_iter: int = 12):
        """Drop terminal-resize redraw frames from a tmux capture.

        A TUI re-rendering streaming content at a new width leaves several
        wrap-variants of the same logical block in tmux scrollback. They
        share an identical *character* stream (whitespace removed) but wrap
        at different points, defeating line-level dedup.

        Detection is anchor-based and wrap-invariant: normalize each line
        (strip ANSI + remove ALL whitespace), concatenate into one stream,
        and look for a `win`-char window that starts at one line boundary
        and recurs at a LATER line boundary. Each redraw frame restarts its
        blocks on fresh lines, so the recurrence marks a redraw boundary.
        Keep everything before the FIRST occurrence and everything from the
        LAST occurrence onward; the dropped middle is stale partial frames
        (the final frame is the current-width, most-complete render).

        Guards against nuking legitimate repeats:
          • win=100 normalized chars ≈ a full line of code/CJK — an
            accidental 100-char recurrence at a line start is vanishingly
            unlikely (a genuine repeated long command is the only realistic
            case, and keeping its last copy is still correct).
          • min_drop: only collapse when ≥15 lines sit between the first and
            last occurrence, so short echoes are never touched.
        Runs in O(lines) per pass via a line-start window index.
        """
        def _norm(s):
            return cls._NORM_NOSPACE_RE.sub('', cls._ANSI_STRIP_RE.sub('', s))

        for _ in range(max_iter):
            sigs = [_norm(l) for l in lines]
            starts = []
            off = 0
            for ns in sigs:
                starts.append(off)
                off += len(ns)
            total = off
            if total < win * 2:
                break
            N = ''.join(sigs)
            from collections import defaultdict
            idx = defaultdict(list)
            for li, (st, ns) in enumerate(zip(starts, sigs)):
                if len(ns) < 8 or st + win > total:
                    continue
                idx[N[st:st + win]].append(li)
            changed = False
            for li, (st, ns) in enumerate(zip(starts, sigs)):
                if len(ns) < 8 or st + win > total:
                    continue
                occ = idx.get(N[st:st + win])
                if not occ or occ[-1] <= li:
                    continue
                l_last = occ[-1]
                if l_last - li < min_drop:
                    continue
                a = starts[li]
                b = starts[l_last]
                if not N[b:].startswith(N[a:b]):
                    continue
                lines = lines[:li] + lines[l_last:]
                changed = True
                break
            if not changed:
                break
        return lines

    @staticmethod
    def _cjk_cells(s: str) -> int:
        """Count visual cells contributed by CJK/fullwidth chars only. Used
        to gate the non-consecutive dedup pass: we only want to collapse
        duplicates that look like Claude Code's streaming CJK redraw, NOT
        legitimate repeats in source code (`return null;` appearing three
        times should stay three times)."""
        cells = 0
        for ch in s:
            if unicodedata.east_asian_width(ch) in ("W", "F"):
                cells += 2
        return cells

    def get_clean_history(self, sid: str, max_lines: int = 10000,
                          ansi: bool = True, cols: int = 0) -> str:
        """Return scroll-back history for the overlay, with streaming
        redraw noise collapsed.

        Strategy (v0.11.60 — fixed "上滾看到不對的歷史"):

        Claude Code / Codex / vim all enter the ALTERNATE screen buffer
        via `\\x1b[?1049h` when they start their TUI. In alt-screen mode,
        `tmux capture-pane -S -N` returns the NORMAL-screen scrollback —
        i.e. whatever was on the terminal BEFORE the alt-screen was
        entered, NOT the rows that just scrolled out of the alt-screen
        viewport during the current long reply. So when a user's single
        reply ran longer than one screen and they scrolled up to read the
        beginning, the overlay would dutifully show the previous shell
        prompt / unrelated history — the user's exact complaint.

        Fix: detect alt-screen via `#{alternate_on}` and switch source.
        pyte's HistoryScreen, fed by the bridge directly from PTY bytes,
        IS aware of alt-screen line-feeds (its `history.top` deque accrues
        rows regardless of which buffer is active), so it has the actual
        recent reply content. Outside alt-screen mode tmux is still
        primary — pyte's history cap is smaller. Both sources can now
        carry ANSI styling (tmux via `-e`, pyte via Char-attribute
        reconstruction) so the overlay renders colors either way.
        """
        s = self.sessions.get(sid)
        if not s or not getattr(s, '_tmux_name', None):
            resp = self._pyte_fallback_response(sid, ansi=ansi)
            try:
                if not json.loads(resp).get("success"):
                    t = self._transcript_history_response(s, sid, ansi, cols) if s else None
                    if t:
                        return t
            except Exception:
                _swallow(f"get_clean_history.transcript:{sid}")
            return resp


        in_alt_screen = False
        try:
            r_alt = subprocess.run(
                ["tmux", "display-message", "-p", "-t", tmux_sessions.pane_target(s._tmux_name),
                 "#{alternate_on}"],
                capture_output=True, text=True, timeout=2,
            )
            in_alt_screen = (r_alt.stdout.strip() == "1")
        except Exception:
            _swallow("Api.get_clean_history:3563")

        if in_alt_screen:
            if self._is_opencode_cmd(getattr(s, "cmd", "")) or agent_status._worker_kind(getattr(s, "cmd", "")) == "grok":
                try:
                    resp = self._transcript_history_response(s, sid, ansi, cols)
                    if resp:
                        return resp
                except Exception:
                    _swallow(f"get_clean_history.opencode:{sid}")
            slot = None
            for candidate_bridge in (self.bridge, self.line_bridge):
                if candidate_bridge is None:
                    continue
                try:
                    slot = candidate_bridge.slots.get(sid)
                except Exception:
                    slot = None
                if slot is not None:
                    break
            if slot is not None and getattr(slot, 'screen', None) is not None:
                try:
                    text = self._pyte_history_text(slot, ansi=ansi)
                except Exception:
                    text = ""
                if text:
                    text = self._dedupe_history_lines(text.split("\n"), ansi)
                plain = self._ANSI_STRIP_RE.sub('', text) if ansi else text
                _rows = 24
                try:
                    _rows = int(getattr(slot.screen, "lines", 0)) or 24
                except Exception:
                    pass
                _has_history = bool(plain) and len(plain.split("\n")) > _rows * 1.5
                if plain and len(plain) > 64 and _has_history:
                    return json.dumps({
                        "success": True,
                        "text": text,
                        "ansi": ansi,
                        "source": "pyte (alt-screen)",
                    })
            try:
                resp = self._transcript_history_response(s, sid, ansi, cols)
                if resp:
                    return resp
            except Exception:
                _swallow(f"get_clean_history.transcript:{sid}")
        try:
            cmd = ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(s._tmux_name),
                   "-S", f"-{max_lines}"]
            if ansi:
                cmd.append("-e")
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if r.returncode != 0:
                return json.dumps({"success": False, "reason": r.stderr[-200:], "text": ""})
            text = self._dedupe_history_lines(r.stdout.split("\n"), ansi)
            return json.dumps({
                "success": True,
                "text": text,
                "ansi": ansi,
                "source": f"tmux ({'normal' if not in_alt_screen else 'alt-fallback'})",
            })
        except Exception as e:
            return json.dumps({"success": False, "reason": str(e), "text": ""})

    def _dedupe_history_lines(self, raw_lines, ansi: bool) -> str:
        """Shared overlay-history cleaning pipeline — BOTH sources (tmux
        capture and pyte reconstruction) must pass through here so every
        dedup fix lands on both. Returns the joined text, each line closed
        with an SGR reset when ansi=True."""
        raw_lines = self._collapse_redraw_frames(raw_lines)
        cleaned = []
        for line in raw_lines:
            line = line.replace("\r", "")
            original = line.rstrip()
            stripped = self._ANSI_STRIP_RE.sub('', original).rstrip() if ansi else original
            if self._TMUX_STATUS_RE.search(stripped):
                continue
            if cleaned and stripped:
                prev_stripped, _ = cleaned[-1]
                if prev_stripped:
                    if prev_stripped.startswith(stripped) and stripped != prev_stripped:
                        continue
                    if stripped.startswith(prev_stripped) and stripped != prev_stripped:
                        cleaned[-1] = (stripped, original)
                        continue
            cleaned.append((stripped, original))

        #     same 交付成果 / 敘事結構 block 5-10× while tokens stream;
        from collections import Counter
        DEDUP_MIN_WIDTH = 8
        REPEAT_GATE_MIN_WIDTH = 20
        REPEAT_GATE_THRESHOLD = 3
        def _key(s_stripped):
            return self._NORM_WHITESPACE_RE.sub(' ', s_stripped).strip()

        def _is_box_rule(s_stripped):
            t = s_stripped.strip()
            return bool(t) and not self._BOX_RULE_RE.sub('', t)
        counts = Counter()
        for stripped, _ in cleaned:
            if _is_box_rule(stripped):
                continue
            if self._visual_width(stripped.strip()) >= REPEAT_GATE_MIN_WIDTH:
                counts[_key(stripped)] += 1
        last_idx_cjk = {}
        last_idx_rep = {}
        for i, (stripped, _) in enumerate(cleaned):
            if _is_box_rule(stripped):
                continue
            k = _key(stripped)
            vw = self._visual_width(stripped.strip())
            is_cjk = (vw >= DEDUP_MIN_WIDTH
                      and self._cjk_cells(stripped.strip()) >= vw * 0.9)
            if is_cjk:
                last_idx_cjk[k] = i
            elif vw >= REPEAT_GATE_MIN_WIDTH and counts[k] >= REPEAT_GATE_THRESHOLD:
                last_idx_rep[k] = i
        final = []
        for i, (stripped, original) in enumerate(cleaned):
            k = _key(stripped)
            vw = self._visual_width(stripped.strip())
            is_cjk = (vw >= DEDUP_MIN_WIDTH
                      and self._cjk_cells(stripped.strip()) >= vw * 0.9)
            if is_cjk:
                if last_idx_cjk.get(k) != i:
                    continue
            elif vw >= REPEAT_GATE_MIN_WIDTH and counts[k] >= REPEAT_GATE_THRESHOLD:
                if last_idx_rep.get(k) != i:
                    continue
            final.append((stripped, original))
        reset = "\x1b[0m" if ansi else ""
        return "\n".join(orig + reset for _, orig in final)

    _TRANSCRIPT_TAIL_BYTES = 2 * 1024 * 1024
    _TRANSCRIPT_MAX_RECORDS = 3000
    _TRANSCRIPT_GROW_BYTES = 256 * 1024 * 1024

    def _transcript_history_response(self, s, sid: str, ansi: bool, cols: int = 0):
        """Overlay text rendered from the session's transcript JSONL, or
        None when this tab has no usable transcript (→ caller falls back to
        the terminal pipeline). Fidelity note: events come from
        agent_status's normalizer, which keeps user/assistant text and
        tool-call one-liners; interleaved thinking is omitted by design."""
        worker = self._worker_ctx(sid, s)
        kind = agent_status._worker_kind(worker["cmd"])
        if kind not in ("claude", "codex", "grok"):
            if self._is_opencode_cmd(worker["cmd"]):
                return self._opencode_history_response(worker, ansi, cols)
            return None
        path = agent_status.resolve_transcript(worker)
        if not path or not os.path.exists(path):
            return None
        if kind == "codex":
            pane = agent_status._tmux_pane_pid(worker.get("tmux_name"))
            hit = (agent_status._lsof_open_jsonl(
                agent_status._pid_tree(pane),
                [agent_status.codex_sessions_root(worker)])
                if pane else None)
            if hit != path:
                return None
        fmt, evs, err = agent_status._read_tail_events(
            path, tail_bytes=self._TRANSCRIPT_TAIL_BYTES,
            max_records=self._TRANSCRIPT_MAX_RECORDS, grow_to_bytes=self._TRANSCRIPT_GROW_BYTES)
        if err or not evs:
            return None
        text = self._render_transcript_overlay(evs, ansi, cols=cols)
        plain = self._ANSI_STRIP_RE.sub('', text) if ansi else text
        if len(plain.strip()) < 400 or plain.count("\n") < 8:
            return None
        return json.dumps({
            "success": True,
            "text": text,
            "ansi": ansi,
            "source": f"transcript ({fmt})",
        })


    _OPENCODE_DB = Path.home() / ".local" / "share" / "opencode" / "opencode.db"

    @staticmethod
    def _is_opencode_cmd(cmd: str) -> bool:
        for tok in (cmd or "").split():
            base = tok.split("/")[-1]
            if "." in base:
                base = base.rsplit(".", 1)[0]
            if base == "opencode":
                return True
        return False

    def _opencode_history_response(self, worker: dict, ansi: bool, cols: int = 0):
        """Overlay text from opencode's SQLite session store, or None
        （→ caller 落回 terminal 管線）. 事件 normalize 成與 claude/codex
        相同的形狀後走同一個 _render_transcript_overlay —— 樣式即與一般
        分頁一致。"""
        try:
            evs = self._opencode_events(worker)
        except Exception:
            _swallow("Api._opencode_history_response")
            return None
        if not evs:
            return None
        if not any(e.get("kind") in ("user_msg", "assistant_text") for e in evs):
            return None
        text = self._render_transcript_overlay(
            evs, ansi, self._SKIN_OPENCODE, cols)
        plain = self._ANSI_STRIP_RE.sub('', text) if ansi else text
        if not plain.strip():
            return None
        return json.dumps({
            "success": True,
            "text": text,
            "ansi": ansi,
            "source": "transcript (opencode)",
        })

    def _opencode_events(self, worker: dict, max_messages: int = 300):
        """讀 opencode.db，回傳 normalized 事件（同 agent_status._norm_* 形狀）。"""
        db = self._OPENCODE_DB
        if not db.exists():
            return []
        ses_id = agent_status.opencode_session_id(worker, db_path=str(db))
        if not ses_id:
            return []
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
        try:
            con.row_factory = sqlite3.Row
            rows = con.execute(
                "SELECT m.id AS mid, m.data AS mdata, m.time_created AS mts,"
                "       p.data AS pdata "
                "FROM (SELECT id, data, time_created FROM message "
                "      WHERE session_id = ? "
                "      ORDER BY time_created DESC, id DESC LIMIT ?) m "
                "JOIN part p ON p.message_id = m.id "
                "ORDER BY m.time_created ASC, m.id ASC, p.id ASC",
                (ses_id, max_messages)).fetchall()
        finally:
            con.close()

        evs = []
        cur_mid = None
        cur_role = ""
        cur_ts = None
        seen_texts = set()

        def _ev_text(role, ts, text):
            text = (text or "").strip()
            if not text:
                return None
            kind = "user_msg" if role == "user" else "assistant_text"
            return {"kind": kind, "ts": ts, "text": text}

        for row in rows:
            if row["mid"] != cur_mid:
                cur_mid = row["mid"]
                seen_texts = set()
                try:
                    md = json.loads(row["mdata"])
                except Exception:
                    md = {}
                cur_role = md.get("role") or ""
                cur_ts = (row["mts"] or 0) / 1000.0 or None
            try:
                pd = json.loads(row["pdata"])
            except Exception:
                continue
            pt = pd.get("type")
            if pt == "text":
                t = (pd.get("text") or "").strip()
                if not t or t in seen_texts:
                    continue
                seen_texts.add(t)
                ev = _ev_text(cur_role, cur_ts, t)
                if ev:
                    evs.append(ev)
            elif pt == "tool":
                inp = (pd.get("state") or {}).get("input") or {}
                target = ""
                for k in ("filePath", "url", "command", "pattern", "path"):
                    v = inp.get(k)
                    if isinstance(v, str) and v:
                        target = v
                        break
                if not target:
                    for v in inp.values():
                        if isinstance(v, str) and v:
                            target = v
                            break
                evs.append({"kind": "tool_call", "ts": cur_ts,
                            "tool": pd.get("tool") or "?",
                            "target": target[:60]})
            elif pt == "step-finish":
                evs.append({"kind": "turn_end", "ts": cur_ts})
        return evs

    _TASK_NOTIF_RE = re.compile(r"<task-notification>.*?</task-notification>", re.S)
    _TASK_NOTIF_SUMMARY_RE = re.compile(r"<summary>(.*?)</summary>", re.S)
    _SYS_REMINDER_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)

    @classmethod
    def _strip_harness_noise(cls, text: str, dim: str, reset: str) -> str:
        """User-role 事件裡的 harness 雜訊 → 摺疊成一行 dim 摘要或移除。"""
        def _notif(m):
            sm = cls._TASK_NOTIF_SUMMARY_RE.search(m.group(0))
            label = sm.group(1).strip() if sm else "背景任務通知"
            return f"{dim}⏺ {label}（內容略）{reset}"
        text = cls._TASK_NOTIF_RE.sub(_notif, text)
        text = cls._SYS_REMINDER_RE.sub("", text)
        return text.strip()

    _MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
    _MD_CODE_RE = re.compile(r"`([^`\n]+)`")
    _MD_HDR_RE = re.compile(r"^(#{1,6})\s+(.*)$")
    _MD_BULLET_RE = re.compile(r"^(\s*)([-*])\s+")
    _MD_NUM_RE = re.compile(r"^(\s*)(\d{1,3}\.)\s+")
    _MD_HR_RE = re.compile(r"^\s*(---+|\*\*\*+)\s*$")
    _ANSI_SGR_RE = re.compile(r"\x1b\[[0-9;]*m")
    _MD_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$")

    _SKIN_DEFAULT = {
        "indent": 0, "right_margin": 0, "wrap": True,
        "user_prefix": "\x1b[1;36m❯ \x1b[0m", "user_cont": "  ",
        "text": "", "head": "\x1b[1m\x1b[36m", "bold": "\x1b[1m",
        "code": "\x1b[38;5;180m", "bullet": "\x1b[36m", "border": "\x1b[2m",
        "quote": "\x1b[2m", "fence": "\x1b[38;5;250m", "dim": "\x1b[2m",
        "bullet_marker": "•", "table_stretch": False, "table_pad": 1,
        "table_row_sep": False,
    }
    _SKIN_OPENCODE = {
        "indent": 5, "right_margin": 2, "wrap": True,
        "user_prefix": "  \x1b[38;2;92;156;245m┃\x1b[0m  ",
        "user_cont": "  \x1b[38;2;92;156;245m┃\x1b[0m  ",
        "user_pad": "  \x1b[38;2;92;156;245m┃\x1b[0m",
        "text": "\x1b[38;2;238;238;238m",
        "head": "\x1b[1m\x1b[38;2;157;124;216m",
        "bold": "\x1b[1m\x1b[38;2;245;167;66m",
        "code": "\x1b[38;2;127;216;143m",
        "bullet": "\x1b[38;2;250;178;131m",
        "border": "\x1b[38;2;128;128;128m",
        "quote": "\x1b[38;2;128;128;128m",
        "fence": "\x1b[38;2;170;170;170m",
        "dim": "\x1b[38;2;128;128;128m",
        "bullet_marker": None, "table_stretch": True, "table_pad": 0,
        "table_row_sep": True,
    }

    @classmethod
    def _disp_width(cls, s: str) -> int:
        """終端顯示寬度（全形算 2、組合字元算 0），ANSI 先剝掉。"""
        s = cls._ANSI_SGR_RE.sub("", s)
        w = 0
        for ch in s:
            if unicodedata.combining(ch):
                continue
            w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        return w

    _CJK_BREAK_AFTER = set("、，。！？；：）」』】》〉…～・,.!?;:)]}")

    @classmethod
    def _wrap_ansi(cls, line: str, width: int):
        """依顯示寬度斷行，續行沿用當下的 SGR 狀態。

        續行的還原方式＝重放「自上一次 reset 起的所有 SGR 序列」。SGR 是狀態機，
        重放等價於還原當下狀態，也不必自己維護一份 attribute 表。

        斷點優先序：空白或標點之後（詞邊界）→ 任意全形字之後 → 硬切。
        """
        if width <= 0 or cls._disp_width(line) <= width:
            return [line]
        out, cur, w, sgr = [], [], 0, ""
        brk_word = brk_any = -1
        i, n = 0, len(line)
        while i < n:
            m = cls._ANSI_SGR_RE.match(line, i)
            if m:
                seq = m.group(0)
                cur.append(seq)
                sgr = "" if seq == "\x1b[0m" else sgr + seq
                i = m.end()
                continue
            ch = line[i]
            cw = 0 if unicodedata.combining(ch) else (
                2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1)
            if w + cw > width and cur:
                brk = brk_word if brk_word > 0 else brk_any
                head, tail = (cur[:brk], cur[brk:]) if brk > 0 else (cur, [])
                out.append("".join(head).rstrip())
                cur = ([sgr] if sgr else []) + tail
                w = cls._disp_width("".join(tail))
                brk_word = brk_any = -1
            cur.append(ch)
            w += cw
            if ch == " " or ch in cls._CJK_BREAK_AFTER:
                brk_word = len(cur)
            if cw == 2:
                brk_any = len(cur)
            i += 1
        if cur:
            out.append("".join(cur).rstrip())
        return out

    @classmethod
    def _md_strip(cls, text: str) -> str:
        """拿掉行內 markdown 標記，只留看得見的字（量寬度用）。"""
        text = cls._MD_BOLD_RE.sub(r"\1", text)
        return cls._MD_CODE_RE.sub(r"\1", text)

    @classmethod
    def _md_inline(cls, text: str, skin) -> str:
        """行內 markdown → ANSI（粗體、行內 code），回到 skin 的內文顏色。"""
        R, TEXT = "\x1b[0m", skin["text"]
        text = cls._MD_BOLD_RE.sub(f"{skin['bold']}\\1{R}{TEXT}", text)
        return cls._MD_CODE_RE.sub(f"{skin['code']}\\1{R}{TEXT}", text)

    @classmethod
    def _md_table_at(cls, lines, i):
        """lines[i] 起是不是 markdown 表格？回 (rows, 下一個 index) 或 None。"""
        if i + 1 >= len(lines) or "|" not in lines[i]:
            return None
        if not cls._MD_TABLE_SEP_RE.match(lines[i + 1]) or "|" not in lines[i + 1]:
            return None

        def cells(ln):
            s = ln.strip()
            if s.startswith("|"):
                s = s[1:]
            if s.endswith("|"):
                s = s[:-1]
            return [c.strip() for c in s.split("|")]

        rows = [cells(lines[i])]
        j = i + 2
        while (j < len(lines) and "|" in lines[j]
               and not cls._MD_TABLE_SEP_RE.match(lines[j])):
            rows.append(cells(lines[j]))
            j += 1
        return rows, j

    @classmethod
    def _render_md_table(cls, rows, skin, width, ansi):
        """markdown 表格 → 方框表。

        撐滿模式（opencode）的欄寬公式是實機反推出來的：每欄先取內容自然寬，
        再把剩餘寬度平分，餘數由左往右各加 1。兩組實測都對得上
        （3 欄 6/6/6 → 28/27/27；2 欄 14/18 → 40/43）。
        """
        n = max(len(r) for r in rows)
        rows = [r + [""] * (n - len(r)) for r in rows]
        pad = skin["table_pad"]
        bare = [[cls._md_strip(c) for c in r] for r in rows]
        nat = [max(cls._disp_width(b[c]) for b in bare) + pad * 2 for c in range(n)]
        if width > 0 and sum(nat) + n + 1 > width:
            return cls._render_md_table_vertical(rows, skin, width, ansi)
        if skin["table_stretch"] and width > 0:
            inner = max(sum(nat), width - (n + 1))
            add, rem = divmod(inner - sum(nat), n)
            w = [nat[c] + add + (1 if c < rem else 0) for c in range(n)]
        else:
            w = nat
        B = skin["border"] if ansi else ""
        HEAD = skin["head"] if ansi else ""
        TEXT = skin["text"] if ansi else ""
        R = "\x1b[0m" if ansi else ""

        def rule(left, mid, right):
            return B + left + mid.join("─" * x for x in w) + right + R

        def row(cells, head=False):
            col = HEAD if head else TEXT
            parts = []
            for c, cell in enumerate(cells):
                plain = cls._md_strip(cell)
                shown = plain if (head or not ansi) else cls._md_inline(cell, skin)
                fill = " " * max(0, w[c] - cls._disp_width(plain) - pad)
                body = " " * pad + shown + fill
                parts.append(f"{col}{body}{R}" if col else body)
            return B + "│" + R + (B + "│" + R).join(parts) + B + "│" + R

        out = [rule("┌", "┬", "┐"), row(rows[0], head=True), rule("├", "┼", "┤")]
        for idx, r in enumerate(rows[1:]):
            if idx and skin["table_row_sep"]:
                out.append(rule("├", "┼", "┤"))
            out.append(row(r))
        out.append(rule("└", "┴", "┘"))
        return out

    _VERTICAL_TABLE_RULE = 40

    @classmethod
    def _render_md_table_vertical(cls, rows, skin, width, ansi):
        """太寬的表格 → 每列一個「欄名: 值」區塊，區塊間一條細線（最後一塊後面沒有）。
        格式照 Claude Code 2.1.284 的活畫面：欄名粗體加冒號，值太長由後面的斷行處理。"""
        label = [cls._md_strip(h).strip() or f"({i + 1})" for i, h in enumerate(rows[0])]
        B, BOLD = (skin["border"], skin["bold"]) if ansi else ("", "")
        TEXT, R = (skin["text"], "\x1b[0m") if ansi else ("", "")
        rule = B + "─" * min(cls._VERTICAL_TABLE_RULE, width) + R
        out = []
        for idx, r in enumerate(rows[1:]):
            if idx:
                out.append(rule)
            for c, cell in enumerate(r):
                value = cls._md_inline(cell, skin) if ansi else cls._md_strip(cell)
                out.append(f"{TEXT}{BOLD}{label[c]}:{R}{TEXT} {value}{R}" if value
                           else f"{BOLD}{label[c]}:{R}")
        return out or [rule]

    @classmethod
    def _md_ansi_lines(cls, text: str, ansi: bool, skin=None, width: int = 0):
        if not ansi:
            return text.splitlines()
        skin = skin or cls._SKIN_DEFAULT
        R = "\x1b[0m"
        TEXT, HEAD = skin["text"], skin["head"]
        BULLET, DIM = skin["bullet"], skin["dim"]
        src = text.splitlines()
        out = []
        in_fence = False
        i = 0
        while i < len(src):
            ln = src[i]
            if ln.lstrip().startswith("```"):
                in_fence = not in_fence
                out.append(f"{DIM}{ln}{R}")
                i += 1
                continue
            if in_fence:
                out.append(f"{skin['fence']}{ln}{R}")
                i += 1
                continue
            tbl = cls._md_table_at(src, i)
            if tbl:
                rows, i = tbl
                out.extend(cls._render_md_table(rows, skin, width, ansi))
                continue
            i += 1
            m = cls._MD_HDR_RE.match(ln)
            if m:
                out.append(f"{HEAD}{m.group(2)}{R}")
                continue
            if cls._MD_HR_RE.match(ln):
                out.append(f"{DIM}{'─' * (width if width > 0 else 40)}{R}")
                continue
            if ln.lstrip().startswith(">"):
                out.append(f"{skin['quote']}{ln}{R}")
                continue
            marker = skin["bullet_marker"]
            if marker:
                ln = cls._MD_BULLET_RE.sub(f"\\1{BULLET}{marker}{R}{TEXT} ", ln, count=1)
            else:
                ln = cls._MD_BULLET_RE.sub(f"\\1{BULLET}\\2{R}{TEXT} ", ln, count=1)
            ln = cls._MD_NUM_RE.sub(f"\\1{BULLET}\\2{R}{TEXT} ", ln, count=1)
            ln = cls._md_inline(ln, skin)
            out.append(TEXT + ln if TEXT else ln)
        if skin["wrap"]:
            wrapped = []
            for ln in out:
                wrapped.extend(cls._wrap_ansi(ln, width))
            out = wrapped
        return out

    @classmethod
    def _render_transcript_overlay(cls, evs, ansi: bool, skin=None,
                                   cols: int = 0) -> str:
        """Normalized transcript events → terminal-styled conversation text.

        Styling follows the tab's skin so the overlay reads like that harness's
        live TUI: the user marker, indent, palette and table style are the ones
        measured from the real app. Harness noise is collapsed, tool calls are
        dim one-liners, decision requests are yellow. Every styled line closes
        with an SGR reset. `cols` is the live pane width — the renderer needs it
        to size tables and rules the way the TUI does; 0 means unknown, and
        everything falls back to unwrapped, content-sized output."""
        skin = skin or cls._SKIN_DEFAULT
        indent = " " * skin["indent"]
        width = max(0, cols - skin["indent"] - skin["right_margin"]) if cols else 0
        DIM = skin["dim"] if ansi else ""
        YEL = "\x1b[33m" if ansi else ""
        RED = "\x1b[31m" if ansi else ""
        R = "\x1b[0m" if ansi else ""
        u_first = skin["user_prefix"] if ansi else "❯ "
        u_cont = skin["user_cont"] if ansi else "  "
        u_width = (max(0, cols - cls._disp_width(u_first) - skin["right_margin"])
                   if cols and skin["wrap"] else 0)
        out = []
        pending_tools = []

        def _flush_tools():
            if not pending_tools:
                return
            if len(pending_tools) <= 2:
                for tool, tgt in pending_tools:
                    out.append(f"{indent}{DIM}⏺ {tool}({tgt}){R}")
            else:
                from collections import Counter
                counts = Counter(t for t, _ in pending_tools)
                summary = "、".join(
                    f"{t} ×{n}" if n > 1 else t for t, n in counts.most_common())
                out.append(f"{indent}{DIM}⏺ {summary}{R}")
            pending_tools.clear()

        for ev in evs:
            k = ev.get("kind")
            if k == "tool_call":
                pending_tools.append((ev.get("tool") or "?", ev.get("target") or ""))
                continue
            if k in ("tool_result", "turn_end"):
                continue
            if (k in ("user_msg", "assistant_text", "error")
                    and not (ev.get("text") or "").strip()):
                continue
            _flush_tools()
            if k == "user_msg" and (ev.get("text") or "").strip():
                text = cls._strip_harness_noise(ev["text"], DIM, R)
                text = re.sub(r"\[Image[^\]]*\]", "📎 圖片", text)
                if not text:
                    continue
                if out:
                    out.append("")
                body = cls._md_ansi_lines(text, ansi, skin, u_width)
                if not ansi and u_width:
                    body = [w for ln in body
                            for w in (cls._wrap_ansi(ln, u_width) or [ln])]
                is_notice = cls._ANSI_STRIP_RE.sub('', body[0] if body else '') \
                    .lstrip().startswith("⏺")
                pad = skin.get("user_pad") or ""
                if pad and not is_notice:
                    out.append(pad)
                for i, ln in enumerate(body):
                    if is_notice:
                        out.append(indent + ln + R)
                    else:
                        out.append((u_first if i == 0 else u_cont) + ln + R)
                if pad and not is_notice:
                    out.append(pad)
            elif k == "assistant_text" and (ev.get("text") or "").strip():
                if out:
                    out.append("")
                # 空行不要帶縮排：活畫面的空行就是空的，留一排空白會讓
                out.extend(
                    (indent + ln + R) if cls._ANSI_STRIP_RE.sub('', ln).strip() else ""
                    for ln in cls._md_ansi_lines(ev["text"], ansi, skin, width))
            elif k == "decision_req":
                out.append(f"{indent}{YEL}⚠ 等待決策 {ev.get('target', '')}{R}")
            elif k == "error" and ev.get("text"):
                out.append(f"{indent}{RED}✖ {ev['text']}{R}")
        _flush_tools()
        return "\n".join(out)

    def history_audit(self, sid: str) -> str:
        """Self-check for "上滾看到不對的歷史" bugs.

        Compares four snapshots of the same session at the moment of
        capture and writes the full set to disk so a follow-up Claude
        invocation can reason about the discrepancy WITHOUT having to
        guess what the user sees:

          1. `last_extracted` — the AI reply we already sent to TG.
             Ground truth: this is the text the bridge believes the AI
             produced, derived from pyte's screen-diff extractor.
          2. `tmux_cleaned` — what `get_clean_history` returns to the
             scroll-up overlay (post-dedup).
          3. `tmux_raw` — pre-dedup tmux capture-pane, ansi-stripped.
             If something is missing from `tmux_cleaned` but present
             here, the dedup logic is at fault.
          4. `pyte_history` — pyte's own `history.top` rendered as text.
             Independent source — if `tmux_raw` and `pyte_history`
             disagree, the discrepancy points at tmux / pyte fidelity
             rather than dedup.

        Returns a JSON dict containing:
          - `summary`: counts + verdict + path to the on-disk dump
          - `missing_from_overlay`: reply lines that don't appear in the
            tmux_cleaned text (these are exactly the "上滾找不到 reply 上半段"
            cases reported).
          - `noise_in_overlay`: overlay lines that don't appear in
            tmux_raw OR last_extracted — these are spurious entries the
            dedup pass left behind.
        """
        import re as _re

        s = self.sessions.get(sid)
        if not s:
            return json.dumps({"success": False, "message": f"no such session: {sid}"})

        last_extracted = ""
        last_extracted_ts = 0.0
        if self.bridge is not None:
            try:
                slot = self.bridge.slots.get(sid)
            except Exception:
                slot = None
            if slot is not None:
                last_extracted = getattr(slot, "last_extracted_text", "") or ""
                last_extracted_ts = getattr(slot, "last_extraction_ts", 0.0) or 0.0

        tmux_cleaned = ""
        tmux_cleaned_src = ""
        try:
            raw = self.get_clean_history(sid, max_lines=10000, ansi=False)
            r = json.loads(raw) if isinstance(raw, str) else raw
            if r.get("success"):
                tmux_cleaned = r.get("text", "") or ""
                tmux_cleaned_src = r.get("source", "")
        except Exception as e:
            tmux_cleaned_src = f"error: {e}"

        tmux_raw = ""
        if getattr(s, "_tmux_name", None):
            try:
                r_raw = subprocess.run(
                    ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(s._tmux_name),
                     "-S", "-10000"],
                    capture_output=True, text=True, timeout=5,
                )
                if r_raw.returncode == 0:
                    tmux_raw = self._ANSI_STRIP_RE.sub('', r_raw.stdout)
            except Exception:
                _swallow("Api.history_audit:3813")

        pyte_text = ""
        if self.bridge is not None:
            try:
                slot = self.bridge.slots.get(sid)
            except Exception:
                slot = None
            if slot is not None and getattr(slot, "screen", None) is not None:
                try:
                    pyte_text = self._pyte_history_text(slot)
                except Exception:
                    _swallow("Api.history_audit:3826")

        def _norm_lines(text):
            out = []
            for line in (text or "").splitlines():
                norm = _re.sub(r"\s+", " ", line).strip()
                if norm:
                    out.append(norm)
            return out

        reply_lines = _norm_lines(last_extracted)
        overlay_lines = _norm_lines(tmux_cleaned)
        raw_lines = _norm_lines(tmux_raw)

        overlay_set = set(overlay_lines)
        raw_set = set(raw_lines)
        reply_set = set(reply_lines)

        # overlay line) so wrapped/reflowed rows don't false-flag.
        def _present_anywhere(line, bucket):
            if line in bucket:
                return True
            for cand in bucket:
                if line and (line in cand or cand in line) and len(line) > 6:
                    return True
            return False

        missing_from_overlay = [
            l for l in reply_lines
            if not _present_anywhere(l, overlay_set)
        ]
        # Noise: overlay lines that don't trace back to reply OR raw tmux
        if tmux_cleaned_src.startswith("transcript"):
            noise_in_overlay = []
        else:
            noise_in_overlay = [
                l for l in overlay_lines
                if not _present_anywhere(l, raw_set) and not _present_anywhere(l, reply_set)
            ]

        if tmux_cleaned_src.startswith("transcript"):
            dup_in_overlay = []
        else:
            from collections import Counter as _Counter
            dup_counts = _Counter(
                l for l in overlay_lines if self._visual_width(l) >= 20)
            dup_in_overlay = [
                f"{n}× {l}" for l, n in dup_counts.most_common() if n >= 3]

        diag_dir = Path.home() / ".config" / "shellframe" / "diag"
        try:
            diag_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            _swallow("Api.history_audit:3886")
        ts_tag = time.strftime("%Y%m%d_%H%M%S", time.localtime())
        dump_path = diag_dir / f"history-audit_{sid}_{ts_tag}.txt"
        try:
            with open(dump_path, "w", encoding="utf-8") as f:
                f.write(f"# history_audit  sid={sid}  ts={ts_tag}\n")
                f.write(f"# tmux_cleaned source: {tmux_cleaned_src}\n")
                f.write(f"# last_extracted_ts: {last_extracted_ts}\n")
                f.write(f"# counts: reply={len(reply_lines)} "
                        f"overlay={len(overlay_lines)} raw={len(raw_lines)} "
                        f"pyte_chars={len(pyte_text)}\n")
                f.write(f"# missing_from_overlay={len(missing_from_overlay)} "
                        f"noise_in_overlay={len(noise_in_overlay)}\n\n")
                f.write("===== LAST_EXTRACTED (reply ground-truth) =====\n")
                f.write(last_extracted + "\n\n")
                f.write("===== TMUX_CLEANED (overlay returns this) =====\n")
                f.write(tmux_cleaned + "\n\n")
                f.write("===== TMUX_RAW (pre-dedup) =====\n")
                f.write(tmux_raw + "\n\n")
                f.write("===== PYTE_HISTORY =====\n")
                f.write(pyte_text + "\n\n")
                f.write("===== MISSING_FROM_OVERLAY (reply lines not found in overlay) =====\n")
                for l in missing_from_overlay:
                    f.write("  - " + l + "\n")
                f.write("\n===== NOISE_IN_OVERLAY (overlay lines not in raw OR reply) =====\n")
                for l in noise_in_overlay:
                    f.write("  - " + l + "\n")
                f.write("\n===== DUP_IN_OVERLAY (≥3× wide lines that survived dedup) =====\n")
                for l in dup_in_overlay:
                    f.write("  - " + l + "\n")
        except Exception as e:
            return json.dumps({"success": False, "message": f"dump failed: {e}"})

        verdict_parts = []
        if missing_from_overlay:
            verdict_parts.append(
                f"BUG: {len(missing_from_overlay)} reply line(s) not found in "
                f"scroll-up overlay — '上滾找不到 reply' confirmed."
            )
        if noise_in_overlay:
            verdict_parts.append(
                f"BUG: {len(noise_in_overlay)} overlay line(s) match neither raw tmux "
                f"nor reply — spurious content surfacing."
            )
        if dup_in_overlay:
            verdict_parts.append(
                f"BUG: {len(dup_in_overlay)} distinct line(s) appear ≥3× in the "
                f"cleaned overlay — redraw duplicates slipped through dedup."
            )
        if not verdict_parts:
            if not last_extracted:
                verdict_parts.append(
                    "Inconclusive — no extracted reply on slot yet. "
                    "Send a message, wait for AI reply to land, then re-run."
                )
            else:
                verdict_parts.append("Overlay is consistent with reply + raw bytes.")

        return json.dumps({
            "success": True,
            "message": " ".join(verdict_parts),
            "details": {
                "dump_path": str(dump_path),
                "tmux_source": tmux_cleaned_src,
                "reply_lines": len(reply_lines),
                "overlay_lines": len(overlay_lines),
                "raw_lines": len(raw_lines),
                "pyte_chars": len(pyte_text),
                "missing_count": len(missing_from_overlay),
                "noise_count": len(noise_in_overlay),
                "dup_count": len(dup_in_overlay),
                "missing_sample": missing_from_overlay[:5],
                "noise_sample": noise_in_overlay[:5],
                "dup_sample": dup_in_overlay[:5],
            },
        })

    def _pyte_fallback_response(self, sid: str, ansi: bool = False) -> str:
        """Build a get_clean_history response from the bridge's pyte slot.
        Used when tmux capture isn't available."""
        if not self.bridge:
            return json.dumps({"success": False, "reason": "no tmux", "text": ""})
        try:
            slot = self.bridge.slots.get(sid)
        except Exception:
            slot = None
        if slot is None or getattr(slot, "screen", None) is None:
            return json.dumps({"success": False, "reason": "no tmux", "text": ""})
        try:
            text = self._pyte_history_text(slot, ansi=ansi)
        except Exception:
            text = ""
        if text:
            text = self._dedupe_history_lines(text.split("\n"), ansi)
        plain = self._ANSI_STRIP_RE.sub('', text) if ansi else text
        _rows = 24
        try:
            _rows = int(getattr(slot.screen, "lines", 0)) or 24
        except Exception:
            pass
        _has_history = bool(plain.strip()) and len(plain.split("\n")) > _rows * 1.5
        if plain and plain.strip() and _has_history:
            return json.dumps({
                "success": True, "text": text, "ansi": ansi,
                "source": "pyte (no-tmux)",
            })
        if plain and plain.strip():
            return json.dumps({"success": False, "reason": "only current screen",
                               "text": ""})
        return json.dumps({"success": False, "reason": "no history", "text": ""})
