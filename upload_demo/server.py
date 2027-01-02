#!/usr/bin/env python3
"""上传可视化 demo 的本地服务（纯标准库）。

用法：
    python3 upload_demo/server.py            # 默认 http://127.0.0.1:8765
    PORT=9000 python3 upload_demo/server.py
"""
import os, re, sys, json, time, uuid, threading, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(HERE, "web")
WEB_REAL = os.path.realpath(WEB)
sys.path.insert(0, HERE)
import analyzer as A  # noqa: E402
import build_views as BV  # noqa: E402

MAX_BODY = 200 * 1024 * 1024
RESULTS = {}
ORDER = []
LOCK = threading.Lock()
MAX_RESULTS = 8

MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


def store_result(payload):
    rid = uuid.uuid4().hex[:12]
    index = payload.pop("_index", None)
    with LOCK:
        RESULTS[rid] = {"payload": payload, "index": index}
        ORDER.append(rid)
        while len(ORDER) > MAX_RESULTS:
            old = ORDER.pop(0)
            RESULTS.pop(old, None)
    return rid


def get_entry(rid):
    with LOCK:
        return RESULTS.get(rid)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---------- helpers ----------
    def send_bytes(self, code, body, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, obj, code=200):
        self.send_bytes(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def send_file(self, path):
        if not os.path.isfile(path):
            self.send_json({"error": "not found"}, 404)
            return
        ext = os.path.splitext(path)[1].lower()
        with open(path, "rb") as f:
            body = f.read()
        self.send_bytes(200, body, MIME.get(ext, "application/octet-stream"))

    def read_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        if n > MAX_BODY:
            raise A.AnalyzeError("上传内容过大（> 200MB），demo 暂不支持。")
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise A.AnalyzeError("请求不是合法的 JSON。")

    # ---------- GET ----------
    def do_GET(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            qget = lambda k, default="": (qs.get(k) or [default])[0]

            if path in ("/", "/index.html"):
                return self.send_file(os.path.join(WEB, "index.html"))
            if path == "/favicon.ico":
                return self.send_bytes(204, b"", "image/x-icon")
            if path == "/d3.min.js":
                return self.send_file(os.path.join(ROOT, "vendor", "d3.min.js"))
            if path == "/lp.html":
                return self.send_file(os.path.join(WEB, "lp.html"))
            if path == "/ea.html":
                return self.send_file(os.path.join(WEB, "ea.html"))
            if path.startswith("/api/result/"):
                rid = path[len("/api/result/"):]
                entry = get_entry(rid)
                if entry is None:
                    return self.send_json({"error": "结果已过期或不存在，请回到上传页重新分析"}, 404)
                return self.send_json(entry["payload"])
            if path.startswith("/api/search/"):
                rid = path[len("/api/search/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index"):
                    return self.send_json({"error": "结果已过期或无索引"}, 404)
                items = A.search_entities(entry["index"], qget("q", ""), side=qget("side", "all"), limit=qget("limit", "20"))
                return self.send_json({"items": items})
            if path.startswith("/api/subgraph/"):
                rid = path[len("/api/subgraph/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index"):
                    return self.send_json({"error": "结果已过期或无索引"}, 404)
                idx = entry["index"]
                seed = qget("seed", "")
                if idx["task"] == "lp":
                    g = A.build_lp_subgraph_from_index(idx, seed, hops=qget("hops", "2"), max_nodes=qget("max_nodes", "62"))
                else:
                    g = A.build_ea_subgraph_from_index(idx, seed, side=qget("side", "A"), max_side=qget("max_side", "18"))
                return self.send_json({"graph": g})
            if path.startswith("/api/path/"):
                rid = path[len("/api/path/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index") or entry["index"]["task"] != "lp":
                    return self.send_json({"error": "仅支持链路预测结果的路径查询"}, 404)
                res = A.find_lp_paths(entry["index"], qget("src", ""), qget("dst", ""), max_hops=qget("max_hops", "4"))
                return self.send_json(res)
            if path.startswith("/api/export/"):
                rid = path[len("/api/export/"):]
                entry = get_entry(rid)
                if entry is None:
                    return self.send_json({"error": "结果已过期或不存在"}, 404)
                html_doc = BV.export_offline_html(entry["payload"])
                ds_name = entry["payload"]["base"]["meta"].get("dataset") or "kg-dataset"
                ascii_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", ds_name).strip("-") or "kg-dataset"
                utf8_name = urllib.parse.quote(f"{ds_name}-kg-viz.html")
                body = html_doc.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Disposition", f'attachment; filename="{ascii_slug}-kg-viz.html"; filename*=UTF-8\'\'{utf8_name}')
                self.end_headers()
                self.wfile.write(body)
                return
            # 其余静态文件
            safe = os.path.normpath(path.lstrip("/"))
            full = os.path.realpath(os.path.join(WEB_REAL, safe))
            try:
                in_web = os.path.commonpath([full, WEB_REAL]) == WEB_REAL
            except ValueError:
                in_web = False
            if in_web and os.path.isfile(full):
                return self.send_file(full)
            if path.startswith("/api/expand/"):
                rid = path[len("/api/expand/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index") or entry["index"]["task"] != "lp":
                    return self.send_json({"error": "结果已过期或不支持展开"}, 404)
                req = self.read_json()
                res = A.expand_lp_node(entry["index"], req.get("node", ""), req.get("existing") or [], limit=req.get("limit", 15))
                return self.send_json(res)

            return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            self.send_json({"error": f"服务器错误：{e}"}, 500)

    # ---------- POST ----------
    def do_POST(self):
        try:
            path = self.path.split("?", 1)[0]
            if path == "/api/inspect":
                req = self.read_json()
                res = A.inspect_files(req.get("files") or [])
                return self.send_json(res)

            if path == "/api/analyze":
                req = self.read_json()
                files = req.get("files") or []
                if not files:
                    raise A.AnalyzeError("没有收到文件。")
                task = req.get("task")
                name = (req.get("dataset_name") or "").strip() or None
                t0 = time.time()
                payload = A.analyze(files, req.get("mapping") or {}, task, name)
                rid = store_result(payload)
                return self.send_json({"id": rid, "task": payload["task"], "elapsed": round(time.time() - t0, 1)})

            if path == "/api/example":
                req = self.read_json()
                files, mapping, task, name = A.example_payload(req.get("name") or "fb15k237")
                t0 = time.time()
                payload = A.analyze(files, mapping, task, name)
                rid = store_result(payload)
                return self.send_json({"id": rid, "task": payload["task"], "elapsed": round(time.time() - t0, 1)})

            if path.startswith("/api/expand/"):
                rid = path[len("/api/expand/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index") or entry["index"]["task"] != "lp":
                    return self.send_json({"error": "结果已过期或不支持展开"}, 404)
                req = self.read_json()
                res = A.expand_lp_node(entry["index"], req.get("node", ""), req.get("existing") or [], limit=req.get("limit", 15))
                return self.send_json(res)

            return self.send_json({"error": "not found"}, 404)
        except A.AnalyzeError as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            self.send_json({"error": f"分析失败：{e}"}, 500)


def main():
    port = int(os.environ.get("PORT", "8765"))
    host = os.environ.get("HOST", "127.0.0.1")
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    print(f"上传可视化 demo 已启动： http://{host}:{port}")
    print("按 Ctrl+C 停止；数据只在内存中处理，不会写入磁盘。")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    main()
