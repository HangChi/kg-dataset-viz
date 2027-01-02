#!/usr/bin/env python3
"""上传可视化 demo 的本地服务（纯标准库，支持百万级流式上传与缓存内存控制）。

用法：
    python3 upload_demo/server.py            # 默认 http://127.0.0.1:8765
    PORT=9000 python3 upload_demo/server.py
"""
import atexit, collections, gzip, os, re, shutil, sys, json, tempfile, time, uuid, threading, traceback, urllib.parse, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(HERE, "web")
WEB_REAL = os.path.realpath(WEB)
sys.path.insert(0, HERE)
import analyzer as A  # noqa: E402
import build_views as BV  # noqa: E402

MAX_JSON_BODY = 200 * 1024 * 1024       # 兼容旧版 JSON 请求体上限
MAX_UPLOAD_FILE = 512 * 1024 * 1024     # 流式上传单文件上限（512MB）
MAX_SESSION_BYTES = 1536 * 1024 * 1024  # 单会话解压后总量上限（1.5GB）
MAX_SESSION_FILES = 120
MAX_SESSIONS = 6
SESSION_TTL_SEC = 1800                  # 空闲上传会话 30 分钟自动回收
STREAM_CHUNK = 1024 * 1024              # 1MB 流式分块

RESULTS = {}
ORDER = []
MAX_RESULTS = 8
MAX_INDEX_TRIPLES = 10_000_000          # 内存中保留索引的总三元组预算（防连续百万级分析 OOM）

JOBS = {}
JOB_ORDER = []
MAX_JOBS = 20
ANALYZE_SEM = threading.Semaphore(2)    # 最多 2 个重型分析并发，避免峰值内存翻倍

SESSIONS = {}
SESSION_ORDER = []
LOCK = threading.Lock()
_SID_RE = re.compile(r"^[a-f0-9]{8,32}$")

MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


def _cleanup_dir(d):
    if d and os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)


def _cleanup_all_sessions():
    with LOCK:
        dirs = [s["dir"] for s in SESSIONS.values()]
        SESSIONS.clear()
        SESSION_ORDER.clear()
    for d in dirs:
        _cleanup_dir(d)


atexit.register(_cleanup_all_sessions)


def _safe_rel_name(raw_name):
    s = (raw_name or "").replace("\\", "/").strip()
    parts = [p.strip() for p in s.split("/") if p.strip() and p.strip() not in (".", "..")]
    clean = "/".join(parts)
    clean = re.sub(r"[\x00-\x1f\x7f]+", "", clean)
    return clean or "unnamed"


def _is_junk_member(name):
    low = name.lower()
    base = os.path.basename(name)
    return (
        name.startswith("__MACOSX")
        or "/__MACOSX/" in name
        or base.startswith("._")
        or base == ".DS_Store"
        or low.endswith("/")
    )


def _sweep_expired_sessions(ttl_sec=SESSION_TTL_SEC):
    now = time.time()
    evicted = []
    with LOCK:
        expired = [sid for sid, s in SESSIONS.items() if now - s.get("ts", now) > ttl_sec]
        for sid in expired:
            old_s = SESSIONS.pop(sid, None)
            if sid in SESSION_ORDER:
                SESSION_ORDER.remove(sid)
            if old_s:
                evicted.append(old_s["dir"])
    for d in evicted:
        _cleanup_dir(d)


def _start_ttl_reaper():
    def _loop():
        while True:
            time.sleep(60)
            try:
                _sweep_expired_sessions()
            except Exception:
                pass
    t = threading.Thread(target=_loop, daemon=True)
    t.start()


