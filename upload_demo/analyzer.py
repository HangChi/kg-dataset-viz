#!/usr/bin/env python3
"""上传数据集分析：嗅探格式 -> 统一模型 -> 统计 / 社区 / 结构投影 / 双图子图。

供 server.py 调用：
  inspect_files(files)            -> 文件角色猜测 + 预览
  analyze(files, mapping, task)   -> 与现有页面模板兼容的结果 JSON
"""
from array import array
import datetime, gzip, os, re, io, csv, sys, html, json, math, base64, zipfile, random, contextlib, collections, urllib.parse, unicodedata

import numpy as np
import networkx as nx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS_DIR = os.path.join(ROOT, "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from kg_engine import (  # noqa: E402
    build_csr,
    build_csr_with_ts,
    compute_cardinality,
    compute_ccdf,
    compute_comm_supergraph_vec,
    compute_ea_struct_sim_vec,
    compute_lp_diagnostics_vec,
    compute_schema_graph_vec,
    connected_components_sizes,
    count_duplicates,
    dedup_undirected_edges,
    unique_triples,
)


class AnalyzeError(Exception):
    """面向用户的错误（会直接显示在页面上）。"""


# ------------------------------------------------------------------
# 基础工具
# ------------------------------------------------------------------
ROLE_LABELS = {
    "lp_train": "链路预测 · train 三元组",
    "lp_valid": "链路预测 · valid 三元组",
    "lp_test": "链路预测 · test 三元组",
    "lp_triples": "链路预测 · 全部三元组（无划分）",
    "lp_emb": "链路预测 · 自定义实体嵌入（emb.npz / .tsv）",
    "lp_preds": "链路预测 · 模型预测结果（h, r, t, rank[, pred]）",
    "ea_left": "实体对齐 · 左图三元组",
    "ea_right": "实体对齐 · 右图三元组",
    "ea_pairs": "实体对齐 · 对齐对（未划分）",
    "ea_links_train": "实体对齐 · 对齐对 train",
    "ea_links_valid": "实体对齐 · 对齐对 valid",
    "ea_links_test": "实体对齐 · 对齐对 test",
    "ea_ent_left": "实体对齐 · 左图实体名映射",
    "ea_ent_right": "实体对齐 · 右图实体名映射",
    "ea_rel_left": "实体对齐 · 左图关系名映射",
    "ea_rel_right": "实体对齐 · 右图关系名映射",
    "ea_attr_left": "实体对齐 · 左图属性三元组",
    "ea_attr_right": "实体对齐 · 右图属性三元组",
    "ea_trans_left": "实体对齐 · 左图译名（translated_name.json）",
    "names": "实体名称映射（names.json / id→name）",
    "ignore": "忽略此文件",
}

CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
TOKEN_RE = re.compile(r"[a-z0-9]+")

REL_HEAD_WORDS = {"r", "rel", "relation", "predicate", "p", "edge", "label", "verb", "type"}
HEAD_WORDS = {
    "h", "head", "subject", "subj", "source", "src", "s", "entity", "from", "e1", "entity1", "node1", "u",
    "r", "rel", "relation", "predicate", "p", "edge", "label", "verb", "type",
    "t", "tail", "object", "obj", "target", "dst", "o", "to", "e2", "entity2", "node2", "v",
    "left", "right", "id1", "id2", "l", "a", "b", "id", "name",
    "time", "timestamp", "ts", "date", "year", "start", "end",
    "rank", "pred", "pred_t", "prediction", "score",
}


def is_cjk(s):
    return bool(CJK_RE.search(s or ""))


def ellipsis(s, n):
    s = s or ""
    return s if len(s) <= n else s[: n - 1] + "…"


def norm_uri(u):
    """DBpedia 风格 URI -> 可读名：去前缀、URL 解码、下划线变空格。"""
    u = (u or "").strip()
    u = u.strip("<>")
    if "/" in u or "#" in u:
        seg = re.split(r"[/#]", u)[-1]
        return urllib.parse.unquote(seg).replace("_", " ")
    return urllib.parse.unquote(u).replace("_", " ")


