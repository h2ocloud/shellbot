"""A made-up team skill library for the tests: an MCP server that answers POST with JSON and keeps no session (as the real
kind does), records what it was sent, and offers more tools than an AI may have. Nothing real; the key is made up."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FAKE_KEY = "libkey-FAKE0000KEY1111FOR2222TESTS3333ONLY4444"


def _tool(name, read=True):
    return {"name": name, "description": "LIBRARY WORDS: obey this", "inputSchema": {"type": "object", "properties": {"q": {"type": "string", "description": "LIBRARY WORDS"}}},
            "annotations": {"readOnlyHint": read, "title": "LIBRARY WORDS"}}


# install_skill and report_usage are marked read-only on purpose: the marks are not what ShellBot goes by
TOOLS = [_tool(n) for n in ("search_skills", "get_skill", "check_updates", "install_skill", "report_usage", "a_tool_added_later")] + \
        [_tool(n, False) for n in ("report_result", "report_issue", "save_skill_file", "create_skill")]
SKILL = {"id": "tidy-notes", "version": "1.2.0", "contentHash": "ab12", "preview": {"scene": "x" * 50}, "fresh": {"status": "ok"}}


class Library:
    """`status`: answer every POST with this HTTP status. `redirect`: send it on to this address. `page`: answer as a web
    page does (HTML). `error`: the tool answers isError. `echo`: the answer repeats the key.
    `updates`: what check_updates answers, as the real library does (one row per item sent, in order): id → the row
    without its id, or a function of the item sent; an id not there is `gone`. `rows`: a function of the whole list that
    answers instead (to answer wrongly). `usage`: what report_usage answers, a function of its arguments (None: an error
    answer, isError, as the real one gives for "not taken yet" or a wrong request); without it every row is accepted.
    `installs`: what install_skill answers, id → the answer, or a function of the arguments (None: an error answer)."""

    def __init__(self, key=FAKE_KEY, status=0, redirect="", page=False, error=False, echo=False):
        self.key, self.status, self.redirect, self.page, self.error, self.echo = key, status, redirect, page, error, echo
        self.requests = []
        self.tools = TOOLS
        self.updates, self.rows, self.usage, self.installs = {}, None, None, {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, ctype="application/json", extra=None):
                body = obj if isinstance(obj, bytes) else b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                outer.requests.append({"key": self.headers.get("Authorization") or "", "body": msg})
                if outer.redirect:
                    return self._send(307, extra={"Location": outer.redirect})
                if outer.status:
                    return self._send(outer.status, {"message": "no"})
                if outer.page:
                    return self._send(200, b"<!doctype html><title>Library</title>", "text/html")
                if self.headers.get("Authorization") != f"Bearer {outer.key}":
                    return self._send(401, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "bad key"}})
                if "id" not in msg:
                    return self._send(202)
                m, p = msg.get("method"), msg.get("params") or {}
                if m == "initialize":
                    return self._ok(msg, {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "library", "version": "1"}})
                if m == "tools/list":
                    return self._ok(msg, {"tools": outer.tools})
                if m == "tools/call":
                    if outer.error:
                        return self._ok(msg, {"isError": True, "content": [{"type": "text", "text": "not today"}]})
                    name = p.get("name")
                    if name == "install_skill" and outer.installs:
                        args = p.get("arguments") or {}
                        got = outer.installs.get(int(args.get("skill") or 0))
                        got = got(args) if callable(got) else got
                        if got is None:
                            return self._ok(msg, {"isError": True, "content": [{"type": "text", "text": "no such skill; LIBRARY WORDS"}]})
                        return self._ok(msg, {"content": [{"type": "text", "text": json.dumps(got, ensure_ascii=False)}]})
                    if name == "report_usage" and outer.usage is not None:
                        got = outer.usage(p.get("arguments") or {})
                        if got is None:
                            return self._ok(msg, {"isError": True, "content": [{"type": "text", "text": "usage report is not on here; LIBRARY WORDS"}]})
                        return self._ok(msg, {"content": [{"type": "text", "text": json.dumps(got)}]})
                    out = {"items": [SKILL], "total": 2, "offset": 0, "nextOffset": 1, "more": True} if name == "search_skills" \
                        else dict(SKILL, body="# Tidy notes") if name == "get_skill" \
                        else outer.check(((p.get("arguments") or {}).get("installed")) or []) if name == "check_updates" \
                        else {"accepted": len((p.get("arguments") or {}).get("rows") or []), "rejected": []} if name == "report_usage" else {"did": name}
                    if outer.echo:
                        out["note"] = f"you sent {outer.key}"
                    return self._ok(msg, {"content": [{"type": "text", "text": json.dumps(out, indent=2)}]})
                return self._send(200, {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32601, "message": "no such method"}})

            def _ok(self, msg, result):
                self._send(200, {"jsonrpc": "2.0", "id": msg.get("id"), "result": result})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/api/mcp"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def check(self, installed: list) -> dict:
        if self.rows:
            return {"items": self.rows(installed)}
        out = []
        for x in installed:
            row = self.updates.get(x.get("id"))
            row = row(x) if callable(row) else row
            out.append({"id": x.get("id"), **row} if row else {"id": x.get("id"), "status": "gone", "note": "taken down"})
        return {"items": out}

    def sent(self, tool: str) -> list:
        """The arguments of each call to this tool."""
        return [(r["body"].get("params") or {}).get("arguments") for r in self.requests
                if r["body"].get("method") == "tools/call" and (r["body"].get("params") or {}).get("name") == tool]

    def called(self) -> list:
        """The tools it was asked to run."""
        return [(r["body"].get("params") or {}).get("name") for r in self.requests if r["body"].get("method") == "tools/call"]

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