def _get_or_create_session(sid):
    _sweep_expired_sessions()
    evicted = []
    with LOCK:
        if sid and _SID_RE.match(sid) and sid in SESSIONS:
            sess = SESSIONS[sid]
            sess["ts"] = time.time()
            return sid, sess
        new_sid = sid if (sid and _SID_RE.match(sid)) else uuid.uuid4().hex[:12]
        tdir = tempfile.mkdtemp(prefix=f"kg_viz_{new_sid}_")
        sess = {
            "id": new_sid,
            "dir": tdir,
            "files": collections.OrderedDict(),
            "total_bytes": 0,
            "seq": 0,
            "ts": time.time(),
            "lock": threading.Lock(),
        }
        SESSIONS[new_sid] = sess
        SESSION_ORDER.append(new_sid)
        while len(SESSION_ORDER) > MAX_SESSIONS:
            old_sid = SESSION_ORDER.pop(0)
            old_s = SESSIONS.pop(old_sid, None)
            if old_s:
                evicted.append(old_s["dir"])
    for d in evicted:
        _cleanup_dir(d)
    return new_sid, sess


def _get_session(sid):
    if not sid or not _SID_RE.match(sid):
        return None
    with LOCK:
        sess = SESSIONS.get(sid)
        if sess:
            sess["ts"] = time.time()
        return sess


def _session_file_list(sess):
    return [{"name": f["name"], "size": f["size"]} for f in sess["files"].values()]


def _session_disk_specs(sid):
    sess = _get_session(sid)
    if sess is None:
        raise A.AnalyzeError("上传会话已过期或不存在，请重新选择文件。")
    with sess["lock"]:
        specs = [{"name": f["name"], "path": f["path"]} for f in sess["files"].values() if os.path.isfile(f["path"])]
    if not specs:
        raise A.AnalyzeError("上传会话中还没有文件，请先选择文件。")
    return specs


def _session_put_file(sess, relname, src_path, size):
    """在持有 sess['lock'] 时调用：登记物理文件并更新会话配额。"""
    old = sess["files"].get(relname)
    old_sz = old["size"] if old else 0
    if not old and len(sess["files"]) >= MAX_SESSION_FILES:
        os.unlink(src_path)
        raise A.AnalyzeError(f"单次最多上传 {MAX_SESSION_FILES} 个文件。")
    new_total = sess["total_bytes"] - old_sz + size
    if new_total > MAX_SESSION_BYTES:
        os.unlink(src_path)
        raise A.AnalyzeError(f"文件解压后总量超过 {MAX_SESSION_BYTES // 1024 // 1024}MB 上限。")
    if old and old["path"] != src_path and os.path.isfile(old["path"]):
        try:
            os.unlink(old["path"])
        except OSError:
            pass
    sess["files"][relname] = {"name": relname, "path": src_path, "size": size}
    sess["total_bytes"] = new_total


def store_result(payload):
    rid = uuid.uuid4().hex[:12]
    index = payload.pop("_index", None)
    n_tri = int((index or {}).get("n_triples", 0))
    with LOCK:
        RESULTS[rid] = {"payload": payload, "index": index, "n_triples": n_tri}
        ORDER.append(rid)
        while len(ORDER) > MAX_RESULTS:
            old = ORDER.pop(0)
            RESULTS.pop(old, None)
        while len(ORDER) > 1 and sum(RESULTS[k]["n_triples"] for k in ORDER) > MAX_INDEX_TRIPLES:
            old = ORDER.pop(0)
            RESULTS.pop(old, None)
    return rid


def get_entry(rid):
    with LOCK:
        return RESULTS.get(rid)


def _create_job():
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "status": "queued", "pct": 0, "stage": "排队等待分析", "ts": time.time()}
    with LOCK:
        JOBS[jid] = job
        JOB_ORDER.append(jid)
        while len(JOB_ORDER) > MAX_JOBS:
            old = JOB_ORDER.pop(0)
            JOBS.pop(old, None)
    return job


def _get_job(jid):
    with LOCK:
        j = JOBS.get(jid)
        return dict(j) if j else None