def name_tokens(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return set(TOKEN_RE.findall(s))


def jaccard(a, b):
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ------------------------------------------------------------------
# 展开上传内容（支持磁盘流式 path 与传统内存 text / b64 zip）
# ------------------------------------------------------------------
MAX_TEXT_BYTES = 1536 * 1024 * 1024  # 解压 / 文本总量上限（1.5GB，支持百万级数据集）
NT_REL_RE = re.compile(r'^\s*(<[^>]+>|_:\S+)\s+(<[^>]+>)\s+(<[^>]+>|_:\S+)\s*(?:<[^>]+>\s*)?\.\s*$')


def _is_gzip_file(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(2) == b"\x1f\x8b"
    except OSError:
        return False


def _detect_encoding_bytes(sample: bytes) -> str:
    """自动识别 UTF-8 / UTF-8 BOM / GB18030(GBK)，避免中文 GBK 数据静默丢字。"""
    if not sample:
        return "utf-8-sig"
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    for trim in range(4):
        chunk = sample if trim == 0 else sample[:-trim]
        try:
            chunk.decode("utf-8", errors="strict")
            return "utf-8-sig"
        except UnicodeDecodeError:
            continue
    for trim in range(4):
        chunk = sample if trim == 0 else sample[:-trim]
        try:
            chunk.decode("gb18030", errors="strict")
            return "gb18030"
        except UnicodeDecodeError:
            continue
    return "utf-8-sig"


def _detect_encoding_file(path: str, is_gz: bool = False) -> str:
    try:
        opener = gzip.open if is_gz else open
        with opener(path, "rb") as fh:
            sample = fh.read(65536)
        return _detect_encoding_bytes(sample)
    except Exception:
        return "utf-8-sig"


@contextlib.contextmanager
def _open_text_iter(spec):
    """按行流式读取文件（自动兼容磁盘普通文件、.gz 压缩文件、UTF-8/GB18030 编码与内存文本）。"""
    path = spec.get("path")
    if path:
        is_gz = spec.get("is_gz")
        if is_gz is None:
            is_gz = _is_gzip_file(path)
            spec["is_gz"] = is_gz
        enc = spec.get("encoding")
        if not enc:
            enc = _detect_encoding_file(path, is_gz=is_gz)
            spec["encoding"] = enc
        if is_gz:
            with gzip.open(path, "rt", encoding=enc, errors="ignore") as fh:
                yield fh
        else:
            with open(path, "r", encoding=enc, errors="ignore") as fh:
                yield fh
    else:
        yield io.StringIO((spec.get("text") or "").lstrip("\ufeff"))


def _read_all_text(spec, max_bytes=64 * 1024 * 1024):
    """读取小型 JSON / 映射文件全文。"""
    path = spec.get("path")
    if path:
        sz = os.path.getsize(path)
        if sz > max_bytes:
            raise AnalyzeError(f"{spec.get('name', '文件')} 过大（> {max_bytes // 1024 // 1024}MB），无法作为 JSON 一次性解析。")
        with _open_text_iter(spec) as fh:
            return fh.read()
    return (spec.get("text") or "").lstrip("\ufeff")


def _count_lines(f):
    """快速统计行数：磁盘文件按 256KB 二进制块计数（支持 .gz 流式计数）。"""
    path = f.get("path")
    if path:
        sz = os.path.getsize(path)
        if sz == 0:
            return 0
        is_gz = f.get("is_gz")
        if is_gz is None:
            is_gz = _is_gzip_file(path)
            f["is_gz"] = is_gz
        nl = 0
        has_data = False
        opener = gzip.open if is_gz else open
        with opener(path, "rb") as fh:
            while True:
                buf = fh.read(262144)
                if not buf:
                    break
                has_data = True
                nl += buf.count(b"\n")
        return (nl + 1) if has_data else 0
    text = f.get("text") or ""
    return (text.count("\n") + 1) if text else 0


def _sample_head_lines(f_or_text, max_nonempty=120, max_preview=6):
    """仅读取文件头部若干行用于布局嗅探与预览，避免全量加载大文件。"""
    lines = []
    preview = []
    spec = {"text": f_or_text} if isinstance(f_or_text, str) else f_or_text
    scanned = 0
    with _open_text_iter(spec) as fh:
        for raw in fh:
            scanned += 1
            if scanned > 4000 and len(lines) >= 20:
                break
            s = raw.rstrip("\r\n")
            st = s.strip()
            if not st:
                continue
            if len(preview) < max_preview:
                preview.append(ellipsis(s, 160))
            if not st.startswith("#"):
                lines.append(s)
                if len(lines) >= max_nonempty:
                    break
    return lines, preview


def expand_files(files):
    """files: [{name, path? | text? | b64?}] -> [{name, path? | text?, size}]，zip 会被解开。"""
    out = []
    total = 0
    for f in files or []:
        name = (f.get("name") or "unnamed").replace("\\", "/")
        path = f.get("path")
        if path and os.path.isfile(path) and not name.lower().endswith(".zip"):
            sz = os.path.getsize(path)
            total += sz
            if total > MAX_TEXT_BYTES:
                raise AnalyzeError(f"文件内容总量超过 {MAX_TEXT_BYTES // 1024 // 1024}MB，暂不支持。")
            out.append({"name": name, "path": path, "size": sz})
        elif name.lower().endswith(".zip") and (f.get("b64") or (path and os.path.isfile(path))):
            try:
                zf = zipfile.ZipFile(path) if (path and os.path.isfile(path)) else zipfile.ZipFile(io.BytesIO(base64.b64decode(f["b64"])))
            except Exception as e:
                raise AnalyzeError(f"无法解压 {name}：{e}")
            with zf:
                for info in zf.infolist():
                    if info.is_dir() or info.file_size == 0:
                        continue
                    if info.filename.startswith("__MACOSX") or "/._" in info.filename or info.filename.endswith(".DS_Store"):
                        continue
                    if info.file_size > MAX_TEXT_BYTES - total:
                        raise AnalyzeError(f"压缩包里内容过大：{info.filename}（> {MAX_TEXT_BYTES // 1024 // 1024}MB）")
                    data = zf.read(info)
                    total += len(data)
                    if total > MAX_TEXT_BYTES:
                        raise AnalyzeError(f"压缩包里内容总量超过 {MAX_TEXT_BYTES // 1024 // 1024}MB，暂不支持。")
                    enc = _detect_encoding_bytes(data[:65536])
                    out.append({"name": info.filename, "text": data.decode(enc, "ignore").lstrip("\ufeff"), "size": len(data)})
        else:
            text = f.get("text")
            if text is None:
                continue
            text = text.lstrip("\ufeff")
            sz = len(text.encode("utf-8", "ignore"))
            total += sz
            if total > MAX_TEXT_BYTES:
                raise AnalyzeError(f"文件内容总量超过 {MAX_TEXT_BYTES // 1024 // 1024}MB，暂不支持。")
            out.append({"name": name, "text": text, "size": sz})
    return out


# ------------------------------------------------------------------
# 布局嗅探
# ------------------------------------------------------------------
def split_fields(line, sep):
    if sep == "ws":
        return line.split()
    if sep in (",", ";") and '"' in line:
        try:
            return [p.strip() for p in next(csv.reader([line], delimiter=sep))]
        except Exception:
            pass
    return [p.strip() for p in line.split(sep)]


TS_DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?(?:[T\s].*)?$")
TS_INT_RE = re.compile(r"^-?\d{1,13}$")


def _parse_ts_value(raw):
    """解析单个时间戳，返回 (int64_val, kind:'date'|'int') 或 (None, None)。"""
    s = (raw or "").strip().strip('"').strip("'")
    if not s:
        return None, None
    m = TS_DATE_RE.match(s)
    if m:
        try:
            y = int(m.group(1))
            mo = max(1, min(12, int(m.group(2))))
            d = max(1, min(28 if mo == 2 else (30 if mo in (4, 6, 9, 11) else 31), int(m.group(3) or 1)))
            return datetime.date(y, mo, d).toordinal(), "date"
        except Exception:
            return None, None
    if TS_INT_RE.match(s):
        return int(s), "int"
    return None, None


def _fmt_ts_value(val, kind):
    if kind == "date":
        try:
            return datetime.date.fromordinal(int(val)).isoformat()
        except Exception:
            return str(val)
    return str(int(val))


def detect_layout(f_or_text, _preloaded_lines=None):
    """返回 {sep, sep_name, header, order, cols, n_lines, temporal}"""
    if _preloaded_lines is not None:
        lines = _preloaded_lines
    else:
        lines, _ = _sample_head_lines(f_or_text, max_nonempty=120, max_preview=0)
    if not lines:
        return {"sep": "\t", "sep_name": "tab", "header": False, "order": None, "cols": 0, "n_lines": 0}

    # 优先检测标准 RDF N-Triples / N-Quads（<subj> <pred> <obj> .）
    nt_rel_hits = sum(1 for l in lines if NT_REL_RE.match(l))
    nt_all_hits = sum(1 for l in lines if ATTR_NT_RE.match(l))
    if nt_all_hits / len(lines) >= 0.6:
        if nt_rel_hits / len(lines) >= 0.45:
            return {"sep": "nt", "sep_name": "N-Triples", "header": False, "order": None, "cols": 3, "n_lines": len(lines)}
        return {"sep": "nt_attr", "sep_name": "N-Triples(属性)", "header": False, "order": None, "cols": 3, "n_lines": len(lines)}

    best = None
    for sep, label in [("\t", "tab"), (",", "逗号"), (";", "分号"), ("|", "竖线"), ("ws", "空白")]:
        counts = []
        for l in lines:
            parts = split_fields(l, sep)
            counts.append(len(parts))
        mode, freq = collections.Counter(counts).most_common(1)[0]
        if mode < 2 or freq / len(counts) < 0.8:
            continue
        score = (freq / len(counts), mode in (2, 3, 4), sep == "\t", sep == ",")
        if best is None or score > best[0]:
            best = (score, sep, label, mode, freq)

    if best is None:
        sep, label = "ws", "空白"
        counts = [len(split_fields(l, "ws")) for l in lines]
        mode, freq = collections.Counter(counts).most_common(1)[0]
    else:
        _, sep, label, mode, freq = best

    # 表头识别（防无表头数据首行出现单字母实体 A / B 误判为表头）
    first = [p.strip().lower() for p in split_fields(lines[0], sep)]
    header = False
    order = None
    if len(first) == mode and mode >= 2:
        hits = sum(1 for p in first if p in HEAD_WORDS)
        numeric = sum(1 for p in first if re.fullmatch(r"-?\d+(\.\d+)?", p))
        has_rel_kw = any(p in REL_HEAD_WORDS for p in first)
        # 抽检后续数据行：若首行字段值在后续行中反复出现，说明它是数据而非列名
        tail_vals = [set() for _ in range(mode)]
        for l_next in lines[1:60]:
            ps_next = split_fields(l_next, sep)
            if len(ps_next) == mode:
                for ci in range(mode):
                    tail_vals[ci].add(ps_next[ci].strip().lower())
        reappears = sum(1 for ci in range(mode) if first[ci] in tail_vals[ci])
        if numeric == 0 and reappears == 0 and (
            (mode == 2 and hits == 2)
            or (mode == 3 and ((hits >= 2 and has_rel_kw) or hits == 3))
            or (mode >= 4 and hits >= 3)
        ):
            header = True
            if mode == 3:
                ih = next((i for i, p in enumerate(first) if p in {"h", "head", "subject", "subj", "source", "src", "s", "entity", "from", "e1", "entity1", "u"}), None)
                ir = next((i for i, p in enumerate(first) if p in {"r", "rel", "relation", "predicate", "p", "edge", "label", "verb", "type"}), None)
                it = next((i for i, p in enumerate(first) if p in {"t", "tail", "object", "obj", "target", "dst", "o", "to", "e2", "entity2", "v"}), None)
                if ih is not None and ir is not None and it is not None and len({ih, ir, it}) == 3:
                    order = [ih, ir, it]
            elif mode == 4:
                ih = next((i for i, p in enumerate(first) if p in {"h", "head", "subject", "subj", "source", "src", "s", "entity", "from", "e1", "entity1", "u"}), None)
                ir = next((i for i, p in enumerate(first) if p in {"r", "rel", "relation", "predicate", "p", "edge", "label", "verb", "type"}), None)
                it = next((i for i, p in enumerate(first) if p in {"t", "tail", "object", "obj", "target", "dst", "o", "to", "e2", "entity2", "v"}), None)
                its = next((i for i, p in enumerate(first) if p in {"time", "timestamp", "ts", "date", "year", "start"}), None)
                if ih is not None and ir is not None and it is not None and its is not None and len({ih, ir, it, its}) == 4:
                    order = [ih, ir, it, its]
            elif mode == 2:
                # 若列名是「target, source」这种反向的，交换
                if first[0] in {"target", "right", "dst", "tgt", "id2", "e2", "b"} and first[1] in {"source", "left", "src", "id1", "e1", "a"}:
                    order = [1, 0]
    temporal = False
    if mode == 4:
        sample_rows = lines[1:] if header else lines
        ts_col = order[3] if (order and len(order) == 4) else 3
        ts_ok, ts_tot = 0, 0
        for l_s in sample_rows[:60]:
            ps_s = split_fields(l_s, sep)
            if len(ps_s) == 4:
                ts_tot += 1
                v, _ = _parse_ts_value(ps_s[ts_col])
                if v is not None:
                    ts_ok += 1
        if ts_tot > 0 and ts_ok / ts_tot >= 0.75:
            temporal = True
    return {"sep": sep, "sep_name": label, "header": header, "order": order, "cols": mode, "n_lines": len(lines), "temporal": temporal}


# ------------------------------------------------------------------
# inspect：文件识别
# ------------------------------------------------------------------
def _stem(name):
    base = os.path.basename(name).lower()
    if base.endswith(".gz"):
        base = base[:-3]
    return base.rsplit(".", 1)[0]


def _hint_split(stem):
    if re.search(r"(^|[_\-.])valid|(^|[_\-.])dev\b", stem):
        return "valid"
    if "test" in stem:
        return "test"
    if "train" in stem:
        return "train"
    return None


def _kind(stem, cols, full, has_rank_hdr=False):
    if full.endswith(".npz"):
        return "emb"
    if has_rank_hdr or (re.search(r"pred|rank|error|eval", stem) and cols in (4, 5)):
        return "preds"
    if re.search(r"emb|embed|vec", stem) and cols >= 5:
        return "emb"
    if re.search(r"(^|[_\-.])att(_|$)|att_triples|attr", stem):
        return "attr"
    if "ent_ids" in stem or "entity_ids" in stem or "ent2id" in stem:
        return "ent_ids"
    if "rel_ids" in stem or "relation_ids" in stem or "rel2id" in stem:
        return "rel_ids"
    if "translated" in stem:
        return "trans"
    if full.endswith(".json"):
        return "json"
    if "link" in stem or "pair" in stem or "align" in stem:
        return "pairs"
    if "name" in stem and cols == 2:
        return "names"
    if cols == 3:
        return "triple"
    if cols == 2:
        return "pairs"
    return "unknown"


def _side_of(stem):
    if re.search(r"(^|[_\-.])1($|[_\-.])|triples_1|triples1|kg1|graph1|left|src|source|_a\b", stem):
        return 1
    if re.search(r"(^|[_\-.])2($|[_\-.])|triples_2|triples2|kg2|graph2|right|tgt|target|_b\b", stem):
        return 2
    return None


_SPLIT_ROLE = {"train": "ea_links_train", "valid": "ea_links_valid", "test": "ea_links_test"}


def _guess_roles(meta_list, task):
    """meta_list: [{name, kind, split, side, cols}] -> [role]"""
    roles = []
    if task == "lp":
        triple_metas = [m for m in meta_list if m["kind"] == "triple" and m["split"]]
        has_splits = bool(triple_metas)
        for m in meta_list:
            k, s = m["kind"], m["split"]
            if k == "triple":
                if s in ("train", "valid", "test"):
                    roles.append("lp_" + s)
                elif not has_splits:
                    roles.append("lp_triples")
                else:
                    roles.append("ignore")
            elif k == "names":
                roles.append("names")
            elif k == "emb":
                roles.append("lp_emb")
            elif k == "preds":
                roles.append("lp_preds")
            elif k == "json" and "name" in _stem(m["name"]):
                roles.append("names")
            else:
                roles.append("ignore")
        return roles

    # EA
    # 两个无侧向提示的 triple：按文件名顺序第一个当左图
    unlabeled = [m["name"] for m in meta_list if m["kind"] == "triple" and m["side"] is None]
    lefts = [m["name"] for m in meta_list if m["kind"] == "triple" and m["side"] == 1]
    rights = [m["name"] for m in meta_list if m["kind"] == "triple" and m["side"] == 2]
    if len(unlabeled) >= 2 and not lefts and not rights:
        unlabeled.sort()
        lefts, rights = [unlabeled[0]], [unlabeled[1]]
    for m in meta_list:
        name, k, s, stem = m["name"], m["kind"], m["split"], _stem(m["name"])
        if k == "triple":
            if name in lefts:
                roles.append("ea_left")
            elif name in rights:
                roles.append("ea_right")
            else:
                roles.append("ignore")
        elif k == "pairs":
            if s in _SPLIT_ROLE and ("link" in stem or "pair" in stem or "align" in stem):
                roles.append(_SPLIT_ROLE[s])
            else:
                roles.append("ea_pairs")
        elif k == "ent_ids":
            roles.append("ea_ent_right" if m["side"] == 2 else "ea_ent_left")
        elif k == "rel_ids":
            roles.append("ea_rel_right" if m["side"] == 2 else "ea_rel_left")
        elif k == "attr":
            roles.append("ea_attr_right" if m["side"] == 2 else "ea_attr_left")
        elif k == "trans":
            roles.append("ea_trans_left")
        elif k == "names":
            roles.append("names")
        elif k == "json" and "name" in stem:
            roles.append("names")
        else:
            roles.append("ignore")
    return roles


def _inspect_expanded(expanded):
    """对已展开的文件列表做嗅探，返回 (inspect 结果, {name: layout})，避免重复解压和重复嗅探。"""
    metas, previews, problems = [], [], []
    layouts = {}
    for f in expanded:
        stem, full = _stem(f["name"]), f["name"].lower()
        if full.endswith(".npz"):
            layout = {"sep": "npz", "sep_name": "NumPy NPZ", "header": False, "order": None, "cols": 0, "n_lines": 0, "temporal": False}
            layouts[f["name"]] = layout
            metas.append({"name": f["name"], "kind": "emb", "split": None, "side": None, "cols": 0, "layout": layout})
            previews.append({
                "name": f["name"], "size": f.get("size", 0), "lines": 0,
                "sep": "NumPy NPZ", "cols": 0, "header": False,
                "preview": ["[二进制 NumPy NPZ 实体嵌入矩阵，需包含 E 与 ents 字段]"],
            })
            continue
        head_lines, preview_lines = _sample_head_lines(f, max_nonempty=120, max_preview=6)
        layout = detect_layout(f, _preloaded_lines=head_lines)
        layouts[f["name"]] = layout
        has_rank_hdr = bool(layout["header"] and head_lines and "rank" in head_lines[0].lower())
        kind = "attr" if layout["sep"] == "nt_attr" else (
            "preds" if (has_rank_hdr or (not layout.get("temporal") and re.search(r"pred|rank|error", stem) and layout["cols"] in (4, 5)))
            else ("triple" if layout.get("temporal") else _kind(stem, layout["cols"], full, has_rank_hdr=has_rank_hdr))
        )
        split = _hint_split(stem)
        side = 2 if "ent_ids_2" in stem or "triples_2" in stem or re.search(r"(?:^|[_\-.])2(?:$|[_\-.])", stem) else (
            1 if "ent_ids_1" in stem or "triples_1" in stem or re.search(r"(?:^|[_\-.])1(?:$|[_\-.])", stem) else None)
        if re.search(r"left|src|source", stem):
            side = 1
        if re.search(r"right|tgt|target", stem):
            side = 2
        metas.append({"name": f["name"], "kind": kind, "split": split, "side": side, "cols": layout["cols"],
                      "layout": layout})
        previews.append({
            "name": f["name"],
            "size": f.get("size", 0),
            "lines": _count_lines(f),
            "sep": layout["sep_name"], "cols": layout["cols"], "header": layout["header"],
            "preview": preview_lines,
        })
        if layout["cols"] == 0:
            problems.append(f"{f['name']} 是空文件，已忽略。")

    kinds = [m["kind"] for m in metas]
    stems = [_stem(m["name"]) for m in metas]
    has_e = any(re.search(r"link|pair|align|ent_ids|rel_ids", s) for s in stems) or any(
        re.search(r"translated", s) for s in stems)
    lr_hint = any(m["side"] == 1 for m in metas if m["kind"] == "triple") and any(
        m["side"] == 2 for m in metas if m["kind"] == "triple")
    n_triple = sum(1 for k in kinds if k == "triple")
    n_pairs = sum(1 for k in kinds if k == "pairs")

    if has_e or lr_hint or (n_pairs >= 1 and n_triple >= 2):
        task = "ea"
    elif n_triple >= 1:
        task = "lp"
    else:
        task = None

    roles = _guess_roles(metas, task) if task else ["ignore"] * len(metas)
    roles_lp = _guess_roles(metas, "lp")
    roles_ea = _guess_roles(metas, "ea")
    for p, r, rl, re_ in zip(previews, roles, roles_lp, roles_ea):
        p["role"] = r
        p["role_label"] = ROLE_LABELS.get(r, r)
        p["role_lp"] = rl
        p["role_ea"] = re_

    notes = []
    if task == "ea":
        notes.append("检测到两张图谱（或对齐对 / ent_ids / links 文件）→ 判定为实体对齐。")
    elif task == "lp":
        notes.append("检测到三元组文件，且没有第二张图或对齐对 → 判定为链路预测。")
    else:
        notes.append("没有读到可用的三元组文件：请提供每行 `h  r  t` 的 txt / tsv / csv。")
    triple_roles = [p["role"] for p in previews]
    if task == "lp" and not any(r in ("lp_train", "lp_valid", "lp_test", "lp_triples") for r in triple_roles):
        problems.append("未识别到三元组文件角色，请检查下方「角色」下拉。")
    if task == "ea":
        if "ea_left" not in triple_roles or "ea_right" not in triple_roles:
            problems.append("实体对齐需要左图、右图各一个三元组文件，请检查「角色」下拉。")
        if not any(r.startswith("ea_links") or r == "ea_pairs" for r in triple_roles):
            problems.append("还没有对齐对文件（train_links / pairs.txt 等），分析时无法画双图对齐。")

    return {"task": task, "files": previews, "notes": notes, "problems": problems}, layouts


def inspect_files(files):
    """files: [{name, text? | b64?}] -> 每个文件的分隔符 / 表头 / 角色猜测 / 预览"""
    expanded = expand_files(files)
    res, _ = _inspect_expanded(expanded)
    return res


# ------------------------------------------------------------------
# 解析：把 (files + mapping) 变成 specs（带 role / sep / header / order）
# ------------------------------------------------------------------
def _build_specs(expanded, ins, layouts, mapping):
    by_name = {p["name"]: p for p in ins["files"]}
    specs = []
    for f in expanded:
        info = by_name.get(f["name"])
        if not info:
            continue
        lay = layouts[f["name"]]
        role = (mapping or {}).get(f["name"], info["role"])
        sp = {"name": f["name"], "role": role,
              "sep": lay["sep"], "header": lay["header"], "order": lay["order"],
              "temporal": bool(lay.get("temporal"))}
        if f.get("encoding"):
            sp["encoding"] = f["encoding"]
        if f.get("is_gz") is not None:
            sp["is_gz"] = f["is_gz"]
        if f.get("path"):
            sp["path"] = f["path"]
        else:
            sp["text"] = f.get("text", "")
        specs.append(sp)
    return specs


def _specs_from_request(files, mapping):
    expanded = expand_files(files)
    ins, layouts = _inspect_expanded(expanded)
    return _build_specs(expanded, ins, layouts, mapping)


def _sep_from_name(label):
    return {"tab": "\t", "逗号": ",", "分号": ";", "竖线": "|", "空白": "ws"}.get(label, "ws")


def _iter_rows(spec, ncol):
    rows, bad = [], 0
    order = spec.get("order")
    sep = spec["sep"]
    skip_header = bool(spec.get("header"))
    with _open_text_iter(spec) as fh:
        for raw in fh:
            l = raw.rstrip("\r\n")
            st = l.strip()
            if not st or st[0] == "#":
                continue
            if skip_header:
                skip_header = False
                continue
            parts = split_fields(l, sep)
            if len(parts) != ncol:
                bad += 1
                continue
            if order and ncol == len(order):
                try:
                    parts = [parts[i] for i in order]
                except IndexError:
                    bad += 1
                    continue
            rows.append(tuple(parts))
    return rows, bad


# ==================================================================
# 链路预测
# ==================================================================
def _ccdf(deg, ents, max_points=400):
    if not ents:
        return []
    arr = np.fromiter((deg.get(e, 0) for e in ents), dtype=np.int32, count=len(ents))
    return compute_ccdf(arr, max_points=max_points)


def _short_rel(r, maxlen=28):
    seg = re.split(r"[/#:]", r)[-1] or r
    seg = seg.strip("_")
    if len(seg) > maxlen:
        seg = seg[: maxlen - 1] + "…"
    return seg


def _stream_lp_triples(spec, e2i, i2e, r2i, i2r, hs, rs, ts, tss=None):
    """流式解析单个三元组/时序四元组文件，直接编码为 int32(+int64 时间戳)数组。"""
    bad = 0
    sep = spec["sep"]
    order = spec.get("order")
    is_temp = bool(spec.get("temporal"))
    ts_kind_seen = None
    skip_header = bool(spec.get("header"))
    e_get = e2i.get
    r_get = r2i.get
    with _open_text_iter(spec) as fh:
        if sep == "nt":
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                m = NT_REL_RE.match(l)
                if not m:
                    if not ATTR_NT_RE.match(l):
                        bad += 1
                    continue
                h = m.group(1).strip("<>")
                r = m.group(2).strip("<>")
                t = m.group(3).strip("<>")
                hi = e_get(h)
                if hi is None:
                    hi = len(i2e); e2i[h] = hi; i2e.append(h)
                ri = r_get(r)
                if ri is None:
                    ri = len(i2r); r2i[r] = ri; i2r.append(r)
                ti = e_get(t)
                if ti is None:
                    ti = len(i2e); e2i[t] = ti; i2e.append(t)
                hs.append(hi); rs.append(ri); ts.append(ti)
                if tss is not None:
                    tss.append(0)
        elif sep == "\t" and not order and not is_temp:
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                if skip_header:
                    skip_header = False
                    continue
                parts = l.split("\t")
                if len(parts) != 3:
                    bad += 1
                    continue
                h, r, t = parts[0].strip(), parts[1].strip(), parts[2].strip()
                if not (h and r and t):
                    continue
                hi = e_get(h)
                if hi is None:
                    hi = len(i2e)
                    e2i[h] = hi
                    i2e.append(h)
                ri = r_get(r)
                if ri is None:
                    ri = len(i2r)
                    r2i[r] = ri
                    i2r.append(r)
                ti = e_get(t)
                if ti is None:
                    ti = len(i2e)
                    e2i[t] = ti
                    i2e.append(t)
                hs.append(hi)
                rs.append(ri)
                ts.append(ti)
                if tss is not None:
                    tss.append(0)
        else:
            expect_cols = 4 if is_temp else 3
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                if skip_header:
                    skip_header = False
                    continue
                parts = split_fields(l, sep)
                if len(parts) != expect_cols:
                    bad += 1
                    continue
                if order and len(order) == expect_cols:
                    try:
                        vals = [parts[i] for i in order]
                    except IndexError:
                        bad += 1
                        continue
                else:
                    vals = parts
                h, r, t = vals[0], vals[1], vals[2]
                if not (h and r and t):
                    continue
                ts_val = 0
                if is_temp:
                    tv, tk = _parse_ts_value(vals[3])
                    if tv is None:
                        bad += 1
                        continue
                    ts_val = tv
                    if ts_kind_seen is None:
                        ts_kind_seen = tk
                hi = e_get(h)
                if hi is None:
                    hi = len(i2e)
                    e2i[h] = hi
                    i2e.append(h)
                ri = r_get(r)
                if ri is None:
                    ri = len(i2r)
                    r2i[r] = ri
                    i2r.append(r)
                ti = e_get(t)
                if ti is None:
                    ti = len(i2e)
                    e2i[t] = ti
                    i2e.append(t)
                hs.append(hi)
                rs.append(ri)
                ts.append(ti)
                if tss is not None:
                    tss.append(ts_val)
    return bad, ts_kind_seen


def _arrays_to_hrt(hs, rs, ts):
    n = len(hs)
    if n == 0:
        return np.empty((0, 3), dtype=np.int32)
    arr = np.empty((n, 3), dtype=np.int32)
    arr[:, 0] = np.frombuffer(hs, dtype=np.int32)
    arr[:, 1] = np.frombuffer(rs, dtype=np.int32)
    arr[:, 2] = np.frombuffer(ts, dtype=np.int32)
    return arr


def _build_eval_csr(va_hrt, te_hrt, ne):
    """构建紧凑 Valid/Test 出边 CSR（test=0, valid=1），供子图叠加 O(|S|·deg) 查询。"""
    chunks = []
    sp_chunks = []
    for sp_code, arr in ((0, te_hrt), (1, va_hrt)):
        if len(arr):
            m = arr[:, 0] != arr[:, 2]
            if m.any():
                sub = arr[m]
                chunks.append(sub)
                sp_chunks.append(np.full(len(sub), sp_code, dtype=np.int8))
    if not chunks:
        return (
            np.zeros(ne + 1, dtype=np.int64),
            np.empty(0, dtype=np.int32),
            np.empty(0, dtype=np.int32),
            np.empty(0, dtype=np.int8),
        )
    ev = np.vstack(chunks)
    sp = np.concatenate(sp_chunks)
    h = ev[:, 0]
    cnt = np.bincount(h, minlength=ne)
    ptr = np.empty(ne + 1, dtype=np.int64)
    ptr[0] = 0
    np.cumsum(cnt, out=ptr[1:])
    # 稳定排序保持 test(0) 排在 valid(1) 之前
    ord_h = np.argsort(h, kind="stable")
    return (
        ptr,
        np.ascontiguousarray(ev[ord_h, 2], dtype=np.int32),
        np.ascontiguousarray(ev[ord_h, 1], dtype=np.int32),
        np.ascontiguousarray(sp[ord_h], dtype=np.int8),
    )


def analyze_lp(specs, dataset_name="上传的数据集", progress_cb=None):
    def _prog(pct, stage):
        if progress_cb:
            progress_cb(pct, stage)
    _prog(12, "流式读取并编码三元组")
    is_temporal = any(s.get("temporal") and s["role"] in ("lp_train", "lp_valid", "lp_test", "lp_triples") for s in specs)
    e2i, i2e = {}, []
    r2i, i2r = {}, []
    bufs = {
        "train": (array("i"), array("i"), array("i"), array("q") if is_temporal else None),
        "valid": (array("i"), array("i"), array("i"), array("q") if is_temporal else None),
        "test": (array("i"), array("i"), array("i"), array("q") if is_temporal else None),
        "unlabeled": (array("i"), array("i"), array("i"), array("q") if is_temporal else None),
    }
    names = {}
    emb_specs = []
    pred_specs = []
    bad_rows = 0
    ts_kind = None
    for s in specs:
        role = s["role"]
        if role == "names":
            names.update(_load_names(s))
        elif role == "lp_emb":
            emb_specs.append(s)
        elif role == "lp_preds":
            pred_specs.append(s)
        elif role in ("lp_train", "lp_valid", "lp_test", "lp_triples"):
            key = "unlabeled" if role == "lp_triples" else role.split("_")[1]
            hs, rs, ts, tss = bufs[key]
            nb, tk = _stream_lp_triples(s, e2i, i2e, r2i, i2r, hs, rs, ts, tss=tss)
            bad_rows += nb
            if tk and ts_kind is None:
                ts_kind = tk

    has_labeled = any(len(bufs[k][0]) > 0 for k in ("train", "valid", "test"))
    has_unlabeled = len(bufs["unlabeled"][0]) > 0
    if not (has_labeled or has_unlabeled):
        raise AnalyzeError("没有解析到三元组：请确认文件是每行 h、r、t（或时序 h、r、t、ts）格式。")

    only_unlabeled = False
    if not has_labeled:
        bufs["train"] = bufs["unlabeled"]
        bufs["unlabeled"] = (array("i"), array("i"), array("i"), array("q") if is_temporal else None)
        only_unlabeled = True
    elif has_unlabeled and len(bufs["train"][0]) == 0:
        bufs["train"] = bufs["unlabeled"]
        bufs["unlabeled"] = (array("i"), array("i"), array("i"), array("q") if is_temporal else None)

    TR = _arrays_to_hrt(*bufs["train"][:3])
    VA = _arrays_to_hrt(*bufs["valid"][:3])
    TE = _arrays_to_hrt(*bufs["test"][:3])
    TR_TS = np.frombuffer(bufs["train"][3], dtype=np.int64).copy() if (is_temporal and bufs["train"][3] is not None) else None
    VA_TS = np.frombuffer(bufs["valid"][3], dtype=np.int64).copy() if (is_temporal and bufs["valid"][3] is not None) else None
    TE_TS = np.frombuffer(bufs["test"][3], dtype=np.int64).copy() if (is_temporal and bufs["test"][3] is not None) else None
    bufs.clear()

    non_empty = [a for a in (TR, VA, TE) if len(a)]
    if not non_empty:
        raise AnalyzeError("三元组为空，无法分析。")
    ALL = np.vstack(non_empty)

    has_nt_lp = any(s.get("sep") == "nt" and s["role"] in ("lp_train", "lp_valid", "lp_test", "lp_triples") for s in specs)
    NE, NR = len(i2e), len(i2r)
    n_tr, n_va, n_te = len(TR), len(VA), len(TE)
    tri_total = len(ALL)
    if has_nt_lp and not names:
        names_list = [norm_uri(e) or e for e in i2e]
        has_auto_names = True
    else:
        names_list = [names.get(e, e) for e in i2e] if names else i2e
        has_auto_names = bool(names)

    def ename(e):
        if names:
            return names.get(e, e)
        return (norm_uri(e) or e) if has_nt_lp else e

    # 度数 / 连通分量 / CCDF（全向量化）
    _prog(38, f"向量化统计与诊断（{tri_total:,} 条三元组）")
    deg_arr = (np.bincount(ALL[:, 0], minlength=NE) + np.bincount(ALL[:, 2], minlength=NE)).astype(np.int32)
    comp_sizes = connected_components_sizes(ALL, NE)
    arr = compute_ccdf(deg_arr, max_points=400)
    maxd = int(deg_arr.max()) if NE else 0
    max_ent_i = int(np.argmax(deg_arr)) if NE else 0
    median_deg = int(np.sort(deg_arr)[NE // 2]) if NE else 0

    # 关系频次 & 基数
    rel_freq = np.bincount(TR[:, 1], minlength=NR) if len(TR) else np.zeros(NR, dtype=np.int64)
    rel_freq_all = np.bincount(ALL[:, 1], minlength=NR)
    top_r_idx = np.argsort(-rel_freq_all, kind="stable")[:16]
    top_rels_data = [
        {"rel": i2r[ri], "short": _short_rel(i2r[ri]), "gloss": _short_rel(i2r[ri]),
         "train": int(rel_freq[ri]), "all": int(rel_freq_all[ri])}
        for ri in top_r_idx.tolist()
    ]
    card_stats = compute_cardinality(TR, NE, NR)

    # 质量检查（向量化）
    dup_cross = count_duplicates(ALL)
    self_loops = int((ALL[:, 0] == ALL[:, 2]).sum())
    deg1 = int((deg_arr == 1).sum())
    if len(TE) > 0:
        tr_seen_e = np.zeros(NE, dtype=bool)
        if len(TR):
            tr_seen_e[TR[:, 0]] = True
            tr_seen_e[TR[:, 2]] = True
        te_seen_e = np.zeros(NE, dtype=bool)
        te_seen_e[TE[:, 0]] = True
        te_seen_e[TE[:, 2]] = True
        test_unseen_e = int((te_seen_e & (~tr_seen_e)).sum())
        test_unseen_triples = int(((~tr_seen_e[TE[:, 0]]) | (~tr_seen_e[TE[:, 2]])).sum())
        tr_seen_r = np.zeros(NR, dtype=bool)
        if len(TR):
            tr_seen_r[TR[:, 1]] = True
        te_seen_r = np.zeros(NR, dtype=bool)
        te_seen_r[TE[:, 1]] = True
        rel_unseen = int((te_seen_r & (~tr_seen_r)).sum())
    else:
        test_unseen_e = test_unseen_triples = rel_unseen = 0

    diagnostics = compute_lp_diagnostics_vec(TR, TE, ALL, NE, NR, i2e, i2r, _short_rel, ename)

    # ---------- 时序知识图谱统计（4 列 h, r, t, timestamp） ----------
    temporal_info = {"available": False}
    if is_temporal and TR_TS is not None:
        all_ts_chunks = [a for a in (TR_TS, VA_TS, TE_TS) if a is not None and len(a)]
        if all_ts_chunks:
            ALL_TS = np.concatenate(all_ts_chunks)
            tmin, tmax = int(ALL_TS.min()), int(ALL_TS.max())
            tk = ts_kind or "int"
            n_uniq_ts = int(len(np.unique(ALL_TS)))
            n_bins = min(24, max(1, n_uniq_ts))
            if tmax > tmin and n_bins > 1:
                edges = np.linspace(tmin, tmax + 1, n_bins + 1)
                def _bin_cnt(arr):
                    if arr is None or len(arr) == 0:
                        return [0] * n_bins
                    idx_b = np.clip(np.searchsorted(edges, arr, side="right") - 1, 0, n_bins - 1)
                    return np.bincount(idx_b, minlength=n_bins).tolist()
                b_tr, b_va, b_te = _bin_cnt(TR_TS), _bin_cnt(VA_TS), _bin_cnt(TE_TS)
                timeline = [
                    {"lo": int(edges[i]), "hi": int(edges[i + 1] - 1),
                     "label": _fmt_ts_value(int(edges[i]), tk),
                     "train": b_tr[i], "valid": b_va[i], "test": b_te[i],
                     "total": b_tr[i] + b_va[i] + b_te[i]}
                    for i in range(n_bins)
                ]
            else:
                timeline = [{"lo": tmin, "hi": tmax, "label": _fmt_ts_value(tmin, tk),
                             "train": len(TR_TS), "valid": len(VA_TS) if VA_TS is not None else 0,
                             "test": len(TE_TS) if TE_TS is not None else 0, "total": len(ALL_TS)}]
            tr_max = int(TR_TS.max()) if len(TR_TS) else tmin
            te_overlap_pct = 0.0
            split_mode = "单划分"
            if TE_TS is not None and len(TE_TS) and len(TR_TS):
                te_overlap_pct = round(100.0 * float((TE_TS <= tr_max).sum()) / len(TE_TS), 1)
                split_mode = "时间外推（Extrapolation）" if te_overlap_pct <= 1.0 else ("时间插值（Interpolation）" if te_overlap_pct >= 90.0 else "混合时间划分")
            temporal_info = {
                "available": True, "kind": tk,
                "min_ts": tmin, "max_ts": tmax,
                "min_label": _fmt_ts_value(tmin, tk), "max_label": _fmt_ts_value(tmax, tk),
                "unique_ts": n_uniq_ts, "timeline": timeline,
                "train_max_label": _fmt_ts_value(tr_max, tk),
                "test_overlap_pct": te_overlap_pct, "split_mode": split_mode,
            }
            del ALL_TS

    def check_items():
        items = [
            {"cls": "", "html": f"<b>{NE:,}</b> 个实体、<b>{NR:,}</b> 个关系、<b>{tri_total:,}</b> 条三元组"
                                + ("；三个划分内与划分间均无重复三元组" if dup_cross == 0 and not only_unlabeled else "")},
            {"cls": "", "html": f"连通分量 <b>{len(comp_sizes)}</b> 个，最大分量 <b>{comp_sizes[0]:,}</b> 个实体（占 <b>{round(100 * comp_sizes[0] / NE, 1)}%</b>）"
                                + (f"<small>其余分量合计 {NE - comp_sizes[0]:,} 个节点</small>" if comp_sizes[0] < NE else "")},
        ]
        if dup_cross:
            items.append({"cls": "warn", "html": f"重复三元组 <b>{dup_cross:,}</b> 条<small>同一三元组出现在多个划分或同一划分内多次</small>"})
        if self_loops:
            items.append({"cls": "warn", "html": f"自环三元组 <b>{self_loops:,}</b> 条<small>头尾为同一实体（h = t）</small>"})
        else:
            items.append({"cls": "", "html": "没有自环三元组（h = t）"})
        items.append({"cls": "warn" if deg1 else "", "html": f"度数为 1 的悬挂实体 <b>{deg1:,}</b> 个<small>训练信号极少，链路预测时往往是难点</small>"})
        if only_unlabeled:
            items.append({"cls": "warn", "html": "没有提供 valid / test 文件<small>全部三元组按训练集统计；页面里的划分条只显示 Train</small>"})
        elif n_te > 0:
            if test_unseen_e:
                items.append({"cls": "warn", "html": f"test 中出现但 train 未见过的实体 <b>{test_unseen_e:,}</b> 个，涉及 <b>{test_unseen_triples:,}</b> 条三元组<small>直推式模型只能靠邻居猜</small>"})
            else:
                items.append({"cls": "", "html": "test 中所有实体都在 train 中出现过（无实体冷启动）"})
            if rel_unseen:
                items.append({"cls": "warn", "html": f"test 中出现但 train 未见过的关系 <b>{rel_unseen}</b> 个"})
            lk = diagnostics["leakage"]
            if lk["available"]:
                warn_lk = lk["rev_pct"] >= 10 or lk["same_pct"] >= 15
                items.append({"cls": "warn" if warn_lk else "", "html": f"test 实体对泄漏：逆向 (t, h) 在 train 出现占 <b>{lk['rev_pct']}%</b>，同向 (h, t) 占 <b>{lk['same_pct']}%</b><small>合计 {lk['either_pct']}%（{lk['either_hit']:,}/{lk['test_n']:,}）的测试三元组两端已在 train 直接相连</small>"})
        if temporal_info.get("available"):
            items.append({"cls": "warn" if temporal_info["test_overlap_pct"] > 5 and temporal_info["test_overlap_pct"] < 95 else "",
                          "html": f"时序四元组：时间跨度 <b>{temporal_info['min_label']}</b> ~ <b>{temporal_info['max_label']}</b>（共 {temporal_info['unique_ts']:,} 个时间点），划分形态：<b>{temporal_info['split_mode']}</b>"
                                  + (f"<small>test 中有 {temporal_info['test_overlap_pct']}% 落在 train 最大时间（{temporal_info['train_max_label']}）之前</small>" if n_te > 0 else "")})
        if bad_rows:
            items.append({"cls": "warn", "html": f"被跳过的坏行 <b>{bad_rows:,}</b> 条<small>列数不等于 3，或无法按表头映射到 h / r / t</small>"})
        return items

    ents_by_deg = np.argsort(-deg_arr, kind="stable").astype(np.int32)
    top_ents_data = [{"name": names_list[u], "mid": i2e[u], "deg": int(deg_arr[u])} for u in ents_by_deg[:14].tolist()]

    splits_js = [
        {"name": "Train", "n": len(TR), "c": "var(--s1)"},
        {"name": "Valid", "n": len(VA), "c": "var(--s2)"},
        {"name": "Test", "n": len(TE), "c": "var(--s3)"},
    ]

    # ---------- 紧凑 CSR 索引（零百万级 Python 邻接字典） ----------
    _prog(58, "构建紧凑 CSR 索引与抽取交互子图")
    if is_temporal and TR_TS is not None:
        out_ptr, out_dst, out_rel, out_ts, in_ptr, in_dst, in_rel, in_ts = build_csr_with_ts(TR, TR_TS, NE)
    else:
        out_ptr, out_dst, out_rel, in_ptr, in_dst, in_rel = build_csr(TR, NE)
        out_ts = in_ts = None
    eval_ptr, eval_dst, eval_rel, eval_sp = _build_eval_csr(VA, TE, NE)
    del ALL

    HUB_CAP = max(80, int(np.percentile(deg_arr, 99.5))) if NE else 80

    # 向量化计算每个实体的关系多样性，用于自动挑种子
    if len(TR) > 0 and NR > 0 and NE * NR < 10**17:
        nr64 = np.int64(NR)
        er_keys = np.unique(np.concatenate([
            TR[:, 0].astype(np.int64) * nr64 + TR[:, 1].astype(np.int64),
            TR[:, 2].astype(np.int64) * nr64 + TR[:, 1].astype(np.int64),
        ]))
        rel_div = np.bincount((er_keys // nr64).astype(np.int32), minlength=NE)
        del er_keys
    else:
        rel_div = np.zeros(NE, dtype=np.int32)

    cand_idx = np.where((deg_arr >= 4) & (deg_arr <= HUB_CAP))[0]
    if len(cand_idx) > 0:
        scores_c = rel_div[cand_idx].astype(np.float64) * np.log1p(deg_arr[cand_idx]) + 0.001 * deg_arr[cand_idx]
        n_trials = min(len(cand_idx), 16 if len(TR) > 400_000 else 28)
        top_part = np.argpartition(-scores_c, n_trials - 1)[:n_trials]
        trials = cand_idx[top_part[np.argsort(-scores_c[top_part])]].tolist()
    else:
        trials = ents_by_deg[: min(20, NE)].tolist()

    def build_sub_csr(seed_u, max_nodes=62):
        S = {seed_u}
        byrel = collections.defaultdict(list)
        for k in range(int(out_ptr[seed_u]), int(out_ptr[seed_u + 1])):
            o = int(out_dst[k])
            if o != seed_u and int(deg_arr[o]) <= HUB_CAP:
                byrel[int(out_rel[k])].append(o)
        for k in range(int(in_ptr[seed_u]), int(in_ptr[seed_u + 1])):
            o = int(in_dst[k])
            if o != seed_u and int(deg_arr[o]) <= HUB_CAP:
                byrel[int(in_rel[k])].append(o)
        l1 = []
        for r_i, lst in byrel.items():
            l1 += sorted(set(lst), key=lambda x: -int(deg_arr[x]))[:4]
        l1 = sorted(set(l1), key=lambda x: -int(deg_arr[x]))[:16]
        S.update(l1)
        cand = collections.Counter()
        for o in l1:
            for k in range(int(out_ptr[o]), int(out_ptr[o + 1])):
                x = int(out_dst[k])
                if x not in S and x != seed_u and int(deg_arr[x]) <= HUB_CAP:
                    cand[x] += 1
            for k in range(int(in_ptr[o]), int(in_ptr[o + 1])):
                x = int(in_dst[k])
                if x not in S and x != seed_u and int(deg_arr[x]) <= HUB_CAP:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -int(deg_arr[kv[0]])))[: max(0, max_nodes - len(S))]]
        S.update(l2)
        hop = {seed_u: 0}
        for o in l1:
            hop.setdefault(o, 1)
        for x in l2:
            hop.setdefault(x, 2)
        pe = collections.OrderedDict()
        for u in S:
            for k in range(int(out_ptr[u]), int(out_ptr[u + 1])):
                v = int(out_dst[k])
                if v in S and u != v:
                    key = (u, v) if u < v else (v, u)
                    pe.setdefault(key, []).append((u, int(out_rel[k]), v))
        return S, hop, pe

    best = None
    for cseed in trials:
        S_, hop_, pe_ = build_sub_csr(cseed, 62)
        n_, m_ = len(S_), len(pe_)
        ratio = m_ / max(1, n_)
        ok = n_ >= 28 and ratio <= 5.0
        score = (ok, -abs(ratio - 1.8) if ok else -ratio, int(rel_div[cseed]), int(deg_arr[cseed]))
        if best is None or score > best[0]:
            best = (score, cseed, S_, hop_, pe_)
    _, seed_u, sub_ids, hop_ids, sel_pe = best
    seed = i2e[seed_u]

    SG = nx.Graph()
    SG.add_nodes_from(sub_ids)
    for u, v in sel_pe.keys():
        SG.add_edge(u, v)
    comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.0), key=len, reverse=True) if len(sub_ids) > 1 else [{u} for u in sub_ids]
    comm_of = {u: ci for ci, c in enumerate(comms) for u in c}

    TYPE_ORDER = ["中心实体", "1 跳邻居", "2 跳邻居"]
    node_list = sorted(sub_ids, key=lambda u: (hop_ids.get(u, 2), -SG.degree(u), names_list[u]))
    nidx = {u: i for i, u in enumerate(node_list)}
    nodes = []
    for u in node_list:
        t = hop_ids.get(u, 2)
        d = SG.degree(u)
        r = 13.0 if t == 0 else round(min(11.0, 4.2 + math.sqrt(d) * 1.45), 1)
        nodes.append({"id": i2e[u], "n": names_list[u], "t": TYPE_ORDER[t], "c": comm_of.get(u, 0),
                      "d": d, "g": int(deg_arr[u]), "r": r, "lbl": (t <= 1) or (d >= 4)})

    links = []
    for ts in sel_pe.values():
        seen_t, uniq = set(), []
        for x in ts:
            if x not in seen_t:
                seen_t.add(x)
                uniq.append(x)
        h0, r0, t0 = uniq[0]
        r0_s = i2r[r0]
        rels_out = [{"r": _short_rel(i2r[rr]), "full": i2r[rr], "dir": 1 if hh == h0 else -1} for hh, rr, tt in uniq]
        links.append({"s": nidx[h0], "t": nidx[t0], "r": _short_rel(r0_s), "rt": r0_s, "full": r0_s, "rels": rels_out})

    eval_links = _collect_eval_from_csr(sub_ids, eval_ptr, eval_dst, eval_rel, eval_sp, i2r, nidx, limit=80)
    raw_tri_cnt = sum(len(l["rels"]) for l in links)
    graph_types = [{"name": n, "color": c} for n, c in zip(TYPE_ORDER, ["#111827", "#1d4ed8", "#0f766e"])]
    comm_sizes = [len(c) for c in comms]
    graph_desc = (
        f"种子实体是 <b>{html.escape(names_list[seed_u])}</b>（按「关系种类多、度数适中」自动选出，避开巨型枢纽）：先取它的一跳邻居（按关系抽取），"
        f"再向外扩一跳，得到 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tri_cnt}</b> 条训练集三元组，悬停或点击可看全部平行/逆向关系）、"
        f"<b>{len(comms)}</b> 个 Louvain 社区"
        + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边可叠加查看。" if eval_links else "。"))

    # ---------- 全图 Louvain + 结构投影（向量化核心抽样 + CSR 特征构造） ----------
    _prog(74, "全图 Louvain 社区发现与结构投影")
    train_deg = (
        (np.bincount(TR[:, 0], minlength=NE) + np.bincount(TR[:, 2], minlength=NE)).astype(np.int32)
        if len(TR) else np.zeros(NE, dtype=np.int32)
    )
    u_all, v_all = dedup_undirected_edges(TR, NE)
    n_train_edges = len(u_all)
    partial_note = None
    Gl = nx.Graph()
    if n_train_edges <= 450_000:
        Gl.add_nodes_from(range(NE))
        Gl.add_edges_from(zip(u_all.tolist(), v_all.tolist()))
        comm_nodes = list(range(NE))
    else:
        core_cap = 30_000
        keep_ids = ents_by_deg[: min(NE, core_cap)]
        keep_mask = np.zeros(NE, dtype=bool)
        keep_mask[keep_ids] = True
        m_core = keep_mask[u_all] & keep_mask[v_all]
        if int(m_core.sum()) > 500_000 and NE > 15_000:
            core_cap = 15_000
            keep_ids = ents_by_deg[:core_cap]
            keep_mask[:] = False
            keep_mask[keep_ids] = True
            m_core = keep_mask[u_all] & keep_mask[v_all]
        Gl.add_nodes_from(keep_ids.tolist())
        Gl.add_edges_from(zip(u_all[m_core].tolist(), v_all[m_core].tolist()))
        comm_nodes = keep_ids.tolist()
        partial_note = f"数据较大（{n_train_edges:,} 条训练边），社区只在度数最高的 {len(keep_ids):,} 个实体上计算，散点也只展示这些实体。"
    del u_all, v_all

    try:
        full_comms = sorted(nx.community.louvain_communities(Gl, seed=42, resolution=1.0), key=len, reverse=True)
    except Exception:
        full_comms = [set(comm_nodes)]
    TOPN = min(8, len(full_comms))
    comm_idx = np.full(NE, -1, dtype=np.int32)
    for ci, c in enumerate(full_comms):
        for u in c:
            comm_idx[u] = ci

    rng = random.Random(7)
    PER, REST = 90, 60
    sample = []
    for ci in range(TOPN):
        mem = list(full_comms[ci])
        if len(mem) <= PER:
            sample.extend(mem)
        else:
            top = sorted(mem, key=lambda x: -int(train_deg[x]))[: PER // 2]
            top_set = set(top)
            rest = [x for x in mem if x not in top_set]
            sample.extend(top + rng.sample(rest, min(PER - len(top), len(rest))))
    others = np.where(comm_idx >= TOPN)[0].tolist()
    if others:
        sample.extend(rng.sample(others, min(REST, len(others))))
    sample = list(dict.fromkeys(sample))

    comm_names = {}
    for ci in range(TOPN):
        mem = list(full_comms[ci])
        top = sorted(mem, key=lambda x: -int(train_deg[x]))[:2]
        nm = " · ".join(ellipsis(names_list[x], 20) for x in top)
        comm_names[ci] = ellipsis(nm, 48)

    # 结构特征或用户自定义实体嵌入投影（支持上传 emb.npz / emb.tsv）
    user_emb_map, user_emb_dim = _load_user_embeddings(emb_specs, e2i) if emb_specs else ({}, 0)
    used_user_emb = False

    top_r_tr = np.argsort(-rel_freq, kind="stable")[:24].tolist()
    top_r_tr = [ri for ri in top_r_tr if rel_freq[ri] > 0]
    r_slot = np.full(max(1, NR), -1, dtype=np.int32)
    for slot, ri in enumerate(top_r_tr):
        r_slot[ri] = slot
    KR = len(top_r_tr)

    pts = []
    if len(sample) >= 3:
        matched_sample = [u for u in sample if u in user_emb_map] if user_emb_map else []
        if len(matched_sample) >= max(3, int(len(sample) * 0.3)):
            sample = matched_sample
            F = np.vstack([user_emb_map[u] for u in sample]).astype(np.float32)
            used_user_emb = True
        else:
            F = np.zeros((len(sample), KR + 3), dtype=np.float32)
            for i, u in enumerate(sample):
                s1, e1 = int(out_ptr[u]), int(out_ptr[u + 1])
                s2, e2 = int(in_ptr[u]), int(in_ptr[u + 1])
                r_out = out_rel[s1:e1]
                r_in = in_rel[s2:e2]
                d_out = out_dst[s1:e1]
                d_in = in_dst[s2:e2]
                tot_u = float(train_deg[u]) or 1.0
                if KR > 0:
                    if len(r_out):
                        sl = r_slot[r_out]
                        sl = sl[sl >= 0]
                        if len(sl):
                            F[i, :KR] += np.bincount(sl, minlength=KR)
                    if len(r_in):
                        sl = r_slot[r_in]
                        sl = sl[sl >= 0]
                        if len(sl):
                            F[i, :KR] += np.bincount(sl, minlength=KR)
                    F[i, :KR] /= tot_u
                n_rel_u = len(set(r_out.tolist()) | set(r_in.tolist()))
                nbr_cnt_u = len(d_out) + len(d_in)
                nbr_sum_u = (int(train_deg[d_out].sum()) if len(d_out) else 0) + (int(train_deg[d_in].sum()) if len(d_in) else 0)
                F[i, KR] = math.log1p(int(train_deg[u]))
                F[i, KR + 1] = math.log1p(n_rel_u)
                F[i, KR + 2] = math.log1p(nbr_sum_u / max(1, nbr_cnt_u))
        mu = F.mean(0)
        sd = F.std(0)
        sd[sd < 1e-8] = 1.0
        X = (F - mu) / sd
        try:
            U, S_, Vt = np.linalg.svd(X, full_matrices=False)
            XY = U[:, :2] * S_[:2]
        except Exception:
            XY = X[:, :2]
        for k in range(2):
            col = XY[:, k]
            lo, hi = np.percentile(col, 2), np.percentile(col, 98)
            span = hi - lo if hi - lo > 1e-9 else 1.0
            XY[:, k] = np.clip((col - lo) / span, 0, 1)
        Xn = X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-12)
        sim_mat = Xn @ Xn.T
        np.fill_diagonal(sim_mat, -2.0)
        nn_k = min(5, max(0, len(sample) - 1))
        nn_idx = np.argsort(-sim_mat, axis=1)[:, :nn_k] if nn_k else np.empty((len(sample), 0), dtype=np.int64)
        for i, u in enumerate(sample):
            ci = int(comm_idx[u])
            pts.append({"x": round(float(0.05 + 0.9 * XY[i, 0]), 4), "y": round(float(0.05 + 0.9 * XY[i, 1]), 4),
                        "c": ci if 0 <= ci < TOPN else -1, "d": int(train_deg[u]), "n": names_list[u], "m": i2e[u],
                        "nn": [int(j) for j in nn_idx[i]]})

    scatter = {
        "points": pts,
        "comms": [{"id": i, "name": comm_names.get(i, f"社区 {i + 1}"), "size": len(full_comms[i])} for i in range(TOPN)],
        "dim": f"user-emb-{user_emb_dim}d" if used_user_emb else "hub-PCA",
        "per": PER, "rest": REST, "topn": TOPN,
        "note": (f"已加载用户上传的 {user_emb_dim} 维真实实体嵌入（匹配 {len(pts):,} 个采样实体）做 PCA 投影与余弦近邻检索。" if used_user_emb else partial_note),
    }
    error_analysis = _analyze_lp_preds(pred_specs, e2i, names_list, deg_arr) if pred_specs else {"available": False}
    # 宏观骨架图：关系 Schema 共现/串联图 + Louvain 社区超图
    schema_graph = compute_schema_graph_vec(TR, NE, NR, i2r, _short_rel, max_rels=26, max_edges=64)
    comm_graph = compute_comm_supergraph_vec(
        TR, comm_idx, [len(c) for c in full_comms[:TOPN]], comm_names, TOPN, i2r, _short_rel, train_deg, i2e
    )

    named = sum(1 for u in range(NE) if names_list[u] != i2e[u]) if has_auto_names else 0
    ent_note = (f"从 RDF URI 自动提取 {named:,} 个可读名" if (has_nt_lp and not names and named) else
                (f"已匹配 {named:,} 个实体名" if named else "未提供名称，直接显示原始 ID"))
    split_lead = "未提供 valid / test：全部三元组按训练集统计" if only_unlabeled else "按 train / valid / test 划分统计"

    ds_esc = html.escape(dataset_name)
    meta = {
        "dataset": dataset_name, "source": "用户上传", "paper": "—", "family": "—",
        "entities": NE, "relations": NR,
        "triples": {"train": len(TR), "valid": splits_js[1]["n"], "test": splits_js[2]["n"]},
        "avg_degree": round(float(deg_arr.sum()) / max(1, NE), 2),
        "median_degree": median_deg,
        "max_degree": maxd, "max_degree_ent": names_list[max_ent_i] if NE else "",
        "named": named, "ent_note": ent_note, "rel_note": f"{NR:,} 种关系",
        "rel_cap": "按全量三元组计数；悬停可看训练集与全量的差异。",
        "deg_cap": "无向度：每作为头或尾出现一次记 1。双对数坐标下曲线接近直线，说明度分布呈重尾（少数枢纽连接大量实体）。",
        "ent_cap": "按全图无向度排序，长条为相对最高值的比例。",
        "scatter_desc": ("先在全图（训练集边）上跑 Louvain 得到社区；再给每个实体构造「关系类型画像」——前 24 种关系上的边占比，加上 log 度数、关系多样性、邻居平均度数，"
                         "用 PCA 压到二维。位置靠近表示连接模式相似（连着同类关系、度相近），颜色为社区归属——"
                         "这是<b>结构投影</b>，不训练嵌入模型，秒出结果，也不代表 SOTA 指标。"),
        "foot": f"{ds_esc}（用户上传，本机服务解析）· {ent_note} · {split_lead}。",
        "has_defs": False,
        "only_unlabeled": only_unlabeled,
        "title": f"{dataset_name} · 知识图谱数据集可视化",
        "lead": (f"由上传 demo 在本机解析：<b>{NE:,}</b> 个实体、<b>{NR:,}</b> 个关系、<b>{tri_total:,}</b> 条三元组（{split_lead}）。"
                 f"下面按总览、结构画像、交互式子图、结构投影四部分展示；统计全部基于上传文件本身，未做外部校验。"),
        "chips": [f"<b>{ds_esc}</b>", "用户上传", f"{NE:,} 实体 · {NR:,} 关系", split_lead, "本机服务解析 · 离线渲染"],
    }

    min_rel_n = int(rel_freq[rel_freq > 0].min()) if (rel_freq > 0).any() else 0
    base = {
        "meta": meta,
        "splits": splits_js,
        "relations": {"top": top_rels_data, "cardinality": card_stats,
                      "max_rel": {"gloss": top_rels_data[0]["gloss"], "n": top_rels_data[0]["all"]} if top_rels_data else {"gloss": "—", "n": 0},
                      "min_rel_n": min_rel_n},
        "degree": {"ccdf": arr},
        "top_entities": top_ents_data,
        "components": {"count": len(comp_sizes), "largest": comp_sizes[0],
                       "largest_pct": round(100 * comp_sizes[0] / NE, 1), "sizes": comp_sizes[:6]},
        "checks": {"items": check_items(), "dup_cross_split": dup_cross, "self_loops": self_loops,
                   "deg1_entities": deg1, "test_unseen_entities": test_unseen_e,
                   "test_unseen_triples": test_unseen_triples, "test_unseen_relations": rel_unseen,
                   "bad_rows": bad_rows},
        "diagnostics": diagnostics,
        "temporal": temporal_info,
        "error_analysis": error_analysis,
        "schema_graph": schema_graph,
        "comm_graph": comm_graph,
        "graph": {"nodes": nodes, "links": links, "eval_links": eval_links, "seed": seed, "seed_name": names_list[seed_u],
                  "desc": graph_desc, "types": graph_types, "n_comms": len(comms), "comm_sizes": comm_sizes},
    }
    _prog(96, "组装分析报告与全图探索索引")
    graph_index = {
        "task": "lp",
        "n_triples": tri_total,
        "i2e": i2e,
        "e2i": e2i,
        "i2r": i2r,
        "names": names_list,
        "has_names": has_auto_names,
        "deg": deg_arr,
        "ents_by_deg": ents_by_deg,
        "comm_idx": comm_idx,
        "comm_names": comm_names,
        "out_ptr": out_ptr, "out_dst": out_dst, "out_rel": out_rel, "out_ts": out_ts,
        "in_ptr": in_ptr, "in_dst": in_dst, "in_rel": in_rel, "in_ts": in_ts,
        "ts_kind": ts_kind,
        "eval_ptr": eval_ptr, "eval_dst": eval_dst, "eval_rel": eval_rel, "eval_sp": eval_sp,
        "va_hrt": VA, "te_hrt": TE,
        "hub_cap": HUB_CAP,
    }
    return {"base": base, "scatter": scatter, "_index": graph_index}


def _load_names(spec):
    name = spec["name"].lower()
    out = {}
    if name.endswith(".json"):
        try:
            d = json.loads(_read_all_text(spec))
        except Exception:
            return {}
        if isinstance(d, dict):
            return {str(k): str(v) for k, v in d.items()}
        return {}
    rows, _ = _iter_rows(spec, 2)
    for r in rows:
        if r[0] and r[1]:
            out[r[0]] = r[1].replace("_", " ")
    return out


# ==================================================================
# 实体对齐（流式 int32 编码 + CSR 邻接 + 向量化结构同构度）
# ==================================================================
def _new_side():
    return {
        "e2i": {}, "i2e": [], "disp": [],
        "r2i": {}, "i2r": [], "rel_disp": [],
        "key2i": {}, "name2i": {},
        "hs": array("i"), "rs": array("i"), "ts": array("i"),
        "attrs": collections.defaultdict(list),
    }


def _side_intern_ent(side, tok, disp=None):
    u = side["e2i"].get(tok)
    if u is None:
        u = len(side["i2e"])
        side["e2i"][tok] = u
        side["i2e"].append(tok)
        side["disp"].append(disp if disp is not None else tok)
    elif disp is not None and side["disp"][u] == tok:
        side["disp"][u] = disp
    return u


def _side_intern_rel(side, tok, disp=None):
    ri = side["r2i"].get(tok)
    if ri is None:
        ri = len(side["i2r"])
        side["r2i"][tok] = ri
        side["i2r"].append(tok)
        side["rel_disp"].append(disp if disp is not None else tok)
    elif disp is not None and side["rel_disp"][ri] == tok:
        side["rel_disp"][ri] = disp
    return ri


def _resolve_int(side, tok):
    u = side["e2i"].get(tok)
    if u is not None:
        return u
    s = tok.strip()
    u = side["key2i"].get(s)
    if u is not None:
        return u
    n = norm_uri(s)
    u = side["key2i"].get(n)
    if u is not None:
        return u
    u = side["name2i"].get(n)
    if u is not None:
        return u
    tail = re.split(r"[/#]", n)[-1]
    return side["name2i"].get(tail)


ATTR_NT_RE = re.compile(r'^<([^>]+)>\s+<([^>]+)>\s+(.*?)\s*\.\s*$')


def _parse_ea_attrs(spec, side):
    """解析 N-Triples 属性三元组或 3 列 TSV/CSV 属性三元组（流式读取）。"""
    n = 0
    with _open_text_iter(spec) as fh:
        for raw in fh:
            l = raw.rstrip("\r\n")
            if not l.strip():
                continue
            m = ATTR_NT_RE.match(l)
            if m:
                n += 1
                uid = _resolve_int(side, m.group(1))
                if uid is None:
                    continue
                if len(side["attrs"][uid]) >= 8:
                    continue
                prop = norm_uri(m.group(2))
                val = m.group(3)
                val = re.sub(r'^"(.*)"(@[a-z\-]+|\^\^<[^>]+>)?$', r"\1", val)
                val = val.replace('\\"', '"').replace("\\n", " ").strip()
                side["attrs"][uid].append((prop, ellipsis(val, 120)))
                continue
            parts = split_fields(l, spec["sep"])
            if len(parts) >= 3:
                n += 1
                uid = _resolve_int(side, parts[0])
                if uid is None:
                    continue
                if len(side["attrs"][uid]) >= 8:
                    continue
                prop = norm_uri(parts[1]) or parts[1]
                val = " ".join(parts[2:]).strip().strip('"')
                side["attrs"][uid].append((prop, ellipsis(val, 120)))
    return n


def _stream_ea_triples(spec, side):
    """流式读取实体对齐单侧三元组直接写入 int32 缓冲区。"""
    bad = 0
    sep = spec["sep"]
    order = spec.get("order")
    skip_header = bool(spec.get("header"))
    e2i, i2e, disp = side["e2i"], side["i2e"], side["disp"]
    r2i, i2r, rdisp = side["r2i"], side["i2r"], side["rel_disp"]
    hs, rs, ts = side["hs"], side["rs"], side["ts"]
    e_get, r_get = e2i.get, r2i.get

    with _open_text_iter(spec) as fh:
        if sep == "nt":
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                m = NT_REL_RE.match(l)
                if not m:
                    if not ATTR_NT_RE.match(l):
                        bad += 1
                    continue
                h = m.group(1).strip("<>")
                r = m.group(2).strip("<>")
                t = m.group(3).strip("<>")
                hi = e_get(h)
                if hi is None:
                    hi = len(i2e); e2i[h] = hi; i2e.append(h); disp.append(norm_uri(h) or h)
                ri = r_get(r)
                if ri is None:
                    ri = len(i2r); r2i[r] = ri; i2r.append(r); rdisp.append(norm_uri(r) or r)
                ti = e_get(t)
                if ti is None:
                    ti = len(i2e); e2i[t] = ti; i2e.append(t); disp.append(norm_uri(t) or t)
                hs.append(hi); rs.append(ri); ts.append(ti)
        elif sep == "\t" and not order:
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                if skip_header:
                    skip_header = False
                    continue
                parts = l.split("\t")
                if len(parts) != 3:
                    bad += 1
                    continue
                h, r, t = parts[0].strip(), parts[1].strip(), parts[2].strip()
                if not (h and r and t):
                    continue
                hi = e_get(h)
                if hi is None:
                    hi = len(i2e); e2i[h] = hi; i2e.append(h); disp.append(h)
                ri = r_get(r)
                if ri is None:
                    ri = len(i2r); r2i[r] = ri; i2r.append(r); rdisp.append(r)
                ti = e_get(t)
                if ti is None:
                    ti = len(i2e); e2i[t] = ti; i2e.append(t); disp.append(t)
                hs.append(hi); rs.append(ri); ts.append(ti)
        else:
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                if skip_header:
                    skip_header = False
                    continue
                parts = split_fields(l, sep)
                if len(parts) != 3:
                    bad += 1
                    continue
                if order and len(order) == 3:
                    try:
                        h, r, t = parts[order[0]], parts[order[1]], parts[order[2]]
                    except IndexError:
                        bad += 1
                        continue
                else:
                    h, r, t = parts[0], parts[1], parts[2]
                if not (h and r and t):
                    continue
                hi = e_get(h)
                if hi is None:
                    hi = len(i2e); e2i[h] = hi; i2e.append(h); disp.append(h)
                ri = r_get(r)
                if ri is None:
                    ri = len(i2r); r2i[r] = ri; i2r.append(r); rdisp.append(r)
                ti = e_get(t)
                if ti is None:
                    ti = len(i2e); e2i[t] = ti; i2e.append(t); disp.append(t)
                hs.append(hi); rs.append(ri); ts.append(ti)
    return bad


def _stream_ea_pairs(spec, side_a, side_b, pa_buf, pb_buf):
    """流式读取对齐对文件并直接映射为两侧 int32 实体 ID。"""
    bad = 0
    skipped = 0
    sep = spec["sep"]
    order = spec.get("order")
    skip_header = bool(spec.get("header"))
    with _open_text_iter(spec) as fh:
        for raw in fh:
            l = raw.rstrip("\r\n")
            st = l.strip()
            if not st or st[0] == "#":
                continue
            if skip_header:
                skip_header = False
                continue
            parts = split_fields(l, sep)
            if len(parts) != 2:
                bad += 1
                continue
            if order and len(order) == 2:
                raw_a, raw_b = parts[order[0]], parts[order[1]]
            else:
                raw_a, raw_b = parts[0], parts[1]
            ua = _resolve_int(side_a, raw_a)
            ub = _resolve_int(side_b, raw_b)
            if ua is None or ub is None:
                skipped += 1
                continue
            pa_buf.append(ua)
            pb_buf.append(ub)
    return bad, skipped


def _build_ea_subgraph_csr(
    sa, sb, max_side,
    out1_ptr, out1_dst, out1_rel, in1_ptr, in1_dst, in1_rel, d1,
    out2_ptr, out2_dst, out2_rel, in2_ptr, in2_dst, in2_rel, d2,
    a2b, b2a, pair_split_a,
    i2e1, left_names, i2e2, right_names, rel_disp1, rel_disp2,
    trans_by_u, attrs_a, attrs_b,
    desc_prefix, n_align_total,
):
    cap_side = max_side + 4
    l1max = max(10, max_side // 2)

    def build_side_csr(seed_u, o_ptr, o_dst, o_rel, i_ptr, i_dst, i_rel, deg_arr):
        Ss = {seed_u}
        byrel = collections.defaultdict(list)
        for k in range(int(o_ptr[seed_u]), int(o_ptr[seed_u + 1])):
            o = int(o_dst[k])
            if o != seed_u:
                byrel[int(o_rel[k])].append(o)
        for k in range(int(i_ptr[seed_u]), int(i_ptr[seed_u + 1])):
            o = int(i_dst[k])
            if o != seed_u:
                byrel[int(i_rel[k])].append(o)
        l1 = []
        for r_i, lst in byrel.items():
            uniq = set(lst)
            non_hub = [x for x in uniq if int(deg_arr[x]) <= 300]
            pool = non_hub if non_hub else list(uniq)
            l1 += sorted(pool, key=lambda x: -int(deg_arr[x]))[:3]
        l1 = sorted(set(l1), key=lambda x: -int(deg_arr[x]))[:l1max]
        Ss.update(l1)
        cand = collections.Counter()
        for o in l1:
            for k in range(int(o_ptr[o]), int(o_ptr[o + 1])):
                x = int(o_dst[k])
                if x not in Ss and x != seed_u and int(deg_arr[x]) <= 300:
                    cand[x] += 1
            for k in range(int(i_ptr[o]), int(i_ptr[o + 1])):
                x = int(i_dst[k])
                if x not in Ss and x != seed_u and int(deg_arr[x]) <= 300:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -int(deg_arr[kv[0]])))[: max(0, max_side - len(Ss))]]
        Ss.update(l2)
        return Ss

    S1 = build_side_csr(sa, out1_ptr, out1_dst, out1_rel, in1_ptr, in1_dst, in1_rel, d1)
    S2 = build_side_csr(sb, out2_ptr, out2_dst, out2_rel, in2_ptr, in2_dst, in2_rel, d2)

    for _ in range(2):
        for a in list(S1):
            b = int(a2b[a])
            if b >= 0 and b not in S2 and len(S2) < cap_side:
                S2.add(b)
        for b in list(S2):
            a = int(b2a[b])
            if a >= 0 and a not in S1 and len(S1) < cap_side:
                S1.add(a)

    def induced_csr(Ss, o_ptr, o_dst, o_rel, rdisp):
        pe = collections.OrderedDict()
        for u in Ss:
            for k in range(int(o_ptr[u]), int(o_ptr[u + 1])):
                v = int(o_dst[k])
                if v in Ss and u != v:
                    key = (u, v) if u < v else (v, u)
                    pe.setdefault(key, []).append((u, int(o_rel[k]), v))
        merged = []
        for ts in pe.values():
            seen_t, uniq = set(), []
            for x in ts:
                if x not in seen_t:
                    seen_t.add(x)
                    uniq.append(x)
            h0, r0, t0 = uniq[0]
            rels = [{"r": _short_rel(rdisp[rr]), "full": rdisp[rr], "dir": 1 if hh == h0 else -1} for hh, rr, tt in uniq]
            merged.append((h0, r0, t0, rels))
        return merged

    E1 = induced_csr(S1, out1_ptr, out1_dst, out1_rel, rel_disp1)
    E2 = induced_csr(S2, out2_ptr, out2_dst, out2_rel, rel_disp2)

    sd1, sd2 = collections.Counter(), collections.Counter()
    for h, r, t, _ in E1:
        sd1[h] += 1; sd1[t] += 1
    for h, r, t, _ in E2:
        sd2[h] += 1; sd2[t] += 1

    orderA = sorted(S1, key=lambda x: (x != sa, -sd1[x], left_names[x]))
    orderB = sorted(S2, key=lambda x: (x != sb, -sd2[x], right_names[x]))
    Aidx = {u: i for i, u in enumerate(orderA)}
    nodes = []
    for u in orderA:
        d = sd1[u]
        eid_s = i2e1[u]
        nd = {"id": f"A{eid_s}", "eid": eid_s, "n": left_names[u], "s": "A", "d": d, "g": int(d1[u]),
              "r": 13.0 if u == sa else round(min(10.5, 4.0 + math.sqrt(d) * 1.45), 1),
              "lbl": (u == sa) or (d >= 3), "attrs": [[pk, v] for pk, v in attrs_a.get(u, ())[:8]], "desc": ""}
        alt = trans_by_u.get(u)
        if alt and alt != nd["n"]:
            nd["alt"] = alt
        nodes.append(nd)
    off = len(nodes)
    Bidx = {}
    for j, u in enumerate(orderB):
        d = sd2[u]
        eid_s = i2e2[u]
        nodes.append({"id": f"B{eid_s}", "eid": eid_s, "n": right_names[u], "s": "B", "d": d, "g": int(d2[u]),
                      "r": 13.0 if u == sb else round(min(10.5, 4.0 + math.sqrt(d) * 1.45), 1),
                      "lbl": (u == sb) or (d >= 3), "attrs": [[pk, v] for pk, v in attrs_b.get(u, ())[:8]], "desc": ""})
        Bidx[u] = off + j

    sp_names = ("train", "valid", "test")
    align = []
    for u, i in Aidx.items():
        b = int(a2b[u])
        if b >= 0 and b in Bidx:
            sp_c = int(pair_split_a[u])
            sp_lbl = sp_names[sp_c] if 0 <= sp_c <= 2 else "test"
            align.append({"a": i, "b": Bidx[b], "main": bool(u == sa and b == sb), "split": sp_lbl})
    for a in align:
        nodes[a["a"]]["al"] = a["b"]
        nodes[a["b"]]["al"] = a["a"]

    links = []
    for h, r, t, rels in E1:
        nm = rel_disp1[r]
        links.append({"s": Aidx[h], "t": Aidx[t], "r": _short_rel(nm), "full": nm, "rels": rels})
    for h, r, t, rels in E2:
        nm = rel_disp2[r]
        links.append({"s": Bidx[h], "t": Bidx[t], "r": _short_rel(nm), "full": nm, "rels": rels})

    la, lb = left_names[sa], right_names[sb]
    desc = (f"{desc_prefix}：<b>{html.escape(la)}</b> ↔ <b>{html.escape(lb)}</b>。"
            f"左图 <b>{len(S1)}</b> 实体 / <b>{len(E1)}</b> 边，右图 <b>{len(S2)}</b> 实体 / <b>{len(E2)}</b> 边，"
            f"视野内含 <b>{len(align)}</b> 条对齐链接（绿色虚线，其中粗线是种子对）。")
    return {"nodes": nodes, "links": links, "align": align, "desc": desc,
            "seedA": i2e1[sa], "seedB": i2e2[sb], "n_align_total": n_align_total}