def _run_async_job(job, files, mapping, task, name):
    def cb(pct, stage):
        with LOCK:
            job["pct"] = int(pct)
            job["stage"] = stage
    try:
        with ANALYZE_SEM:
            with LOCK:
                job["status"] = "running"
                job["pct"] = 3
                job["stage"] = "准备解析上传文件"
            t0 = time.time()
            payload = A.analyze(files, mapping, task, name, progress_cb=cb)
            rid = store_result(payload)
            with LOCK:
                job["status"] = "done"
                job["pct"] = 100
                job["stage"] = "分析完成"
                job["result_id"] = rid
                job["task"] = payload["task"]
                job["elapsed"] = round(time.time() - t0, 1)
    except A.AnalyzeError as e:
        with LOCK:
            job["status"] = "error"
            job["error"] = str(e)
    except Exception as e:
        traceback.print_exc()
        with LOCK:
            job["status"] = "error"
            job["error"] = f"分析失败：{e}"


def _build_export_response(entry, override_graph=None):
    payload = entry["payload"]
    if isinstance(override_graph, dict) and isinstance(override_graph.get("nodes"), list) and isinstance(override_graph.get("links"), list):
        base_copy = dict(payload["base"])
        base_copy["graph"] = override_graph
        payload = dict(payload, base=base_copy)
    html_doc = BV.export_offline_html(payload)
    ds_name = payload["base"]["meta"].get("dataset") or "kg-dataset"
    ascii_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", ds_name).strip("-") or "kg-dataset"
    utf8_name = urllib.parse.quote(f"{ds_name}-kg-viz.html")
    return html_doc.encode("utf-8"), ascii_slug, utf8_name


STATIC_ROOT_PAGES = {
    "/index.html": "index.html",
    "/gallery.html": "index.html",
    "/compare.html": "compare.html",
    "/fb15k237-kg-viz.html": "fb15k237-kg-viz.html",
    "/fb15k-kg-viz.html": "fb15k-kg-viz.html",
    "/wn18rr-kg-viz.html": "wn18rr-kg-viz.html",
    "/wn18-kg-viz.html": "wn18-kg-viz.html",
    "/yago310-kg-viz.html": "yago310-kg-viz.html",
    "/ea-dbp15k-zh-en.html": "ea-dbp15k-zh-en.html",
    "/ea-dbp15k-ja-en.html": "ea-dbp15k-ja-en.html",
    "/ea-dbp15k-fr-en.html": "ea-dbp15k-fr-en.html",
}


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
        if n > MAX_JSON_BODY:
            self.close_connection = True
            raise A.AnalyzeError(f"JSON 请求体过大（> {MAX_JSON_BODY // 1024 // 1024}MB），请改用流式上传。")
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise A.AnalyzeError("请求不是合法的 JSON。")

    def handle_stream_upload(self, qs):
        qget = lambda k, default="": (qs.get(k) or [default])[0]
        try:
            content_len = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            content_len = -1
        if content_len < 0:
            self.close_connection = True
            return self.send_json({"error": "缺少有效的 Content-Length 请求头。"}, 400)
        if content_len > MAX_UPLOAD_FILE:
            self.close_connection = True
            return self.send_json({"error": f"单个文件不能超过 {MAX_UPLOAD_FILE // 1024 // 1024}MB。"}, 413)

        relname = _safe_rel_name(qget("name", "unnamed"))
        sid, sess = _get_or_create_session(qget("session", ""))

        # 先流式落盘到临时文件（1MB 分块，服务端恒定低内存）
        with sess["lock"]:
            sess["seq"] += 1
            tmp_path = os.path.join(sess["dir"], f"f_{sess['seq']}.dat")

        received = 0
        try:
            with open(tmp_path, "wb") as out_f:
                remaining = content_len
                while remaining > 0:
                    chunk = self.rfile.read(min(STREAM_CHUNK, remaining))
                    if not chunk:
                        break
                    out_f.write(chunk)
                    received += len(chunk)
                    remaining -= len(chunk)
        except Exception:
            if os.path.isfile(tmp_path):
                os.unlink(tmp_path)
            raise

        added = []
        if relname.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(tmp_path) as zf:
                    with sess["lock"]:
                        for info in zf.infolist():
                            if info.is_dir() or info.file_size == 0:
                                continue
                            raw_member = info.filename.replace("\\", "/")
                            if _is_junk_member(raw_member):
                                continue
                            # 拒绝 zip-slip 路径穿越
                            if raw_member.startswith("/") or ".." in raw_member.split("/"):
                                continue
                            m_name = _safe_rel_name(raw_member)
                            if len(sess["files"]) >= MAX_SESSION_FILES and m_name not in sess["files"]:
                                raise A.AnalyzeError(f"压缩包展开后文件数超过 {MAX_SESSION_FILES} 个上限。")
                            sess["seq"] += 1
                            dst_path = os.path.join(sess["dir"], f"f_{sess['seq']}.dat")
                            m_bytes = 0
                            old_sz = sess["files"][m_name]["size"] if m_name in sess["files"] else 0
                            budget = MAX_SESSION_BYTES - (sess["total_bytes"] - old_sz)
                            try:
                                with zf.open(info, "r") as zin, open(dst_path, "wb") as zout:
                                    while True:
                                        buf = zin.read(STREAM_CHUNK)
                                        if not buf:
                                            break
                                        m_bytes += len(buf)
                                        if m_bytes > budget:
                                            raise A.AnalyzeError(f"压缩包解压内容超过 {MAX_SESSION_BYTES // 1024 // 1024}MB 上限。")
                                        zout.write(buf)
                            except Exception:
                                if os.path.isfile(dst_path):
                                    os.unlink(dst_path)
                                raise
                            if m_bytes == 0:
                                os.unlink(dst_path)
                                continue
                            _session_put_file(sess, m_name, dst_path, m_bytes)
                            added.append({"name": m_name, "size": m_bytes})
            except zipfile.BadZipFile as e:
                raise A.AnalyzeError(f"无法解压 {relname}：{e}")
            finally:
                if os.path.isfile(tmp_path):
                    os.unlink(tmp_path)
        elif relname.lower().endswith(".gz"):
            # 单文件 gzip 流式解压落盘（防 gzip 炸弹，解压后自动去掉 .gz 后缀）
            inner_name = _safe_rel_name(relname[:-3] or "data.txt")
            with sess["lock"]:
                sess["seq"] += 1
                dst_path = os.path.join(sess["dir"], f"f_{sess['seq']}.dat")
                old_sz = sess["files"][inner_name]["size"] if inner_name in sess["files"] else 0
                budget = MAX_SESSION_BYTES - (sess["total_bytes"] - old_sz)
            m_bytes = 0
            try:
                with gzip.open(tmp_path, "rb") as zin, open(dst_path, "wb") as zout:
                    while True:
                        buf = zin.read(STREAM_CHUNK)
                        if not buf:
                            break
                        m_bytes += len(buf)
                        if m_bytes > budget:
                            raise A.AnalyzeError(f"gzip 解压内容超过 {MAX_SESSION_BYTES // 1024 // 1024}MB 上限。")
                        zout.write(buf)
                with sess["lock"]:
                    _session_put_file(sess, inner_name, dst_path, m_bytes)
                    added.append({"name": inner_name, "size": m_bytes})
            except A.AnalyzeError:
                if os.path.isfile(dst_path):
                    os.unlink(dst_path)
                raise
            except Exception as e:
                if os.path.isfile(dst_path):
                    os.unlink(dst_path)
                raise A.AnalyzeError(f"无法解压 {relname}：{e}")
            finally:
                if os.path.isfile(tmp_path):
                    os.unlink(tmp_path)
        else:
            with sess["lock"]:
                _session_put_file(sess, relname, tmp_path, received)
                added.append({"name": relname, "size": received})

        with sess["lock"]:
            flist = _session_file_list(sess)
            tot = sess["total_bytes"]
        return self.send_json({"session": sid, "added": added, "files": flist, "total_bytes": tot})

    # ---------- GET ----------
    def do_GET(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            qget = lambda k, default="": (qs.get(k) or [default])[0]

            if path in ("/", "/upload"):
                return self.send_file(os.path.join(WEB, "index.html"))
            if path in STATIC_ROOT_PAGES:
                return self.send_file(os.path.join(ROOT, STATIC_ROOT_PAGES[path]))
            if path == "/favicon.ico":
                return self.send_file(os.path.join(ROOT, "assets", "logo.svg"))
            if path == "/logo.svg":
                return self.send_file(os.path.join(ROOT, "assets", "logo.svg"))
            if path == "/d3.min.js":
                return self.send_file(os.path.join(ROOT, "vendor", "d3.min.js"))
            if path == "/lp.html":
                return self.send_file(os.path.join(WEB, "lp.html"))
            if path == "/ea.html":
                return self.send_file(os.path.join(WEB, "ea.html"))
            if path == "/api/benchmarks":
                return self.send_json(A.get_benchmark_profiles())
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
                    g = A.build_lp_subgraph_from_index(
                        idx, seed, hops=qget("hops", "2"), max_nodes=qget("max_nodes", "62"),
                        t_min=qget("t_min", "") or None, t_max=qget("t_max", "") or None,
                    )
                else:
                    g = A.build_ea_subgraph_from_index(idx, seed, side=qget("side", "A"), max_side=qget("max_side", "18"))
                return self.send_json({"graph": g})
            if path.startswith("/api/community_subgraph/"):
                rid = path[len("/api/community_subgraph/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index") or entry["index"]["task"] != "lp":
                    return self.send_json({"error": "仅支持链路预测结果的社区下钻"}, 404)
                g = A.build_community_subgraph(entry["index"], qget("comm", "0"), max_nodes=qget("max_nodes", "62"))
                return self.send_json({"graph": g})
            if path.startswith("/api/path/"):
                rid = path[len("/api/path/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index") or entry["index"]["task"] != "lp":
                    return self.send_json({"error": "仅支持链路预测结果的路径查询"}, 404)
                res = A.find_lp_paths(entry["index"], qget("src", ""), qget("dst", ""), max_hops=qget("max_hops", "4"))
                return self.send_json(res)
            if path.startswith("/api/job/"):
                jid = path[len("/api/job/"):]
                job = _get_job(jid)
                if job is None:
                    return self.send_json({"error": "分析任务不存在或已过期"}, 404)
                return self.send_json(job)
            if path.startswith("/api/report/"):
                rid = path[len("/api/report/"):]
                entry = get_entry(rid)
                if entry is None:
                    return self.send_json({"error": "结果已过期或不存在"}, 404)
                fmt = qget("format", "md")
                rep = A.format_dataset_report(entry["payload"], fmt=fmt)
                if qget("download", "") == "1":
                    body = rep["text"].encode("utf-8")
                    ctype = "application/json; charset=utf-8" if fmt == "json" else "text/plain; charset=utf-8"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Disposition", f'attachment; filename="{rep["filename"]}"')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self.send_json(rep)
            if path.startswith("/api/export/"):
                rid = path[len("/api/export/"):]
                entry = get_entry(rid)
                if entry is None:
                    return self.send_json({"error": "结果已过期或不存在"}, 404)
                body, ascii_slug, utf8_name = _build_export_response(entry)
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

            return self.send_json({"error": "not found"}, 404)
        except A.AnalyzeError as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            self.send_json({"error": f"服务器错误：{e}"}, 500)

    # ---------- DELETE ----------
    def do_DELETE(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            if path.startswith("/api/session/"):
                sid = path[len("/api/session/"):]
                name = (qs.get("name") or [""])[0]
                if name:
                    sess = _get_session(sid)
                    if sess is None:
                        return self.send_json({"ok": True, "files": [], "total_bytes": 0})
                    with sess["lock"]:
                        removed = sess["files"].pop(name, None)
                        if removed:
                            sess["total_bytes"] = max(0, sess["total_bytes"] - removed["size"])
                            if os.path.isfile(removed["path"]):
                                try:
                                    os.unlink(removed["path"])
                                except OSError:
                                    pass
                        flist = _session_file_list(sess)
                        tot = sess["total_bytes"]
                    return self.send_json({"session": sid, "files": flist, "total_bytes": tot})
                # 删除整个会话
                old_dir = None
                with LOCK:
                    old_s = SESSIONS.pop(sid, None)
                    if sid in SESSION_ORDER:
                        SESSION_ORDER.remove(sid)
                    if old_s:
                        old_dir = old_s["dir"]
                _cleanup_dir(old_dir)
                return self.send_json({"ok": True})
            return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            self.send_json({"error": f"服务器错误：{e}"}, 500)

    # ---------- POST ----------
    def do_POST(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/api/upload":
                return self.handle_stream_upload(qs)

            if path == "/api/inspect":
                req = self.read_json()
                sid = req.get("session")
                files = _session_disk_specs(sid) if sid else (req.get("files") or [])
                res = A.inspect_files(files)
                return self.send_json(res)

            if path == "/api/analyze":
                req = self.read_json()
                sid = req.get("session")
                files = _session_disk_specs(sid) if sid else (req.get("files") or [])
                if not files:
                    raise A.AnalyzeError("没有收到文件。")
                task = req.get("task")
                name = (req.get("dataset_name") or "").strip() or None
                t0 = time.time()
                with ANALYZE_SEM:
                    payload = A.analyze(files, req.get("mapping") or {}, task, name)
                rid = store_result(payload)
                return self.send_json({"id": rid, "task": payload["task"], "elapsed": round(time.time() - t0, 1)})

            if path == "/api/analyze_async":
                req = self.read_json()
                sid = req.get("session")
                files = _session_disk_specs(sid) if sid else (req.get("files") or [])
                if not files:
                    raise A.AnalyzeError("没有收到文件。")
                task = req.get("task")
                name = (req.get("dataset_name") or "").strip() or None
                job = _create_job()
                threading.Thread(target=_run_async_job, args=(job, files, req.get("mapping") or {}, task, name), daemon=True).start()
                return self.send_json({"job_id": job["id"]})

            if path.startswith("/api/export/"):
                rid = path[len("/api/export/"):]
                entry = get_entry(rid)
                if entry is None:
                    return self.send_json({"error": "结果已过期或不存在"}, 404)
                req = self.read_json()
                body, ascii_slug, utf8_name = _build_export_response(entry, override_graph=req.get("graph"))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Disposition", f'attachment; filename="{ascii_slug}-kg-viz.html"; filename*=UTF-8\'\'{utf8_name}')
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/example":
                req = self.read_json()
                files, mapping, task, name = A.example_payload(req.get("name") or "fb15k237")
                t0 = time.time()
                payload = A.analyze(files, mapping, task, name)
                rid = store_result(payload)
                return self.send_json({"id": rid, "task": payload["task"], "elapsed": round(time.time() - t0, 1)})

            if path.startswith("/api/clean/"):
                rid = path[len("/api/clean/"):]
                entry = get_entry(rid)
                if entry is None or not entry.get("index"):
                    return self.send_json({"error": "结果已过期或无索引"}, 404)
                req = self.read_json()
                ds_name = entry["payload"]["base"]["meta"].get("dataset") or "kg-dataset"
                if req.get("dry_run"):
                    summary = A.clean_lp_dataset(entry["index"], req, dataset_name=ds_name, dry_run=True)
                    return self.send_json(summary)
                _, zip_bytes = A.clean_lp_dataset(entry["index"], req, dataset_name=ds_name, dry_run=False)
                ascii_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", ds_name).strip("-") or "kg-dataset"
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Disposition", f'attachment; filename="{ascii_slug}-cleaned.zip"')
                self.end_headers()
                self.wfile.write(zip_bytes)
                return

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
    _start_ttl_reaper()
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    print(f"上传可视化 demo 已启动： http://{host}:{port}")
    print("按 Ctrl+C 停止；流式上传缓存存于系统临时目录并在退出时自动清理。")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        _cleanup_all_sessions()


if __name__ == "__main__":
    main()