def analyze_ea(specs, dataset_name="上传的实体对齐数据集", progress_cb=None):
    def _prog(pct, stage):
        if progress_cb:
            progress_cb(pct, stage)
    _prog(12, "流式读取左右图实体、关系与三元组")
    S = {"A": _new_side(), "B": _new_side()}
    pairs_unlabeled = False
    trans = {}
    names = {}
    bad_rows = 0
    skipped_pairs = 0
    attr_specs = []
    pair_specs = []
    triple_specs = []
    attr_counts = {"A": 0, "B": 0}

    # 第一遍：先加载实体/关系词表、名称映射与译名，保证解析顺序无关
    for s in specs:
        role = s["role"]
        if role == "ignore":
            continue
        if role in ("ea_attr_left", "ea_attr_right"):
            attr_specs.append(("A" if role.endswith("left") else "B", s))
        elif role == "names":
            names.update(_load_names(s))
        elif role == "ea_trans_left":
            trans.update(_load_trans(s))
        elif role in ("ea_ent_left", "ea_ent_right"):
            side = S["A" if role.endswith("left") else "B"]
            rows, nb = _iter_rows(s, 2)
            bad_rows += nb
            for tok, uri in rows:
                n_uri = norm_uri(uri)
                disp = n_uri or tok
                u = _side_intern_ent(side, tok, disp)
                side["key2i"][n_uri] = u
                side["key2i"][uri.strip()] = u
                side["name2i"][disp] = u
        elif role in ("ea_rel_left", "ea_rel_right"):
            side = S["A" if role.endswith("left") else "B"]
            rows, nb = _iter_rows(s, 2)
            bad_rows += nb
            for tok, uri in rows:
                _side_intern_rel(side, tok, norm_uri(uri) or tok)
        elif role in ("ea_left", "ea_right"):
            triple_specs.append(("A" if role == "ea_left" else "B", s))
        elif role in ("ea_pairs", "ea_links_train", "ea_links_valid", "ea_links_test"):
            sp = role.split("_")[-1] if role != "ea_pairs" else "train"
            if role == "ea_pairs":
                pairs_unlabeled = True
            pair_specs.append((sp, s))

    # 第二遍：流式读取左右图三元组为紧凑 int32 数组
    for sk, s in triple_specs:
        bad_rows += _stream_ea_triples(s, S[sk])

    for side in S.values():
        if names:
            for tok, nm in names.items():
                u = side["e2i"].get(tok)
                if u is not None:
                    side["disp"][u] = nm

    # 流式解析属性三元组
    for sk, sp_s in attr_specs:
        attr_counts[sk] += _parse_ea_attrs(sp_s, S[sk])

    TR1 = _arrays_to_hrt(S["A"]["hs"], S["A"]["rs"], S["A"]["ts"])
    TR2 = _arrays_to_hrt(S["B"]["hs"], S["B"]["rs"], S["B"]["ts"])
    S["A"]["hs"] = S["A"]["rs"] = S["A"]["ts"] = None
    S["B"]["hs"] = S["B"]["rs"] = S["B"]["ts"] = None

    if len(TR1) == 0 or len(TR2) == 0:
        raise AnalyzeError("实体对齐需要左图、右图各至少一个三元组文件（每行 h、r、t）。")

    NE1, NE2 = len(S["A"]["i2e"]), len(S["B"]["i2e"])
    NR1, NR2 = len(S["A"]["i2r"]), len(S["B"]["i2r"])

    # 流式解析对齐对
    pair_bufs = {"train": (array("i"), array("i")), "valid": (array("i"), array("i")), "test": (array("i"), array("i"))}
    for sp, s in pair_specs:
        pa_b, pb_b = pair_bufs[sp]
        nb, skp = _stream_ea_pairs(s, S["A"], S["B"], pa_b, pb_b)
        bad_rows += nb
        skipped_pairs += skp

    # 释放仅用于 URI 解析的临时映射
    S["A"]["key2i"].clear(); S["A"]["name2i"].clear()
    S["B"]["key2i"].clear(); S["B"]["name2i"].clear()

    def _pair_arr(pa_b, pb_b):
        n = len(pa_b)
        if n == 0:
            return np.empty((0, 2), dtype=np.int32)
        a = np.empty((n, 2), dtype=np.int32)
        a[:, 0] = np.frombuffer(pa_b, dtype=np.int32)
        a[:, 1] = np.frombuffer(pb_b, dtype=np.int32)
        return a

    P_TR = _pair_arr(*pair_bufs["train"])
    P_VA = _pair_arr(*pair_bufs["valid"])
    P_TE = _pair_arr(*pair_bufs["test"])
    pair_bufs.clear()

    non_empty_p = [p for p in (P_TR, P_VA, P_TE) if len(p)]
    if not non_empty_p:
        raise AnalyzeError("没有可用的对齐对：请上传每行两个 id / 名称的对齐文件（如 train_links、pairs.txt）。")
    ALL_P = np.vstack(non_empty_p)
    if pairs_unlabeled and len(P_VA) == 0 and len(P_TE) == 0:
        P_TR = ALL_P

    a2b = np.full(NE1, -1, dtype=np.int32)
    b2a = np.full(NE2, -1, dtype=np.int32)
    pair_split_a = np.full(NE1, -1, dtype=np.int8)
    for sp_code, p_arr in ((0, P_TR), (1, P_VA), (2, P_TE)):
        if len(p_arr):
            a2b[p_arr[:, 0]] = p_arr[:, 1]
            b2a[p_arr[:, 1]] = p_arr[:, 0]
            pair_split_a[p_arr[:, 0]] = sp_code

    # 度数（向量化）
    _prog(48, f"计算双图度分布、结构同构度与名称相似度（{len(ALL_P):,} 对）")
    d1 = (np.bincount(TR1[:, 0], minlength=NE1) + np.bincount(TR1[:, 2], minlength=NE1)).astype(np.int32)
    d2 = (np.bincount(TR2[:, 0], minlength=NE2) + np.bincount(TR2[:, 2], minlength=NE2)).astype(np.int32)

    # 结构同构度（CSR + int32 向量化）与对齐/未对齐度数偏差
    shist, struct_stats = compute_ea_struct_sim_vec(TR1, TR2, NE1, NE2, ALL_P)
    al1_m = a2b >= 0
    al2_m = b2a >= 0
    un1_m = ~al1_m
    un2_m = ~al2_m
    aligned_avg_deg = [
        round(float(d1[al1_m].mean()), 2) if al1_m.any() else 0.0,
        round(float(d2[al2_m].mean()), 2) if al2_m.any() else 0.0,
    ]
    unaligned_avg_deg = [
        round(float(d1[un1_m].mean()), 2) if un1_m.any() else 0.0,
        round(float(d2[un2_m].mean()), 2) if un2_m.any() else 0.0,
    ]

    # 关系频次
    def top_rels_vec(tr_arr, rdisp, nr, k=8):
        if len(tr_arr) == 0 or nr == 0:
            return []
        cnt = np.bincount(tr_arr[:, 1], minlength=nr)
        idx = np.argsort(-cnt, kind="stable")[:k]
        return [{"rel": rdisp[ri], "gloss": _short_rel(rdisp[ri], 18), "n": int(cnt[ri])} for ri in idx.tolist() if cnt[ri] > 0]

    top1 = top_rels_vec(TR1, S["A"]["rel_disp"], NR1)
    top2 = top_rels_vec(TR2, S["B"]["rel_disp"], NR2)

    # 名称列表 & 译名映射（按 int ID）
    i2e1, i2e2 = S["A"]["i2e"], S["B"]["i2e"]
    disp1, disp2 = S["A"]["disp"], S["B"]["disp"]
    trans_by_u = {}
    if trans:
        e2i1 = S["A"]["e2i"]
        for tok, tv in trans.items():
            u = e2i1.get(tok)
            if u is not None and tv:
                trans_by_u[u] = tv
    left_names = [trans_by_u.get(u) or disp1[u] for u in range(NE1)]
    right_names = disp2

    name_re = re.compile(r"[A-Za-z\u00c0-\u024f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
    chk1 = min(NE1, 20000)
    chk2 = min(NE2, 20000)
    left_readable = sum(1 for u in range(chk1) if name_re.search(left_names[u] or "")) / max(1, chk1)
    right_readable = sum(1 for u in range(chk2) if name_re.search(right_names[u] or "")) / max(1, chk2)
    available = left_readable > 0.2 and right_readable > 0.2

    hist = [0] * 10
    stats = {"n": 0, "median": 0, "exact": 0, "ge50": 0}
    if available:
        if len(ALL_P) > 200_000:
            rng_p = np.random.default_rng(7)
            p_eval = ALL_P[rng_p.choice(len(ALL_P), 100_000, replace=False)]
        else:
            p_eval = ALL_P
        js = [jaccard(left_names[a], right_names[b]) for a, b in p_eval.tolist()]
        for j in js:
            hist[min(9, int(j * 10))] += 1
        srt = sorted(js)
        stats = {"n": len(js), "median": round(srt[len(js) // 2], 3),
                 "exact": round(100 * sum(1 for j in js if j >= 0.999) / len(js), 1),
                 "ge50": round(100 * sum(1 for j in js if j >= 0.5) / len(js), 1)}
        sim_cap = ("把左图实体名（有译名则用译名）与右图实体名都切成小写词元，算集合 Jaccard。"
                   f"最右端深绿色柱是<b>名称完全一致</b>的对齐对（{stats['exact']}%）——不做任何结构学习、只比名字就能命中这么多，"
                   "这就是实体对齐里常说的 <b>name bias</b>；评估时若只报总体 Hits@1，会高估模型「真的理解结构」的能力。")
        sim_note = ""
    else:
        sim_cap = ""
        sim_note = "两侧实体名看起来是纯编号 / ID，无法比较字面相似度；上传包含实体名的 names.json 或 ent_ids 映射后再看这一项。"

    # 度数散点
    rng_np = np.random.default_rng(7)
    n_sc = min(700, len(ALL_P))
    sc_idx = rng_np.choice(len(ALL_P), n_sc, replace=False) if len(ALL_P) > n_sc else np.arange(len(ALL_P))
    deg_scatter = [{"x": int(d1[a]), "y": int(d2[b]), "a": left_names[a], "b": right_names[b]} for a, b in ALL_P[sc_idx].tolist()]

    # 样例对齐对
    src_p = P_TE if len(P_TE) else ALL_P
    p_deg_sum = d1[src_p[:, 0]] + d2[src_p[:, 1]]
    top_k = min(24, len(src_p))
    top_p_idx = np.argpartition(-p_deg_sum, top_k - 1)[:top_k] if len(src_p) > top_k else np.arange(len(src_p))
    top_p_idx = top_p_idx[np.argsort(-p_deg_sum[top_p_idx])]
    step = max(1, len(top_p_idx) // 8)
    examples = [
        {"a": left_names[int(src_p[pi, 0])], "b": right_names[int(src_p[pi, 1])],
         "da": int(d1[src_p[pi, 0]]), "db": int(d2[src_p[pi, 1]]),
         "j": round(jaccard(left_names[int(src_p[pi, 0])], right_names[int(src_p[pi, 1])]), 2) if available else 0.0}
        for pi in top_p_idx[::step][:8].tolist()
    ]

    # ---------- 双图 CSR & 初始双图子图 ----------
    _prog(80, "构建双图 CSR 索引与对齐子图")
    out1_ptr, out1_dst, out1_rel, in1_ptr, in1_dst, in1_rel = build_csr(TR1, NE1)
    out2_ptr, out2_dst, out2_rel, in2_ptr, in2_dst, in2_rel = build_csr(TR2, NE2)
    n_tr1, n_tr2 = len(TR1), len(TR2)
    del TR1, TR2

    min_d = np.minimum(d1[ALL_P[:, 0]], d2[ALL_P[:, 1]])
    sum_d = d1[ALL_P[:, 0]] + d2[ALL_P[:, 1]]
    cand_m = (min_d >= 6) & (min_d <= 80)
    if cand_m.any():
        c_idx = np.where(cand_m)[0]
        # 优先 min_d 最大，其次 sum_d 较小
        best_pos = int(c_idx[np.lexsort((sum_d[c_idx], -min_d[c_idx]))[0]])
    else:
        best_pos = int(np.argmax(min_d))
    sa, sb = int(ALL_P[best_pos, 0]), int(ALL_P[best_pos, 1])

    n_pairs = len(ALL_P)
    n_p_tr, n_p_va, n_p_te = len(P_TR), len(P_VA), len(P_TE)
    del ALL_P, P_TR, P_VA, P_TE

    graph = _build_ea_subgraph_csr(
        sa, sb, 18,
        out1_ptr, out1_dst, out1_rel, in1_ptr, in1_dst, in1_rel, d1,
        out2_ptr, out2_dst, out2_rel, in2_ptr, in2_dst, in2_rel, d2,
        a2b, b2a, pair_split_a,
        i2e1, left_names, i2e2, right_names, S["A"]["rel_disp"], S["B"]["rel_disp"],
        trans_by_u, S["A"]["attrs"], S["B"]["attrs"],
        "种子对齐对（按两侧度数适中的对齐对自动选出）", n_pairs,
    )

    la, lb = left_names[sa], right_names[sb]
    ds_esc = html.escape(dataset_name)
    split_summary = "train {:,} / valid {:,} / test {:,}".format(n_p_tr, n_p_va, n_p_te) + (
        "（未划分，全部记为 train）" if pairs_unlabeled and not (n_p_va or n_p_te) else "")
    if pairs_unlabeled and not (n_p_va or n_p_te):
        pair_cap = ("对齐对是<b>两张图之间的 1-1 映射</b>：每一对 (e<sub>左</sub>, e<sub>右</sub>) 指向现实中的同一个对象。"
                    f"上传的文件没有区分 train / valid / test，demo 把全部 <b>{n_pairs:,}</b> 组对齐对都记为训练集；"
                    f"对齐实体覆盖左图 <b>{round(100 * n_pairs / max(1, NE1), 1)}%</b>、右图 <b>{round(100 * n_pairs / max(1, NE2), 1)}%</b>。")
    else:
        pair_cap = ("对齐对是<b>两张图之间的 1-1 映射</b>：每一对 (e<sub>左</sub>, e<sub>右</sub>) 指向现实中的同一个对象。"
                    "训练用 train 对齐对做监督，valid 调参，test 评测（报告 Hits@1 / MRR）。"
                    f"对齐实体覆盖左图 <b>{round(100 * n_pairs / max(1, NE1), 1)}%</b>、右图 <b>{round(100 * n_pairs / max(1, NE2), 1)}%</b>——其余实体没有对齐标注，是「未标注」而非「一定不对齐」。")

    meta = {
        "task": "entity-alignment", "dataset": dataset_name, "lang": "—",
        "left": "源图谱", "right": "目标图谱",
        "entities": [NE1, NE2],
        "relations": [NR1, NR2],
        "rel_triples": [n_tr1, n_tr2],
        "attr_triples": [attr_counts["A"], attr_counts["B"]],
        "pair_splits": {"train": n_p_tr, "valid": n_p_va, "test": n_p_te},
        "align_total": n_pairs,
        "align_cov": [round(100 * n_pairs / max(1, NE1), 1), round(100 * n_pairs / max(1, NE2), 1)],
        "entities_with_attrs": [len(S["A"]["attrs"]), len(S["B"]["attrs"])],
        "avg_degree": [round(float(d1.sum()) / max(1, NE1), 2), round(float(d2.sum()) / max(1, NE2), 2)],
        "median_degree": [int(np.sort(d1)[NE1 // 2]) if NE1 else 0, int(np.sort(d2)[NE2 // 2]) if NE2 else 0],
        "max_degree": [int(d1.max()) if NE1 else 0, int(d2.max()) if NE2 else 0],
        "aligned_avg_deg": aligned_avg_deg,
        "unaligned_avg_deg": unaligned_avg_deg,
        "seed": {"a": la, "b": lb, "seed_a": i2e1[sa], "seed_b": i2e2[sb]},
        "paper": "—",
        "deg_cap": "两条曲线分别是左右两图实体的无向度补分布；尾部越靠右，说明高度数枢纽越多。两侧度分布不一致时，邻域聚合类对齐模型会受影响。",
        "pair_cap": pair_cap,
        "pairs_unlabeled": pairs_unlabeled,
        "title": f"{dataset_name} · 实体对齐数据集可视化",
        "lead": (f"由上传 demo 在本机解析：左图 <b>{NE1:,}</b> 个实体、右图 <b>{NE2:,}</b> 个实体，"
                 f"<b>{n_pairs:,}</b> 组对齐对（{split_summary}），左图 {n_tr1:,} / 右图 {n_tr2:,} 条关系三元组。"
                 "下面分为总览、结构与对齐特征、双图对齐视图三部分。"),
        "chips": [f"<b>{ds_esc}</b>", "用户上传", f"左 {NE1:,} · 右 {NE2:,} 实体",
                  f"对齐对 {n_pairs:,}", "本机服务解析 · 离线渲染"],
        "ex_sub": "按度数挑选的对齐对" + ("（test 划分）" if n_p_te else ""),
        "foot": (f"<b>数据</b>：{ds_esc}（用户上传，本机服务解析）· 左图 {NE1:,} 实体 / 右图 {NE2:,} 实体 · 对齐对 {n_pairs:,}"
                 + (f" · 跳过无法映射的对齐对 {skipped_pairs} 行" if skipped_pairs else "")
                 + (f" · 跳过坏行 {bad_rows} 行" if bad_rows else "")
                 + "。<br><b>计算</b>：统计、名称相似度与双图子图由本机 Python 服务完成，渲染用 d3 v7.9.2；子图是可读性筛选后的 2 跳邻域，不是全图采样。"),
        "skipped_pairs": skipped_pairs,
        "bad_rows": bad_rows,
    }

    base = {
        "meta": meta,
        "degree": {"left": compute_ccdf(d1, max_points=300), "right": compute_ccdf(d2, max_points=300)},
        "top_rels": {"left": top1, "right": top2},
        "name_sim": {"hist": hist, "stats": stats, "available": available, "cap": sim_cap, "note": sim_note},
        "struct_sim": {"hist": shist, "stats": struct_stats},
        "deg_scatter": deg_scatter,
        "examples": examples,
        "graph": graph,
    }
    ea_index = {
        "task": "ea",
        "n_triples": n_tr1 + n_tr2,
        "i2e1": i2e1, "e2i1": S["A"]["e2i"], "left_names": left_names,
        "i2e2": i2e2, "e2i2": S["B"]["e2i"], "right_names": right_names,
        "rel_disp1": S["A"]["rel_disp"], "rel_disp2": S["B"]["rel_disp"],
        "trans_by_u": trans_by_u,
        "d1": d1, "d2": d2,
        "ent1_by_deg": np.argsort(-d1, kind="stable").astype(np.int32),
        "ent2_by_deg": np.argsort(-d2, kind="stable").astype(np.int32),
        "out1_ptr": out1_ptr, "out1_dst": out1_dst, "out1_rel": out1_rel,
        "in1_ptr": in1_ptr, "in1_dst": in1_dst, "in1_rel": in1_rel,
        "out2_ptr": out2_ptr, "out2_dst": out2_dst, "out2_rel": out2_rel,
        "in2_ptr": in2_ptr, "in2_dst": in2_dst, "in2_rel": in2_rel,
        "attrs_a": dict(S["A"]["attrs"]),
        "attrs_b": dict(S["B"]["attrs"]),
        "a2b": a2b, "b2a": b2a,
        "pair_split_a": pair_split_a,
        "n_align_total": n_pairs,
    }
    return base, ea_index


def _load_trans(spec):
    out = {}
    try:
        d = json.loads(_read_all_text(spec))
    except Exception:
        return out
    if isinstance(d, dict):
        for k, v in d.items():
            out[str(k)] = " ".join(v) if isinstance(v, (list, tuple)) else str(v)
        return out
    for item in d if isinstance(d, list) else []:
        try:
            k, v = item[0], item[1]
        except Exception:
            continue
        out[str(k)] = " ".join(v) if isinstance(v, (list, tuple)) else str(v)
    return out


# ------------------------------------------------------------------
# 入口
# ------------------------------------------------------------------
def analyze(files, mapping=None, task=None, dataset_name=None, progress_cb=None):
    if progress_cb:
        progress_cb(5, "嗅探文件格式与任务角色")
    expanded = expand_files(files)
    ins, layouts = _inspect_expanded(expanded)
    specs = _build_specs(expanded, ins, layouts, mapping or {})
    task = task if task in ("lp", "ea") else ins.get("task")
    if task is None:
        raise AnalyzeError("无法判定任务类型：没有读到三元组文件。")
    name = dataset_name or "上传的数据集"
    if task == "lp":
        res = analyze_lp(specs, name, progress_cb=progress_cb)
        res["task"] = "lp"
        if progress_cb:
            progress_cb(100, "分析完成")
        return res
    res, ea_idx = analyze_ea(specs, name, progress_cb=progress_cb)
    res["__task"] = "ea"
    if progress_cb:
        progress_cb(100, "分析完成")
    return {"task": "ea", "base": res, "_index": ea_idx}


# ------------------------------------------------------------------
# 全图动态探索：实体搜索 / 动态子图 / 展开邻居 / 最短推理路径（CSR 零字典拷贝）
# ------------------------------------------------------------------
MAX_SUBGRAPH_LINKS = 900  # 稠密 200~300 节点子图的 SVG 边预算上限，防止浏览器掉帧


def _merge_lp_induced_csr(sub_ids, out_ptr, out_dst, out_rel, i2r, nidx, seed_u=None, max_links=MAX_SUBGRAPH_LINKS,
                          out_ts=None, ts_kind=None, t_min=None, t_max=None):
    pe = collections.OrderedDict()
    for u in sub_ids:
        for k in range(int(out_ptr[u]), int(out_ptr[u + 1])):
            v = int(out_dst[k])
            if v in sub_ids and u != v:
                ts_v = None
                if out_ts is not None:
                    ts_v = int(out_ts[k])
                    if t_min is not None and ts_v < t_min:
                        continue
                    if t_max is not None and ts_v > t_max:
                        continue
                key = (u, v) if u < v else (v, u)
                pe.setdefault(key, []).append((u, int(out_rel[k]), v, ts_v))
    links = []
    for ts in pe.values():
        seen_t, uniq = set(), []
        for x in ts:
            if x not in seen_t:
                seen_t.add(x)
                uniq.append(x)
        h0, r0, t0, _ = uniq[0]
        r0_s = i2r[r0]
        rels = []
        for hh, rr, tt, tv in uniq:
            lbl = _short_rel(i2r[rr])
            full = i2r[rr]
            if tv is not None:
                ts_s = _fmt_ts_value(tv, ts_kind)
                lbl = f"{lbl} [{ts_s}]"
                full = f"{full} @ {ts_s}"
            rels.append({"r": lbl, "full": full, "dir": 1 if hh == h0 else -1})
        prio = (1 if (seed_u is not None and (h0 == seed_u or t0 == seed_u)) else 0, len(rels))
        links.append((prio, {"s": nidx[h0], "t": nidx[t0], "r": _short_rel(r0_s), "rt": r0_s, "full": r0_s, "rels": rels}))
    total_links = len(links)
    if max_links and total_links > max_links:
        links.sort(key=lambda x: (-x[0][0], -x[0][1]))
        links = links[:max_links]
    return [item for _, item in links], total_links


def _collect_eval_from_csr(sub_ids, eval_ptr, eval_dst, eval_rel, eval_sp, i2r, nidx, limit=80):
    test_out, valid_out = [], []
    seen_e = set()
    for u in sub_ids:
        for k in range(int(eval_ptr[u]), int(eval_ptr[u + 1])):
            v = int(eval_dst[k])
            if v not in sub_ids or u == v:
                continue
            r_i = int(eval_rel[k])
            sp_c = int(eval_sp[k])
            key = (u, r_i, v)
            if key in seen_e:
                continue
            seen_e.add(key)
            r_s = i2r[r_i]
            item = {"s": nidx[u], "t": nidx[v], "r": _short_rel(r_s), "full": r_s, "split": "test" if sp_c == 0 else "valid"}
            if sp_c == 0:
                test_out.append(item)
                if len(test_out) >= limit:
                    return test_out
            elif len(valid_out) < limit:
                valid_out.append(item)
    return (test_out + valid_out)[:limit]


_WORD_SPLIT_RE = re.compile(r"[\s_/\-.:]+")


def _build_prefix_buckets(order_arr, names, i2e=None, trans_by_u=None):
    """为超大实体集构建轻量首字符倒排桶（按度数降序排列），把百万实体前缀搜索压到毫秒级。"""
    lo_names = [s.lower() for s in names]
    lo_ids = [s.lower() for s in i2e] if (i2e is not None and i2e is not names) else None
    lo_trans = {u: v.lower() for u, v in trans_by_u.items()} if trans_by_u else None
    buckets = collections.defaultdict(lambda: array("i"))
    for u in order_arr.tolist():
        seen_ch = set()
        s = lo_names[u]
        if s:
            seen_ch.add(s[0])
            for tok in _WORD_SPLIT_RE.split(s):
                if tok:
                    seen_ch.add(tok[0])
        if lo_ids is not None:
            eid_s = lo_ids[u]
            if eid_s:
                seen_ch.add(eid_s[0])
        if lo_trans is not None:
            ts = lo_trans.get(u)
            if ts:
                seen_ch.add(ts[0])
                for tok in _WORD_SPLIT_RE.split(ts):
                    if tok:
                        seen_ch.add(tok[0])
        for ch in seen_ch:
            buckets[ch].append(u)
    return {"lo_names": lo_names, "lo_ids": lo_ids, "lo_trans": lo_trans, "buckets": dict(buckets)}


def search_entities(index, q, side="all", limit=20):
    q = (q or "").strip().lower()
    limit = max(1, min(50, int(limit or 20)))
    if not index:
        return []
    if index["task"] == "lp":
        i2e = index["i2e"]
        names = index["names"]
        has_names = index.get("has_names", False)
        deg = index["deg"]
        if not q:
            return [{"id": i2e[u], "name": names[u], "deg": int(deg[u])} for u in index["ents_by_deg"][:limit].tolist()]
        cache = index.get("_sc")
        if cache is None and len(names) >= 10_000:
            cache = _build_prefix_buckets(index["ents_by_deg"], names, i2e if has_names else None)
            index["_sc"] = cache
        pref, sub = [], []
        if cache is not None:
            lo_names, lo_ids = cache["lo_names"], cache["lo_ids"]
            b = cache["buckets"].get(q[0])
            seen_u = set()
            if b is not None:
                for u in b:
                    lo = lo_names[u]
                    eid_lo = lo_ids[u] if lo_ids is not None else ""
                    if lo.startswith(q) or (eid_lo and eid_lo.startswith(q)):
                        pref.append({"id": i2e[u], "name": names[u], "deg": int(deg[u])})
                        seen_u.add(u)
                        if len(pref) >= limit:
                            return pref
                    elif len(sub) < limit and (q in lo or (eid_lo and q in eid_lo)):
                        sub.append({"id": i2e[u], "name": names[u], "deg": int(deg[u])})
                        seen_u.add(u)
            if len(pref) + len(sub) < limit:
                for u in index["ents_by_deg"].tolist():
                    if u in seen_u:
                        continue
                    lo = lo_names[u]
                    if q in lo or (lo_ids is not None and q in lo_ids[u]):
                        sub.append({"id": i2e[u], "name": names[u], "deg": int(deg[u])})
                        if len(pref) + len(sub) >= limit:
                            break
            return (pref + sub)[:limit]

        for u in index["ents_by_deg"].tolist():
            nm = names[u]
            lo = nm.lower()
            if has_names:
                eid_lo = i2e[u].lower()
                if lo.startswith(q) or eid_lo.startswith(q):
                    pref.append({"id": i2e[u], "name": nm, "deg": int(deg[u])})
                    if len(pref) >= limit:
                        break
                elif len(sub) < limit and (q in lo or q in eid_lo):
                    sub.append({"id": i2e[u], "name": nm, "deg": int(deg[u])})
            else:
                if lo.startswith(q):
                    pref.append({"id": i2e[u], "name": nm, "deg": int(deg[u])})
                    if len(pref) >= limit:
                        break
                elif len(sub) < limit and q in lo:
                    sub.append({"id": i2e[u], "name": nm, "deg": int(deg[u])})
        return (pref + sub)[:limit]

    # EA search（基于紧凑 int32 索引 + 大图倒排桶）
    res_pref, res_sub = [], []
    sides = [
        ("A", index["ent1_by_deg"], index["i2e1"], index["left_names"], index["d1"], index["a2b"], index["right_names"]),
        ("B", index["ent2_by_deg"], index["i2e2"], index["right_names"], index["d2"], index["b2a"], index["left_names"]),
    ]
    if side in ("A", "B"):
        sides = [x for x in sides if x[0] == side]
    for sk, e_ord, i2e_s, nms, degs, pmap, pnms in sides:
        trans = index["trans_by_u"] if sk == "A" else {}
        if not q:
            for u in e_ord[:limit].tolist():
                p = int(pmap[u])
                res_pref.append({"id": i2e_s[u], "name": nms[u], "side": sk, "deg": int(degs[u]),
                                 "aligned": p >= 0, "partner": pnms[p] if p >= 0 else ""})
            continue
        ck = "_sc_" + sk
        cache = index.get(ck)
        if cache is None and len(nms) >= 10_000:
            cache = _build_prefix_buckets(e_ord, nms, i2e_s, trans if sk == "A" else None)
            index[ck] = cache
        if cache is not None:
            lo_names, lo_ids, lo_trans = cache["lo_names"], cache["lo_ids"], cache["lo_trans"]
            b = cache["buckets"].get(q[0])
            seen_u = set()
            if b is not None:
                for u in b:
                    lo = lo_names[u]
                    eid_lo = lo_ids[u] if lo_ids is not None else lo
                    alt_lo = lo_trans.get(u, "") if lo_trans is not None else ""
                    if lo.startswith(q) or (alt_lo and alt_lo.startswith(q)) or eid_lo.startswith(q):
                        p = int(pmap[u])
                        res_pref.append({"id": i2e_s[u], "name": nms[u], "side": sk, "deg": int(degs[u]),
                                         "aligned": p >= 0, "partner": pnms[p] if p >= 0 else ""})
                        seen_u.add(u)
                        if len(res_pref) >= limit * 2:
                            break
                    elif len(res_sub) < limit * 2 and (q in lo or (alt_lo and q in alt_lo) or q in eid_lo):
                        p = int(pmap[u])
                        res_sub.append({"id": i2e_s[u], "name": nms[u], "side": sk, "deg": int(degs[u]),
                                        "aligned": p >= 0, "partner": pnms[p] if p >= 0 else ""})
                        seen_u.add(u)
            if len(res_pref) + len(res_sub) < limit:
                for u in e_ord.tolist():
                    if u in seen_u:
                        continue
                    lo = lo_names[u]
                    eid_lo = lo_ids[u] if lo_ids is not None else lo
                    alt_lo = lo_trans.get(u, "") if lo_trans is not None else ""
                    if q in lo or (alt_lo and q in alt_lo) or q in eid_lo:
                        p = int(pmap[u])
                        res_sub.append({"id": i2e_s[u], "name": nms[u], "side": sk, "deg": int(degs[u]),
                                        "aligned": p >= 0, "partner": pnms[p] if p >= 0 else ""})
                        if len(res_pref) + len(res_sub) >= limit * 2:
                            break
            continue
        for u in e_ord.tolist():
            nm = nms[u]
            alt = trans.get(u, "")
            eid_s = i2e_s[u]
            lo = nm.lower()
            alt_lo = alt.lower() if alt else ""
            eid_lo = eid_s.lower()
            if lo.startswith(q) or (alt_lo and alt_lo.startswith(q)) or eid_lo.startswith(q):
                p = int(pmap[u])
                res_pref.append({"id": eid_s, "name": nm, "side": sk, "deg": int(degs[u]),
                                 "aligned": p >= 0, "partner": pnms[p] if p >= 0 else ""})
                if len(res_pref) >= limit * 2:
                    break
            elif len(res_sub) < limit * 2 and (q in lo or (alt_lo and q in alt_lo) or q in eid_lo):
                p = int(pmap[u])
                res_sub.append({"id": eid_s, "name": nm, "side": sk, "deg": int(degs[u]),
                                "aligned": p >= 0, "partner": pnms[p] if p >= 0 else ""})
    res_pref.sort(key=lambda x: (-int(x["aligned"]), -x["deg"]))
    res_sub.sort(key=lambda x: (-int(x["aligned"]), -x["deg"]))
    return (res_pref + res_sub)[:limit]


def build_lp_subgraph_from_index(index, seed, hops=2, max_nodes=62, t_min=None, t_max=None):
    e2i, names, deg = index["e2i"], index["names"], index["deg"]
    seed_u = e2i.get(seed)
    if seed_u is None:
        raise AnalyzeError(f"实体不存在：{seed}")
    hops = 1 if int(hops) <= 1 else 2
    max_nodes = max(12, min(300, int(max_nodes or 62)))
    out_ptr, out_dst, out_rel, out_ts = index["out_ptr"], index["out_dst"], index["out_rel"], index.get("out_ts")
    in_ptr, in_dst, in_rel, in_ts = index["in_ptr"], index["in_dst"], index["in_rel"], index.get("in_ts")
    hub_cap = index["hub_cap"]
    t_min_i = int(t_min) if (t_min is not None and str(t_min).strip() != "") else None
    t_max_i = int(t_max) if (t_max is not None and str(t_max).strip() != "") else None

    def _ts_ok(arr, k):
        if arr is None or (t_min_i is None and t_max_i is None):
            return True
        v = int(arr[k])
        return (t_min_i is None or v >= t_min_i) and (t_max_i is None or v <= t_max_i)

    S = {seed_u}
    byrel = collections.defaultdict(list)
    for k in range(int(out_ptr[seed_u]), int(out_ptr[seed_u + 1])):
        if not _ts_ok(out_ts, k): continue
        o = int(out_dst[k])
        if o != seed_u:
            byrel[int(out_rel[k])].append(o)
    for k in range(int(in_ptr[seed_u]), int(in_ptr[seed_u + 1])):
        if not _ts_ok(in_ts, k): continue
        o = int(in_dst[k])
        if o != seed_u:
            byrel[int(in_rel[k])].append(o)

    l1 = []
    per_rel = max(8, max_nodes // 8) if hops == 1 else max(4, max_nodes // 14)
    for r_i, lst in byrel.items():
        uniq = set(lst)
        non_hub = [x for x in uniq if int(deg[x]) <= hub_cap]
        pool = non_hub if non_hub else list(uniq)
        l1 += sorted(pool, key=lambda x: -int(deg[x]))[:per_rel]
    l1_cap = max_nodes - 1 if hops == 1 else min(max(18, max_nodes // 3), max_nodes - 1)
    l1 = sorted(set(l1), key=lambda x: -int(deg[x]))[:l1_cap]
    S.update(l1)

    l2 = []
    if hops >= 2 and len(S) < max_nodes:
        cand = collections.Counter()
        for o in l1:
            for k in range(int(out_ptr[o]), int(out_ptr[o + 1])):
                if not _ts_ok(out_ts, k): continue
                x = int(out_dst[k])
                if x not in S and x != seed_u and int(deg[x]) <= hub_cap:
                    cand[x] += 1
            for k in range(int(in_ptr[o]), int(in_ptr[o + 1])):
                if not _ts_ok(in_ts, k): continue
                x = int(in_dst[k])
                if x not in S and x != seed_u and int(deg[x]) <= hub_cap:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -int(deg[kv[0]])))[: max(0, max_nodes - len(S))]]
        S.update(l2)

    hop_map = {seed_u: 0}
    for o in l1:
        hop_map.setdefault(o, 1)
    for x in l2:
        hop_map.setdefault(x, 2)

    ts_note = ""
    if out_ts is not None and (t_min_i is not None or t_max_i is not None):
        tk = index.get("ts_kind") or "int"
        lo_s = _fmt_ts_value(t_min_i, tk) if t_min_i is not None else "起始"
        hi_s = _fmt_ts_value(t_max_i, tk) if t_max_i is not None else "结束"
        ts_note = f"，时间窗口 {lo_s} ~ {hi_s}"

    return _pack_lp_subgraph(index, S, hop_map, seed_u,
                             f"动态子图（以 <b>{html.escape(names[seed_u])}</b> 为种子，{hops} 跳邻域，上限 {max_nodes} 节点{ts_note}）",
                             t_min=t_min_i, t_max=t_max_i)


def build_community_subgraph(index, comm_id, max_nodes=62):
    """按 Louvain 社区 ID 下钻抽取该社区核心实体子图。"""
    comm_idx = index.get("comm_idx")
    if comm_idx is None:
        raise AnalyzeError("当前结果不包含社区索引。")
    ci = int(comm_id)
    mem = np.where(comm_idx == ci)[0]
    if len(mem) == 0:
        raise AnalyzeError(f"未找到社区 {ci + 1} 的实体。")
    deg = index["deg"]
    names = index["names"]
    max_nodes = max(12, min(300, int(max_nodes or 62)))
    out_ptr, out_dst = index["out_ptr"], index["out_dst"]
    in_ptr, in_dst = index["in_ptr"], index["in_dst"]

    # 按度数挑选核心成员，并从核心枢纽做社区内 BFS 补齐以保证连通性
    ord_m = mem[np.argsort(-deg[mem])]
    seed_u = int(ord_m[0])
    S = {seed_u}
    q = collections.deque([seed_u])
    while q and len(S) < max_nodes:
        u = q.popleft()
        nbrs = []
        for k in range(int(out_ptr[u]), int(out_ptr[u + 1])):
            v = int(out_dst[k])
            if int(comm_idx[v]) == ci and v not in S:
                nbrs.append(v)
        for k in range(int(in_ptr[u]), int(in_ptr[u + 1])):
            v = int(in_dst[k])
            if int(comm_idx[v]) == ci and v not in S:
                nbrs.append(v)
        nbrs = sorted(set(nbrs), key=lambda x: -int(deg[x]))[: max(8, max_nodes // 4)]
        for v in nbrs:
            S.add(v)
            q.append(v)
            if len(S) >= max_nodes:
                break
    # 若连通扩展未满上限，补该社区其余高度数节点
    if len(S) < max_nodes:
        for u in ord_m.tolist():
            if u not in S:
                S.add(u)
                if len(S) >= max_nodes:
                    break
    type_map = {u: (0 if u == seed_u else 1) for u in S}
    cname = (index.get("comm_names") or {}).get(ci, f"社区 {ci + 1}")
    return _pack_lp_subgraph(
        index, S, type_map, seed_u,
        f"社区下钻：<b>社区 {ci + 1}（{html.escape(cname)}）</b>核心子图（共 {len(mem):,} 个社区实体，展示前 {len(S)} 个）",
    )


def _pack_lp_subgraph(index, sub_ids, type_map, seed_u, desc_prefix, custom_types=None, t_min=None, t_max=None):
    i2e, i2r, names, deg = index["i2e"], index["i2r"], index["names"], index["deg"]
    out_ptr, out_dst, out_rel, out_ts = index["out_ptr"], index["out_dst"], index["out_rel"], index.get("out_ts")

    SG = nx.Graph()
    SG.add_nodes_from(sub_ids)
    for u in sub_ids:
        for k in range(int(out_ptr[u]), int(out_ptr[u + 1])):
            if out_ts is not None and (t_min is not None or t_max is not None):
                tv = int(out_ts[k])
                if (t_min is not None and tv < t_min) or (t_max is not None and tv > t_max):
                    continue
            v = int(out_dst[k])
            if v in sub_ids and u != v:
                SG.add_edge(u, v)
    comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.0), key=len, reverse=True) if len(sub_ids) > 1 else [{u} for u in sub_ids]
    comm_of = {u: ci for ci, c in enumerate(comms) for u in c}

    if custom_types:
        type_order, graph_types = custom_types
        node_list = sorted(sub_ids, key=lambda u: (type_order.index(type_map.get(u, type_order[-1])), -SG.degree(u), names[u]))
    else:
        type_order = ["中心实体", "1 跳邻居", "2 跳邻居", "扩展邻居"]
        graph_types = [
            {"name": "中心实体", "color": "#111827"},
            {"name": "1 跳邻居", "color": "#1d4ed8"},
            {"name": "2 跳邻居", "color": "#0f766e"},
            {"name": "扩展邻居", "color": "#b45309"},
        ]
        node_list = sorted(sub_ids, key=lambda u: (type_map.get(u, 2) if isinstance(type_map.get(u, 2), int) else 3, -SG.degree(u), names[u]))

    nidx = {u: i for i, u in enumerate(node_list)}
    dense_lbl_min = 6 if len(node_list) > 120 else 4
    nodes = []
    for u in node_list:
        raw_t = type_map.get(u, 2)
        t_lbl = raw_t if isinstance(raw_t, str) else type_order[min(raw_t, len(type_order) - 1)]
        d = SG.degree(u)
        is_center = (u == seed_u) or t_lbl in ("中心实体", "起点", "终点")
        r = 13.0 if is_center else round(min(11.0, 4.2 + math.sqrt(d) * 1.45), 1)
        show_lbl = is_center or (t_lbl in ("路径节点", "扩展邻居")) or (t_lbl == "1 跳邻居" and len(node_list) <= 120) or (d >= dense_lbl_min)
        nodes.append({"id": i2e[u], "n": names[u], "t": t_lbl, "c": comm_of.get(u, 0),
                      "d": d, "g": int(deg[u]), "r": r, "lbl": show_lbl})
    links, total_links = _merge_lp_induced_csr(
        sub_ids, out_ptr, out_dst, out_rel, i2r, nidx, seed_u=seed_u,
        out_ts=out_ts, ts_kind=index.get("ts_kind"), t_min=t_min, t_max=t_max
    )
    eval_links = _collect_eval_from_csr(
        sub_ids, index["eval_ptr"], index["eval_dst"], index["eval_rel"], index["eval_sp"], i2r, nidx
    )
    raw_tris = sum(len(l["rels"]) for l in links)
    trim_note = f"（稠密子图按中心优先裁剪显示 {len(links):,}/{total_links:,} 条边以保流畅）" if total_links > len(links) else ""
    desc = (f"{desc_prefix}：共 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边{trim_note}（合并自 <b>{raw_tris}</b> 条训练集三元组）、"
            f"<b>{len(comms)}</b> 个社区" + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边。" if eval_links else "。"))
    return {"nodes": nodes, "links": links, "eval_links": eval_links, "seed": i2e[seed_u], "seed_name": names[seed_u],
            "desc": desc, "types": graph_types, "n_comms": len(comms), "comm_sizes": [len(c) for c in comms]}


def expand_lp_node(index, node_id, existing_ids, limit=15):
    e2i, deg, names = index["e2i"], index["deg"], index["names"]
    out_ptr, out_dst = index["out_ptr"], index["out_dst"]
    in_ptr, in_dst = index["in_ptr"], index["in_dst"]
    node_u = e2i.get(node_id)
    if node_u is None:
        raise AnalyzeError(f"实体不存在：{node_id}")
    limit = max(1, min(60, int(limit or 15)))
    S = {e2i[e] for e in (existing_ids or []) if e in e2i}
    S.add(node_u)
    MAX_EXPAND_NODES = 300
    if len(S) >= MAX_EXPAND_NODES:
        raise AnalyzeError(f"当前子图节点已达 {MAX_EXPAND_NODES} 个上限，建议改用「以此节点为种子」重新聚焦。")
    cands = collections.Counter()
    for k in range(int(out_ptr[node_u]), int(out_ptr[node_u + 1])):
        o = int(out_dst[k])
        if o not in S:
            cands[o] += 1
    for k in range(int(in_ptr[node_u]), int(in_ptr[node_u + 1])):
        o = int(in_dst[k])
        if o not in S:
            cands[o] += 1
    add = [x for x, _ in sorted(cands.items(), key=lambda kv: (-kv[1], -int(deg[kv[0]])))[: min(limit, MAX_EXPAND_NODES - len(S))]]
    type_map = {u: (0 if u == node_u else 1) for u in S}
    for x in add:
        S.add(x)
        type_map[x] = 3
    return {
        "added": len(add),
        "graph": _pack_lp_subgraph(index, S, type_map, node_u,
                                   f"按需展开 <b>{html.escape(names[node_u])}</b>（新加入 {len(add)} 个邻居）"),
    }


def find_lp_paths(index, src, dst, max_hops=4):
    e2i, i2e, i2r, names = index["e2i"], index["i2e"], index["i2r"], index["names"]
    out_ptr, out_dst, out_rel = index["out_ptr"], index["out_dst"], index["out_rel"]
    in_ptr, in_dst, in_rel = index["in_ptr"], index["in_dst"], index["in_rel"]
    src_u = e2i.get(src)
    dst_u = e2i.get(dst)
    if src_u is None or dst_u is None:
        raise AnalyzeError("起点或终点实体不存在。")
    if src_u == dst_u:
        raise AnalyzeError("起点与终点不能为同一实体。")
    max_hops = max(1, min(5, int(max_hops or 4)))

    # 双向 BFS（基于 CSR，百万边图上毫秒级找到最短推理路径）
    dist_f = {src_u: 0}
    dist_b = {dst_u: 0}
    par_f = collections.defaultdict(list)  # v -> [(u, r_i, dir_u_to_v)]
    par_b = collections.defaultdict(list)  # v -> [(u_next_toward_dst, r_i, dir_v_to_u)]
    front_f = {src_u}
    front_b = {dst_u}
    step_f = 0
    step_b = 0
    meet = set()
    MAX_VISIT = 150_000

    while front_f and front_b and (step_f + step_b) < max_hops:
        if len(dist_f) + len(dist_b) > MAX_VISIT:
            break
        if len(front_f) <= len(front_b):
            step_f += 1
            nxt = set()
            for u in front_f:
                seen_v = set()
                for k in range(int(out_ptr[u]), int(out_ptr[u + 1])):
                    v = int(out_dst[k])
                    if v == u or v in seen_v:
                        continue
                    seen_v.add(v)
                    if v not in dist_f:
                        dist_f[v] = step_f
                        nxt.add(v)
                        par_f[v].append((u, int(out_rel[k]), 1))
                    elif dist_f[v] == step_f and len(par_f[v]) < 6:
                        par_f[v].append((u, int(out_rel[k]), 1))
                for k in range(int(in_ptr[u]), int(in_ptr[u + 1])):
                    v = int(in_dst[k])
                    if v == u or v in seen_v:
                        continue
                    seen_v.add(v)
                    if v not in dist_f:
                        dist_f[v] = step_f
                        nxt.add(v)
                        par_f[v].append((u, int(in_rel[k]), -1))
                    elif dist_f[v] == step_f and len(par_f[v]) < 6:
                        par_f[v].append((u, int(in_rel[k]), -1))
            front_f = nxt
            hit = front_f & dist_b.keys()
            if hit:
                meet = hit
                break
        else:
            step_b += 1
            nxt = set()
            for u in front_b:
                seen_v = set()
                # v -> u（u 的入边），沿路径 v -> u 方向为 +1
                for k in range(int(in_ptr[u]), int(in_ptr[u + 1])):
                    v = int(in_dst[k])
                    if v == u or v in seen_v:
                        continue
                    seen_v.add(v)
                    if v not in dist_b:
                        dist_b[v] = step_b
                        nxt.add(v)
                        par_b[v].append((u, int(in_rel[k]), 1))
                    elif dist_b[v] == step_b and len(par_b[v]) < 6:
                        par_b[v].append((u, int(in_rel[k]), 1))
                # u -> v（u 的出边），沿路径 v -> u 方向为 -1
                for k in range(int(out_ptr[u]), int(out_ptr[u + 1])):
                    v = int(out_dst[k])
                    if v == u or v in seen_v:
                        continue
                    seen_v.add(v)
                    if v not in dist_b:
                        dist_b[v] = step_b
                        nxt.add(v)
                        par_b[v].append((u, int(out_rel[k]), -1))
                    elif dist_b[v] == step_b and len(par_b[v]) < 6:
                        par_b[v].append((u, int(out_rel[k]), -1))
            front_b = nxt
            hit = front_b & dist_f.keys()
            if hit:
                meet = hit
                break

    if not meet:
        return {"found": False, "length": None, "paths": [], "graph": None}

    found_len = step_f + step_b

    def _mk_step(u, v, r_i, dr):
        r_s = i2r[r_i]
        return {"s": i2e[u], "s_name": names[u], "t": i2e[v], "t_name": names[v],
                "r": _short_rel(r_s), "full": r_s, "dir": dr}

    def _back_f(cur, acc, out_list, cap):
        if len(out_list) >= cap:
            return
        if cur == src_u:
            out_list.append(list(reversed(acc)))
            return
        for prev, r_i, dr in par_f[cur]:
            _back_f(prev, acc + [_mk_step(prev, cur, r_i, dr)], out_list, cap)

    def _back_b(cur, acc, out_list, cap):
        if len(out_list) >= cap:
            return
        if cur == dst_u:
            out_list.append(list(acc))
            return
        for nxt_u, r_i, dr in par_b[cur]:
            _back_b(nxt_u, acc + [_mk_step(cur, nxt_u, r_i, dr)], out_list, cap)

    paths = []
    for m in sorted(meet)[:8]:
        if len(paths) >= 5:
            break
        prefs, suffs = [], []
        _back_f(m, [], prefs, 5)
        _back_b(m, [], suffs, 5)
        for pr in prefs:
            for sf in suffs:
                paths.append(pr + sf)
                if len(paths) >= 5:
                    break
            if len(paths) >= 5:
                break

    sub_ids = {src_u, dst_u}
    for p in paths:
        for step in p:
            sub_ids.add(e2i[step["s"]])
            sub_ids.add(e2i[step["t"]])
    type_map = {u: "路径节点" for u in sub_ids}
    type_map[src_u] = "起点"
    type_map[dst_u] = "终点"
    custom_types = (["起点", "终点", "路径节点"],
                    [{"name": "起点", "color": "#111827"}, {"name": "终点", "color": "#b45309"}, {"name": "路径节点", "color": "#1d4ed8"}])
    g = _pack_lp_subgraph(
        index, sub_ids, type_map, src_u,
        f"最短推理路径：<b>{html.escape(names[src_u])}</b> → <b>{html.escape(names[dst_u])}</b>（{found_len} 跳，展示 {len(paths)} 条）",
        custom_types=custom_types,
    )
    return {"found": True, "length": found_len, "paths": paths, "graph": g}


def build_ea_subgraph_from_index(index, seed_id, side="A", max_side=18):
    a2b, b2a = index["a2b"], index["b2a"]
    max_side = max(8, min(45, int(max_side or 18)))

    if side == "B":
        sb = index["e2i2"].get(seed_id)
        if sb is None:
            raise AnalyzeError(f"右图实体不存在：{seed_id}")
        sa = int(b2a[sb])
        if sa < 0:
            for k in range(int(index["out2_ptr"][sb]), int(index["out2_ptr"][sb + 1])):
                o = int(index["out2_dst"][k])
                if int(b2a[o]) >= 0:
                    sa = int(b2a[o]); break
        if sa < 0:
            for k in range(int(index["in2_ptr"][sb]), int(index["in2_ptr"][sb + 1])):
                o = int(index["in2_dst"][k])
                if int(b2a[o]) >= 0:
                    sa = int(b2a[o]); break
        if sa < 0:
            sa = int(index["ent1_by_deg"][0])
    else:
        sa = index["e2i1"].get(seed_id)
        if sa is None:
            raise AnalyzeError(f"左图实体不存在：{seed_id}")
        sb = int(a2b[sa])
        if sb < 0:
            for k in range(int(index["out1_ptr"][sa]), int(index["out1_ptr"][sa + 1])):
                o = int(index["out1_dst"][k])
                if int(a2b[o]) >= 0:
                    sb = int(a2b[o]); break
        if sb < 0:
            for k in range(int(index["in1_ptr"][sa]), int(index["in1_ptr"][sa + 1])):
                o = int(index["in1_dst"][k])
                if int(a2b[o]) >= 0:
                    sb = int(a2b[o]); break
        if sb < 0:
            sb = int(index["ent2_by_deg"][0])

    return _build_ea_subgraph_csr(
        sa, sb, max_side,
        index["out1_ptr"], index["out1_dst"], index["out1_rel"],
        index["in1_ptr"], index["in1_dst"], index["in1_rel"], index["d1"],
        index["out2_ptr"], index["out2_dst"], index["out2_rel"],
        index["in2_ptr"], index["in2_dst"], index["in2_rel"], index["d2"],
        a2b, b2a, index["pair_split_a"],
        index["i2e1"], index["left_names"], index["i2e2"], index["right_names"],
        index["rel_disp1"], index["rel_disp2"],
        index["trans_by_u"], index["attrs_a"], index["attrs_b"],
        "动态双图子图", index["n_align_total"],
    )


# ------------------------------------------------------------------
# 体检报告导出（Markdown / LaTeX / JSON）与一键数据清洗导出
# ------------------------------------------------------------------
def _tex_esc(s):
    s = str(s or "")
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"),
                 ("#", r"\#"), ("_", r"\_"), ("{", r"\{"), ("}", r"\}")):
        s = s.replace(a, b)
    return s


def format_dataset_report(payload, fmt="md"):
    """将分析结果格式化为 Markdown / LaTeX 论文统计表 / 结构化 JSON。"""
    fmt = (fmt or "md").lower()
    task = payload.get("task", "lp")
    base = payload["base"]
    m = base["meta"]
    ds = m.get("dataset") or "KG-Dataset"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", ds).strip("-") or "kg-dataset"

    if fmt == "json":
        summary = {k: base[k] for k in base if k not in ("graph", "deg_scatter")}
        return {"format": "json", "filename": f"{slug}-report.json",
                "text": json.dumps(summary, ensure_ascii=False, indent=2)}

    if task == "lp":
        t = m["triples"]
        tot = t["train"] + t["valid"] + t["test"]
        chk = base.get("checks", {})
        comp = base.get("components", {})
        diag = base.get("diagnostics", {})
        lk = diag.get("leakage", {})
        pats = {c["key"]: c for c in diag.get("patterns", {}).get("counts", [])}
        cards = {c["type"]: c["rels"] for c in base.get("relations", {}).get("cardinality", [])}

        if fmt == "latex":
            tex = "\n".join([
                r"\begin{table}[t]",
                r"\centering",
                r"\small",
                f"\\caption{{Dataset statistics and structural diagnostics of {_tex_esc(ds)}.}}",
                r"\begin{tabular}{lr}",
                r"\toprule",
                r"Metric & Value \\",
                r"\midrule",
                f"Entities ($|\\mathcal{{E}}|$) & {m['entities']:,} \\\\",
                f"Relations ($|\\mathcal{{R}}|$) & {m['relations']:,} \\\\",
                f"Train / Valid / Test Triples & {t['train']:,} / {t['valid']:,} / {t['test']:,} \\\\",
                f"Total Triples & {tot:,} \\\\",
                f"Avg. / Median / Max Degree & {m['avg_degree']:.2f} / {m['median_degree']:,} / {m['max_degree']:,} \\\\",
                f"Connected Components (Largest) & {comp.get('count', 1):,} ({comp.get('largest_pct', 100.0)}\\%) \\\\",
                f"Cardinality (1-1 / 1-N / N-1 / N-N) & {cards.get('1-1', 0)} / {cards.get('1-N', 0)} / {cards.get('N-1', 0)} / {cards.get('N-N', 0)} \\\\",
                f"Duplicates / Self-loops / Deg-1 Ents & {chk.get('dup_cross_split', 0):,} / {chk.get('self_loops', 0):,} / {chk.get('deg1_entities', 0):,} \\\\",
                f"Symmetric / Inverse-pair Triples & {pats.get('sym', {}).get('pct', 0.0)}\\% / {pats.get('inv', {}).get('pct', 0.0)}\\% \\\\",
                (f"Test Pair Leakage (Rev / Same / Any) & {lk.get('rev_pct', 0.0)}\\% / {lk.get('same_pct', 0.0)}\\% / {lk.get('either_pct', 0.0)}\\% \\\\"
                 if lk.get("available") else r"Test Pair Leakage & N/A \\"),
                r"\bottomrule",
                r"\end{tabular}",
                r"\end{table}",
            ])
            return {"format": "latex", "filename": f"{slug}-stats.tex", "text": tex}

        md_lines = [
            f"# {ds} · 知识图谱数据集体检报告",
            "",
            "## 1. 基础规模",
            "| 指标 | 数值 |",
            "|---|---:|",
            f"| 实体数 | {m['entities']:,} |",
            f"| 关系数 | {m['relations']:,} |",
            f"| 三元组数（Train / Valid / Test） | {tot:,}（{t['train']:,} / {t['valid']:,} / {t['test']:,}） |",
            f"| 无向度（均值 / 中位数 / 最大） | {m['avg_degree']:.2f} / {m['median_degree']:,} / {m['max_degree']:,}（{m['max_degree_ent']}） |",
            f"| 连通分量 | {comp.get('count', 1):,} 个（最大分量占比 {comp.get('largest_pct', 100.0)}%） |",
            "",
            "## 2. 质量与泄漏诊断",
            f"- 重复三元组：**{chk.get('dup_cross_split', 0):,}** 条",
            f"- 自环三元组（h = t）：**{chk.get('self_loops', 0):,}** 条",
            f"- 度数为 1 的悬挂实体：**{chk.get('deg1_entities', 0):,}** 个",
            f"- Test 冷启动实体：**{chk.get('test_unseen_entities', 0):,}** 个（涉及 {chk.get('test_unseen_triples', 0):,} 条三元组）",
        ]
        if lk.get("available"):
            md_lines.append(
                f"- Test 实体对泄漏：逆向 (t, h) **{lk['rev_pct']}%**，同向 (h, t) **{lk['same_pct']}%**，合计 **{lk['either_pct']}%**"
            )
        md_lines += [
            "",
            "## 3. 关系基数与语义模式",
            f"- 基数分布：1-1 = {cards.get('1-1', 0)}，1-N = {cards.get('1-N', 0)}，N-1 = {cards.get('N-1', 0)}，N-N = {cards.get('N-N', 0)}",
            f"- 语义模式占比：反对称 {pats.get('anti', {}).get('pct', 0)}% · 成对逆关系 {pats.get('inv', {}).get('pct', 0)}% · 对称 {pats.get('sym', {}).get('pct', 0)}% · 混合 {pats.get('mixed', {}).get('pct', 0)}%",
            f"- 建模建议：{diag.get('patterns', {}).get('tip', '')}",
        ]
        return {"format": "md", "filename": f"{slug}-report.md", "text": "\n".join(md_lines) + "\n"}

    # EA report
    ps = m["pair_splits"]
    ns = base.get("name_sim", {}).get("stats", {})
    ss = base.get("struct_sim", {}).get("stats", {})
    if fmt == "latex":
        tex = "\n".join([
            r"\begin{table}[t]",
            r"\centering",
            r"\small",
            f"\\caption{{Entity alignment statistics of {_tex_esc(ds)}.}}",
            r"\begin{tabular}{lrr}",
            r"\toprule",
            r"Metric & KG$_1$ & KG$_2$ \\",
            r"\midrule",
            f"Entities & {m['entities'][0]:,} & {m['entities'][1]:,} \\\\",
            f"Relations & {m['relations'][0]:,} & {m['relations'][1]:,} \\\\",
            f"Rel. Triples & {m['rel_triples'][0]:,} & {m['rel_triples'][1]:,} \\\\",
            f"Avg. / Median Degree & {m['avg_degree'][0]:.2f} / {m['median_degree'][0]} & {m['avg_degree'][1]:.2f} / {m['median_degree'][1]} \\\\",
            f"Aligned Coverage & {m['align_cov'][0]}\\% & {m['align_cov'][1]}\\% \\\\",
            r"\midrule",
            f"Alignment Pairs (Train/Valid/Test) & \\multicolumn{{2}}{{r}}{{{m['align_total']:,} ({ps['train']:,}/{ps['valid']:,}/{ps['test']:,})}} \\\\",
            f"Name Exact Match / $\\ge 0.5$ & \\multicolumn{{2}}{{r}}{{{ns.get('exact', 0)}\\% / {ns.get('ge50', 0)}\\%}} \\\\",
            f"1-Hop Struct. Jaccard (Med. / Zero) & \\multicolumn{{2}}{{r}}{{{ss.get('median', 0)} / {ss.get('zero_pct', 0)}\\%}} \\\\",
            r"\bottomrule",
            r"\end{tabular}",
            r"\end{table}",
        ])
        return {"format": "latex", "filename": f"{slug}-ea-stats.tex", "text": tex}

    md_lines = [
        f"# {ds} · 实体对齐数据集体检报告",
        "",
        "| 指标 | 左图 (KG1) | 右图 (KG2) |",
        "|---|---:|---:|",
        f"| 实体数 | {m['entities'][0]:,} | {m['entities'][1]:,} |",
        f"| 关系数 | {m['relations'][0]:,} | {m['relations'][1]:,} |",
        f"| 关系三元组 | {m['rel_triples'][0]:,} | {m['rel_triples'][1]:,} |",
        f"| 平均度 / 中位数 | {m['avg_degree'][0]:.2f} / {m['median_degree'][0]} | {m['avg_degree'][1]:.2f} / {m['median_degree'][1]} |",
        f"| 对齐覆盖率 | {m['align_cov'][0]}% | {m['align_cov'][1]}% |",
        "",
        f"- 对齐对总数：**{m['align_total']:,}**（Train {ps['train']:,} / Valid {ps['valid']:,} / Test {ps['test']:,}）",
        f"- 名称相似度（name bias）：完全一致 **{ns.get('exact', 0)}%**，Jaccard ≥ 0.5 占 **{ns.get('ge50', 0)}%**",
        f"- 1 跳结构同构度：中位数 **{ss.get('median', 0)}**，0 共同已对齐邻居占 **{ss.get('zero_pct', 0)}%**",
    ]
    return {"format": "md", "filename": f"{slug}-ea-report.md", "text": "\n".join(md_lines) + "\n"}


def _void_view_hrt(hrt):
    c = np.ascontiguousarray(hrt, dtype=np.int32)
    return c.view(np.dtype((np.void, 12))).ravel()


def _exclude_triples(arr, ref_sorted_void):
    if len(arr) == 0 or len(ref_sorted_void) == 0:
        return arr
    v = _void_view_hrt(arr)
    pos = np.searchsorted(ref_sorted_void, v)
    valid = pos < len(ref_sorted_void)
    hit = np.zeros(len(arr), dtype=bool)
    if valid.any():
        hit[valid] = ref_sorted_void[pos[valid]] == v[valid]
    return arr[~hit]


def clean_lp_dataset(index, options=None, dataset_name="kg-dataset", dry_run=False):
    """基于紧凑 CSR / int32 数组做向量化数据清洗，支持预览计数（dry_run）或直接打包清洗后 ZIP。"""
    if not index or index.get("task") != "lp":
        raise AnalyzeError("一键清洗目前仅支持链路预测数据集。")
    opts = options or {}
    do_dedup = bool(opts.get("dedup", True))
    do_no_sl = bool(opts.get("remove_self_loops", True))
    do_no_leak = bool(opts.get("remove_rev_leakage", False))
    do_no_unseen = bool(opts.get("remove_unseen_eval", False))
    do_auto_split = bool(opts.get("auto_split", False))

    i2e, i2r = index["i2e"], index["i2r"]
    NE = len(i2e)
    out_ptr, out_dst, out_rel = index["out_ptr"], index["out_dst"], index["out_rel"]
    if len(out_dst) > 0:
        tr_h = np.repeat(np.arange(NE, dtype=np.int32), np.diff(out_ptr))
        TR = np.column_stack([tr_h, out_rel, out_dst]).astype(np.int32, copy=False)
    else:
        TR = np.empty((0, 3), dtype=np.int32)
    VA = index.get("va_hrt")
    TE = index.get("te_hrt")
    VA = VA.copy() if (VA is not None and len(VA)) else np.empty((0, 3), dtype=np.int32)
    TE = TE.copy() if (TE is not None and len(TE)) else np.empty((0, 3), dtype=np.int32)

    before = {"train": len(TR), "valid": len(VA), "test": len(TE), "total": len(TR) + len(VA) + len(TE)}
    stats = {"self_loops_removed": 0, "dups_removed": 0, "leakage_removed": 0, "unseen_removed": 0}

    # 若要求自动重新划分（或原数据无 valid/test）
    if do_auto_split:
        chunks = [a for a in (TR, VA, TE) if len(a)]
        comb = np.vstack(chunks) if chunks else np.empty((0, 3), dtype=np.int32)
        if do_no_sl and len(comb):
            m = comb[:, 0] != comb[:, 2]
            stats["self_loops_removed"] += int((~m).sum())
            comb = comb[m]
        if do_dedup and len(comb):
            n0 = len(comb)
            comb = unique_triples(comb)
            stats["dups_removed"] += n0 - len(comb)
        rng = np.random.default_rng(42)
        perm = rng.permutation(len(comb))
        comb = comb[perm]
        n_tot = len(comb)
        n_va = max(1, int(n_tot * 0.1)) if n_tot >= 10 else 0
        n_te = max(1, int(n_tot * 0.1)) if n_tot >= 10 else 0
        n_tr = n_tot - n_va - n_te
        TR, VA, TE = comb[:n_tr], comb[n_tr:n_tr + n_va], comb[n_tr + n_va:]
    else:
        if do_no_sl:
            for name_k, arr in (("TR", TR), ("VA", VA), ("TE", TE)):
                if len(arr):
                    m = arr[:, 0] != arr[:, 2]
                    stats["self_loops_removed"] += int((~m).sum())
                    if name_k == "TR": TR = arr[m]
                    elif name_k == "VA": VA = arr[m]
                    else: TE = arr[m]
        if do_dedup:
            n0 = len(TR) + len(VA) + len(TE)
            TR = unique_triples(TR) if len(TR) else TR
            tr_v = np.unique(_void_view_hrt(TR)) if len(TR) else np.empty(0, dtype=np.dtype((np.void, 12)))
            if len(VA):
                VA = unique_triples(VA)
                VA = _exclude_triples(VA, tr_v)
            trva_v = np.unique(np.concatenate([tr_v, _void_view_hrt(VA)])) if len(VA) else tr_v
            if len(TE):
                TE = unique_triples(TE)
                TE = _exclude_triples(TE, trva_v)
            stats["dups_removed"] += n0 - (len(TR) + len(VA) + len(TE))

    # 移除 valid/test 中两端实体已在 train 出现过（逆向 (t,h) 或同向 (h,t)）的泄漏边
    if do_no_leak and len(TR) > 0:
        ne64 = np.int64(max(1, NE))
        tr_pk = np.unique(TR[:, 0].astype(np.int64) * ne64 + TR[:, 2].astype(np.int64))
        for name_k, arr in (("VA", VA), ("TE", TE)):
            if len(arr) == 0:
                continue
            fwd = arr[:, 0].astype(np.int64) * ne64 + arr[:, 2].astype(np.int64)
            rev = arr[:, 2].astype(np.int64) * ne64 + arr[:, 0].astype(np.int64)
            p1 = np.searchsorted(tr_pk, fwd)
            p2 = np.searchsorted(tr_pk, rev)
            m1 = (p1 < len(tr_pk)) & (tr_pk[np.minimum(p1, len(tr_pk) - 1)] == fwd)
            m2 = (p2 < len(tr_pk)) & (tr_pk[np.minimum(p2, len(tr_pk) - 1)] == rev)
            keep = ~(m1 | m2)
            stats["leakage_removed"] += int((~keep).sum())
            if name_k == "VA": VA = arr[keep]
            else: TE = arr[keep]

    # 移除 valid/test 中包含 train 未见实体或关系的冷启动三元组
    if do_no_unseen and len(TR) > 0:
        tr_e = np.zeros(NE, dtype=bool)
        tr_e[TR[:, 0]] = True
        tr_e[TR[:, 2]] = True
        tr_r = np.zeros(max(1, len(i2r)), dtype=bool)
        tr_r[TR[:, 1]] = True
        for name_k, arr in (("VA", VA), ("TE", TE)):
            if len(arr) == 0:
                continue
            keep = tr_e[arr[:, 0]] & tr_e[arr[:, 2]] & tr_r[arr[:, 1]]
            stats["unseen_removed"] += int((~keep).sum())
            if name_k == "VA": VA = arr[keep]
            else: TE = arr[keep]

    after = {"train": len(TR), "valid": len(VA), "test": len(TE), "total": len(TR) + len(VA) + len(TE)}
    summary = {"before": before, "after": after, "removed": stats, "total_removed": before["total"] - after["total"]}
    if dry_run:
        return summary

    def _encode_split(arr):
        if len(arr) == 0:
            return b""
        chunks = []
        for h_i, r_i, t_i in arr.tolist():
            chunks.append(f"{i2e[h_i]}\t{i2r[r_i]}\t{i2e[t_i]}\n")
        return "".join(chunks).encode("utf-8")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("train.txt", _encode_split(TR))
        if len(VA) > 0 or before["valid"] > 0 or do_auto_split:
            zf.writestr("valid.txt", _encode_split(VA))
        if len(TE) > 0 or before["test"] > 0 or do_auto_split:
            zf.writestr("test.txt", _encode_split(TE))
        report_txt = (
            f"Dataset: {dataset_name}\n"
            f"Before: train={before['train']:,}, valid={before['valid']:,}, test={before['test']:,}, total={before['total']:,}\n"
            f"After:  train={after['train']:,}, valid={after['valid']:,}, test={after['test']:,}, total={after['total']:,}\n"
            f"Removed self-loops: {stats['self_loops_removed']:,}\n"
            f"Removed duplicates (incl. cross-split): {stats['dups_removed']:,}\n"
            f"Removed eval leakage pairs: {stats['leakage_removed']:,}\n"
            f"Removed unseen entity/relation eval triples: {stats['unseen_removed']:,}\n"
            f"Auto-split 80/10/10: {do_auto_split}\n"
        )
        zf.writestr("clean_report.txt", report_txt.encode("utf-8"))
    return summary, zbuf.getvalue()


# ------------------------------------------------------------------
# 自定义实体嵌入加载、模型预测错误分析与经典基准横向对比
# ------------------------------------------------------------------
def _load_user_embeddings(emb_specs, e2i):
    """解析用户上传的实体嵌入（.npz 含 E+ents 或 .tsv 每行 id + 浮点向量）。"""
    out = {}
    dim = 0
    for s in emb_specs:
        name = (s.get("name") or "").lower()
        if name.endswith(".npz") and (s.get("path") or s.get("bytes")):
            try:
                src = s["path"] if s.get("path") else io.BytesIO(s["bytes"])
                z = np.load(src, allow_pickle=False)
                E_key = "E" if "E" in z else ("ent_embeddings" if "ent_embeddings" in z else None)
                id_key = "ents" if "ents" in z else ("entities" if "entities" in z else None)
                if E_key and id_key:
                    E = np.asarray(z[E_key], dtype=np.float32)
                    ents_arr = z[id_key]
                    dim = int(E.shape[1]) if E.ndim == 2 else 0
                    if dim >= 2:
                        for i, eid in enumerate(ents_arr.tolist()):
                            u = e2i.get(str(eid))
                            if u is not None:
                                out[u] = E[i]
            except Exception:
                continue
        else:
            sep = s.get("sep") or "\t"
            skip_h = bool(s.get("header"))
            with _open_text_iter(s) as fh:
                for raw in fh:
                    l = raw.rstrip("\r\n").strip()
                    if not l or l[0] == "#":
                        continue
                    if skip_h:
                        skip_h = False
                        continue
                    parts = l.split("\t") if "\t" in l else l.split()
                    if len(parts) < 3:
                        continue
                    u = e2i.get(parts[0].strip())
                    if u is None:
                        continue
                    try:
                        vec = np.array([float(x) for x in parts[1:]], dtype=np.float32)
                    except ValueError:
                        continue
                    if dim == 0:
                        dim = len(vec)
                    if len(vec) == dim:
                        out[u] = vec
    return out, dim


def _analyze_lp_preds(pred_specs, e2i, names_list, deg_arr):
    """解析模型预测结果（h, r, t, rank[, pred_t]），输出按关系/按度数分桶的 MRR 与典型错误样本。"""
    ranks = []
    by_rel = collections.defaultdict(list)
    by_deg = {"冷启动 (度≤2)": [], "长尾 (3–10)": [], "中频 (11–50)": [], "枢纽 (>50)": []}
    hard_cases = []
    for s in pred_specs:
        sep = s.get("sep") or "\t"
        skip_h = bool(s.get("header"))
        with _open_text_iter(s) as fh:
            for raw in fh:
                l = raw.rstrip("\r\n")
                st = l.strip()
                if not st or st[0] == "#":
                    continue
                if skip_h:
                    skip_h = False
                    continue
                parts = split_fields(l, sep)
                if len(parts) < 4:
                    continue
                h_s, r_s, t_s = parts[0], parts[1], parts[2]
                try:
                    rk = int(float(parts[3]))
                except ValueError:
                    continue
                if rk < 1:
                    continue
                pred_s = parts[4] if len(parts) >= 5 else ""
                ranks.append(rk)
                by_rel[r_s].append(rk)
                uh = e2i.get(h_s)
                ut = e2i.get(t_s)
                up = e2i.get(pred_s) if pred_s else None
                dh = int(deg_arr[uh]) if uh is not None else 0
                dt = int(deg_arr[ut]) if ut is not None else 0
                md = min(dh, dt)
                bk = "冷启动 (度≤2)" if md <= 2 else ("长尾 (3–10)" if md <= 10 else ("中频 (11–50)" if md <= 50 else "枢纽 (>50)"))
                by_deg[bk].append(rk)
                if rk > 10:
                    hard_cases.append((
                        rk, h_s, names_list[uh] if uh is not None else h_s,
                        r_s, _short_rel(r_s),
                        t_s, names_list[ut] if ut is not None else t_s,
                        pred_s, names_list[up] if up is not None else pred_s,
                        dh, dt,
                    ))
    if not ranks:
        return {"available": False}
    r_arr = np.array(ranks, dtype=np.float64)
    overall = {
        "n": len(ranks),
        "mrr": round(float((1.0 / r_arr).mean()), 4),
        "h1": round(100.0 * float((r_arr <= 1).mean()), 1),
        "h3": round(100.0 * float((r_arr <= 3).mean()), 1),
        "h10": round(100.0 * float((r_arr <= 10).mean()), 1),
        "mr": round(float(r_arr.mean()), 1),
    }
    deg_buckets = []
    for bk, lst in by_deg.items():
        if not lst:
            deg_buckets.append({"bucket": bk, "n": 0, "mrr": 0.0, "h10": 0.0})
            continue
        a = np.array(lst, dtype=np.float64)
        deg_buckets.append({"bucket": bk, "n": len(lst), "mrr": round(float((1.0 / a).mean()), 4),
                            "h10": round(100.0 * float((a <= 10).mean()), 1)})
    rel_rows = []
    for r_s, lst in by_rel.items():
        if len(lst) < 2 and len(by_rel) > 10:
            continue
        a = np.array(lst, dtype=np.float64)
        rel_rows.append({"rel": r_s, "gloss": _short_rel(r_s), "n": len(lst),
                         "mrr": round(float((1.0 / a).mean()), 4),
                         "h1": round(100.0 * float((a <= 1).mean()), 1),
                         "h10": round(100.0 * float((a <= 10).mean()), 1)})
    rel_rows.sort(key=lambda x: (x["mrr"], -x["n"]))
    hard_cases.sort(key=lambda x: -x[0])
    return {
        "available": True,
        "overall": overall,
        "by_degree": deg_buckets,
        "worst_rels": rel_rows[:10],
        "hard_cases": [
            {"rank": x[0], "h": x[1], "h_name": x[2], "r": x[3], "r_gloss": x[4],
             "t": x[5], "t_name": x[6], "pred": x[7], "pred_name": x[8], "dh": x[9], "dt": x[10]}
            for x in hard_cases[:15]
        ],
    }


_FALLBACK_BENCHMARKS = {
    "lp": [
        {"dataset": "FB15k-237", "entities": 14541, "relations": 237, "triples": 310116, "avg_degree": 42.65, "rev_leak": 0.0, "sym_pct": 14.3, "models": "RotatE / TuckER / NBFNet"},
        {"dataset": "FB15k", "entities": 14951, "relations": 1345, "triples": 592213, "avg_degree": 79.22, "rev_leak": 81.9, "sym_pct": 8.8, "models": "含强逆向泄漏，推荐改用 FB15k-237"},
        {"dataset": "WN18RR", "entities": 40943, "relations": 11, "triples": 93003, "avg_degree": 4.54, "rev_leak": 0.0, "sym_pct": 35.1, "models": "RotatE / ComplEx / 层次双曲模型"},
        {"dataset": "WN18", "entities": 40943, "relations": 18, "triples": 151442, "avg_degree": 7.40, "rev_leak": 93.9, "sym_pct": 2.9, "models": "含极高逆向泄漏，推荐改用 WN18RR"},
        {"dataset": "YAGO3-10", "entities": 123183, "relations": 37, "triples": 1089040, "avg_degree": 17.68, "rev_leak": 0.1, "sym_pct": 0.3, "models": "RotatE / ComplEx / 大规模采样方法"},
    ],
    "ea": [
        {"dataset": "DBP15K (ZH-EN)", "entities": [19388, 19572], "triples": [70414, 95142], "pairs": 15000, "avg_degree": [7.26, 9.72], "name_exact": 29.7, "struct_med": 0.400},
        {"dataset": "DBP15K (JA-EN)", "entities": [19814, 19780], "triples": [77214, 93484], "pairs": 15000, "avg_degree": [7.79, 9.45], "name_exact": 28.0, "struct_med": 0.429},
        {"dataset": "DBP15K (FR-EN)", "entities": [19661, 19993], "triples": [105998, 115722], "pairs": 15000, "avg_degree": [10.78, 11.58], "name_exact": 43.6, "struct_med": 0.500},
    ],
}


def get_benchmark_profiles():
    """读取本仓库经典基准数据集画像（优先读 out/*/base.json，缺失时回退内置准确摘要）。"""
    out_dir = os.path.join(ROOT, "out")
    lp_list = []
    for ds, models in [
        ("FB15k-237", "RotatE / TuckER / NBFNet"),
        ("FB15k", "含强逆向泄漏，推荐改用 FB15k-237"),
        ("WN18RR", "RotatE / ComplEx / 层次双曲模型"),
        ("WN18", "含极高逆向泄漏，推荐改用 WN18RR"),
        ("YAGO3-10", "RotatE / ComplEx / 大规模采样方法"),
    ]:
        p = os.path.join(out_dir, ds, "base.json")
        if os.path.isfile(p):
            try:
                b = json.load(open(p, encoding="utf-8"))
                m = b["meta"]
                pats = {c["key"]: c["pct"] for c in b.get("diagnostics", {}).get("patterns", {}).get("counts", [])}
                lp_list.append({
                    "dataset": ds, "entities": m["entities"], "relations": m["relations"],
                    "triples": sum(m["triples"].values()), "avg_degree": m["avg_degree"],
                    "rev_leak": b.get("diagnostics", {}).get("leakage", {}).get("rev_pct", 0.0),
                    "sym_pct": pats.get("sym", 0.0), "models": models,
                })
                continue
            except Exception:
                pass
    ea_list = []
    for key, lbl in [("EA_ZH_EN", "DBP15K (ZH-EN)"), ("EA_JA_EN", "DBP15K (JA-EN)"), ("EA_FR_EN", "DBP15K (FR-EN)")]:
        p = os.path.join(out_dir, key, "base.json")
        if os.path.isfile(p):
            try:
                b = json.load(open(p, encoding="utf-8"))
                m = b["meta"]
                ea_list.append({
                    "dataset": lbl, "entities": m["entities"], "triples": m["rel_triples"],
                    "pairs": m["align_total"], "avg_degree": m["avg_degree"],
                    "name_exact": b.get("name_sim", {}).get("stats", {}).get("exact", 0.0),
                    "struct_med": b.get("struct_sim", {}).get("stats", {}).get("median", 0.0),
                })
            except Exception:
                pass
    return {
        "lp": lp_list if len(lp_list) == 5 else _FALLBACK_BENCHMARKS["lp"],
        "ea": ea_list if len(ea_list) == 3 else _FALLBACK_BENCHMARKS["ea"],
    }


# ---- 内置示例（直接流式读取仓库 data/ 下的公开数据集） ----


def example_payload(name):
    """返回可直接用于 analyze 的 (files, mapping, task, dataset_name)。"""
    data_dir = os.path.join(ROOT, "data")
    files, mapping = [], {}
    if name == "fb15k237":
        d = os.path.join(data_dir, "FB15k-237")
        for sp in ("train", "valid", "test"):
            p = os.path.join(d, f"{sp}.txt")
            if os.path.exists(p):
                files.append({"name": f"{sp}.txt", "path": p})
                mapping[f"{sp}.txt"] = "lp_" + sp
        nm = os.path.join(data_dir, "FB15k_mid2name.txt")
        if os.path.exists(nm):
            files.append({"name": "names.tsv", "path": nm})
            mapping["names.tsv"] = "names"
        return files, mapping, "lp", "FB15k-237（示例）"
    if name == "dbp15k_zh":
        d = os.path.join(data_dir, "DBP15K_ZH_EN", "src")
        t = os.path.join(data_dir, "DBP15K_ZH_EN", "tgt")
        pr = os.path.join(data_dir, "DBP15K_ZH_EN", "pairs")
        for fn, role, base_dir in [
            ("ent_ids_1", "ea_ent_left", d), ("ent_ids_2", "ea_ent_right", t),
            ("rel_ids_1", "ea_rel_left", d), ("rel_ids_2", "ea_rel_right", t),
            ("triples_1", "ea_left", d), ("triples_2", "ea_right", t),
            ("train_links", "ea_links_train", pr), ("valid_links", "ea_links_valid", pr), ("test_links", "ea_links_test", pr),
            ("translated_name.json", "ea_trans_left", d),
        ]:
            p = os.path.join(base_dir, fn)
            if os.path.exists(p):
                files.append({"name": fn, "path": p})
                mapping[fn] = role
        return files, mapping, "ea", "DBP15K（ZH-EN 示例）"
    raise AnalyzeError(f"未知示例：{name}")


if __name__ == "__main__":
    import sys, time
    ex = sys.argv[1] if len(sys.argv) > 1 else "fb15k237"
    t0 = time.time()
    fs, mp, tk, nm = example_payload(ex)
    ins = inspect_files(fs)
    print("inspect task", ins["task"], "problems", ins["problems"])
    for f in ins["files"]:
        print(" ", f["name"], f["sep"], f["cols"], f["header"], f["role"], "->", f["role_label"])
    res = analyze(fs, mp, tk, nm)
    print("analyzed in", round(time.time() - t0, 1), "s", "task", res.get("task"))
    b = res["base"]
    print("keys", list(b.keys()))
    print("meta entities", b["meta"]["entities"], "pairs" if tk == "ea" else "")
    if tk == "lp":
        print("scatter pts", len(res["scatter"]["points"]), "graph", len(b["graph"]["nodes"]), len(b["graph"]["links"]))
    else:
        print("graph", len(b["graph"]["nodes"]), len(b["graph"]["links"]), "align", len(b["graph"]["align"]))
        print("name_sim", b["name_sim"]["stats"], b["name_sim"]["available"])
