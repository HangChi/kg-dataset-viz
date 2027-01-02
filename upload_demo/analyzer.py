#!/usr/bin/env python3
"""上传数据集分析：嗅探格式 -> 统一模型 -> 统计 / 社区 / 结构投影 / 双图子图。

供 server.py 调用：
  inspect_files(files)            -> 文件角色猜测 + 预览
  analyze(files, mapping, task)   -> 与现有页面模板兼容的结果 JSON
"""
import os, re, io, csv, html, json, math, base64, zipfile, random, collections, urllib.parse, unicodedata

import numpy as np
import networkx as nx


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

HEAD_WORDS = {
    "h", "head", "subject", "subj", "source", "src", "s", "entity", "from", "e1", "entity1", "node1", "u",
    "r", "rel", "relation", "predicate", "p", "edge", "label", "verb",
    "t", "tail", "object", "obj", "target", "dst", "o", "to", "e2", "entity2", "node2", "v",
    "left", "right", "id1", "id2", "l", "a", "b", "id", "name",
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
# 展开上传内容（含 zip）
# ------------------------------------------------------------------
MAX_TEXT_BYTES = 120 * 1024 * 1024  # 解压 / 文本总量上限


def expand_files(files):
    """files: [{name, text? | b64?}] -> [{name, text}]，zip 会被解开。"""
    out = []
    total = 0
    for f in files or []:
        name = (f.get("name") or "unnamed").replace("\\", "/")
        if name.lower().endswith(".zip") and f.get("b64"):
            try:
                raw = base64.b64decode(f["b64"])
                zf = zipfile.ZipFile(io.BytesIO(raw))
            except Exception as e:
                raise AnalyzeError(f"无法解压 {name}：{e}")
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
                    raise AnalyzeError(f"压缩包里内容总量超过 {MAX_TEXT_BYTES // 1024 // 1024}MB，demo 暂不支持。")
                out.append({"name": info.filename, "text": data.decode("utf-8-sig", "ignore")})
        else:
            text = f.get("text")
            if text is None:
                continue
            text = text.lstrip("\ufeff")
            total += len(text.encode("utf-8", "ignore"))
            if total > MAX_TEXT_BYTES:
                raise AnalyzeError(f"文件内容总量超过 {MAX_TEXT_BYTES // 1024 // 1024}MB，demo 暂不支持。")
            out.append({"name": name, "text": text})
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


def detect_layout(text):
    """返回 {sep, sep_name, header, order, cols, n_lines}"""
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")][:120]
    if not lines:
        return {"sep": "\t", "sep_name": "tab", "header": False, "order": None, "cols": 0, "n_lines": 0}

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

    # 表头识别
    first = [p.strip().lower() for p in split_fields(lines[0], sep)]
    header = False
    order = None
    if len(first) == mode and mode >= 2:
        # 至少两个字段是已知列名，且整行不全是纯数字
        hits = sum(1 for p in first if p in HEAD_WORDS)
        numeric = sum(1 for p in first if re.fullmatch(r"-?\d+(\.\d+)?", p))
        if hits >= 2 and numeric == 0:
            header = True
            if mode == 3:
                ih = next((i for i, p in enumerate(first) if p in {"h", "head", "subject", "subj", "source", "src", "s", "entity", "from", "e1", "entity1", "u"}), None)
                ir = next((i for i, p in enumerate(first) if p in {"r", "rel", "relation", "predicate", "p", "edge", "label", "verb"}), None)
                it = next((i for i, p in enumerate(first) if p in {"t", "tail", "object", "obj", "target", "dst", "o", "to", "e2", "entity2", "v"}), None)
                if ih is not None and ir is not None and it is not None and len({ih, ir, it}) == 3:
                    order = [ih, ir, it]
            elif mode == 2:
                # 若列名是「target, source」这种反向的，交换
                if first[0] in {"target", "right", "dst", "tgt", "id2", "e2", "b"} and first[1] in {"source", "left", "src", "id1", "e1", "a"}:
                    order = [1, 0]
    return {"sep": sep, "sep_name": label, "header": header, "order": order, "cols": mode, "n_lines": len(lines)}


# ------------------------------------------------------------------
# inspect：文件识别
# ------------------------------------------------------------------
def _stem(name):
    return os.path.basename(name).lower().rsplit(".", 1)[0]


def _hint_split(stem):
    if re.search(r"(^|[_\-.])valid|(^|[_\-.])dev\b", stem):
        return "valid"
    if "test" in stem:
        return "test"
    if "train" in stem:
        return "train"
    return None


def _kind(stem, cols, full):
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
        layout = detect_layout(f["text"])
        layouts[f["name"]] = layout
        stem, full = _stem(f["name"]), f["name"].lower()
        kind = _kind(stem, layout["cols"], full)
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
            "size": len(f["text"].encode("utf-8", "ignore")),
            "lines": f["text"].count("\n") + 1,
            "sep": layout["sep_name"], "cols": layout["cols"], "header": layout["header"],
            "preview": [ellipsis(l, 160) for l in f["text"].splitlines() if l.strip()][:6],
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
        specs.append({"name": f["name"], "text": f["text"], "role": role,
                      "sep": lay["sep"], "header": lay["header"], "order": lay["order"]})
    return specs


def _specs_from_request(files, mapping):
    expanded = expand_files(files)
    ins, layouts = _inspect_expanded(expanded)
    return _build_specs(expanded, ins, layouts, mapping)


def _sep_from_name(label):
    return {"tab": "\t", "逗号": ",", "分号": ";", "竖线": "|", "空白": "ws"}.get(label, "ws")


def _iter_rows(spec, ncol):
    lines = spec["text"].splitlines()
    if spec.get("header") and lines:
        lines = lines[1:]
    rows, bad = [], 0
    order = spec.get("order")
    sep = spec["sep"]
    for l in lines:
        if not l.strip() or l.lstrip().startswith("#"):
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
def _union_find_components(edges, nodes):
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    cnt = collections.Counter(find(n) for n in nodes)
    return sorted(cnt.values(), reverse=True)


def _ccdf(deg, ents, max_points=400):
    cnt = collections.Counter(deg.get(e, 0) for e in ents)
    mx = max(cnt) if cnt else 0
    tot = len(ents) or 1
    surv = 0
    arr = []
    for k in range(mx, 0, -1):
        surv += cnt.get(k, 0)
        if k <= 40 or k % 10 == 0 or k == mx:
            arr.append({"k": k, "p": round(surv / tot, 6)})
    arr.reverse()
    if len(arr) > max_points:
        step = math.ceil(len(arr) / max_points)
        arr = arr[::step] + ([arr[-1]] if arr[-1] not in arr[::step] else [])
    return arr


def _short_rel(r, maxlen=28):
    seg = re.split(r"[/#:]", r)[-1] or r
    seg = seg.strip("_")
    if len(seg) > maxlen:
        seg = seg[: maxlen - 1] + "…"
    return seg


def _compute_lp_diagnostics(train_t, test_t, all_t, ents_list, rel_gloss_fn, ent_name_fn):
    if test_t:
        tr_pairs = {(h, t) for h, r, t in train_t}
        rev_hit = sum(1 for h, r, t in test_t if (t, h) in tr_pairs)
        same_hit = sum(1 for h, r, t in test_t if (h, t) in tr_pairs)
        either_hit = sum(1 for h, r, t in test_t if (h, t) in tr_pairs or (t, h) in tr_pairs)
        nt = len(test_t)
        leakage = {
            "available": True, "test_n": nt,
            "rev_hit": rev_hit, "rev_pct": round(100 * rev_hit / nt, 1),
            "same_hit": same_hit, "same_pct": round(100 * same_hit / nt, 1),
            "either_hit": either_hit, "either_pct": round(100 * either_hit / nt, 1),
        }
    else:
        leakage = {"available": False, "test_n": 0, "rev_hit": 0, "rev_pct": 0.0, "same_hit": 0, "same_pct": 0.0, "either_hit": 0, "either_pct": 0.0}

    rel_pairs = collections.defaultdict(set)
    rel_tri_n = collections.Counter()
    dir_rels = collections.defaultdict(list)
    for h, r, t in train_t:
        rel_tri_n[r] += 1
        if h != t:
            if (h, t) not in rel_pairs[r]:
                rel_pairs[r].add((h, t))
                dir_rels[(h, t)].append(r)

    sym_rates = {}
    for r, ps in rel_pairs.items():
        if ps:
            sym_rates[r] = sum(1 for h, t in ps if (t, h) in ps) / len(ps)

    inv_co = collections.Counter()
    for (h, t), rs1 in dir_rels.items():
        rs2 = dir_rels.get((t, h))
        if not rs2:
            continue
        for r1 in rs1:
            for r2 in rs2:
                if r1 < r2:
                    inv_co[(r1, r2)] += 1

    in_inv = set()
    inv_pairs_list = []
    for (r1, r2), co in inv_co.items():
        if sym_rates.get(r1, 0.0) >= 0.5 or sym_rates.get(r2, 0.0) >= 0.5:
            continue
        denom = min(len(rel_pairs[r1]), len(rel_pairs[r2]))
        if denom >= 3 and co / denom >= 0.5:
            in_inv.add(r1)
            in_inv.add(r2)
            inv_pairs_list.append((co, round(100 * co / denom, 0), r1, r2))
    inv_pairs_list.sort(key=lambda x: (-x[0], -x[1]))

    pat_rels = collections.Counter()
    pat_tris = collections.Counter()
    sym_examples = []
    for r, ps in rel_pairs.items():
        sr = sym_rates.get(r, 0.0)
        if sr >= 0.5:
            k = "sym"
            sym_examples.append((len(ps), round(100 * sr, 0), r))
        elif r in in_inv:
            k = "inv"
        elif sr < 0.05:
            k = "anti"
        else:
            k = "mixed"
        pat_rels[k] += 1
        pat_tris[k] += rel_tri_n[r]
    sym_examples.sort(key=lambda x: (-x[0], -x[1]))
    tot_tr = sum(pat_tris.values()) or 1
    pat_meta = [
        ("anti", "反对称 / 单向", "#1d4ed8"),
        ("inv", "成对逆关系", "#d97706"),
        ("sym", "对称关系", "#0f766e"),
        ("mixed", "混合 / 弱对称", "#7c3aed"),
    ]
    patterns = {
        "counts": [
            {"key": k, "label": lb, "color": col, "rels": pat_rels[k],
             "triples": pat_tris[k], "pct": round(100 * pat_tris[k] / tot_tr, 1)}
            for k, lb, col in pat_meta
        ],
        "sym_examples": [f"{rel_gloss_fn(r)} ({int(pct)}%)" for _, pct, r in sym_examples[:4]],
        "inv_examples": [f"{rel_gloss_fn(r1)} ↔ {rel_gloss_fn(r2)} ({int(pct)}%)" for _, pct, r1, r2 in inv_pairs_list[:4]],
        "inv_pair_count": len(inv_pairs_list),
    }
    tips = []
    if leakage["available"] and leakage["rev_pct"] >= 20:
        tips.append(f"测试集逆向泄漏高达 {leakage['rev_pct']}%，评测时容易因记住逆边虚高。")
    elif leakage["available"] and leakage["same_pct"] >= 20:
        tips.append(f"测试集同向多关系重对占 {leakage['same_pct']}%，关联关系预测信号强。")
    if pat_tris["sym"] / tot_tr >= 0.08:
        tips.append("对称关系三元组占比较高，TransE 难以表达（宜选 RotatE / ComplEx）。")
    if not tips:
        tips.append("以反对称关系为主且无明显逆向泄漏，适合作为标准链路预测基准。")
    patterns["tip"] = " ".join(tips)

    out_d = collections.Counter()
    in_d = collections.Counter()
    r_heads = collections.defaultdict(set)
    r_tails = collections.defaultdict(set)
    r_cnt = collections.Counter()
    for h, r, t in all_t:
        out_d[h] += 1
        in_d[t] += 1
        r_heads[r].add(h)
        r_tails[r].add(t)
        r_cnt[r] += 1
    ne = len(ents_list) or 1
    only_out = sum(1 for e in ents_list if out_d[e] > 0 and in_d[e] == 0)
    only_in = sum(1 for e in ents_list if in_d[e] > 0 and out_d[e] == 0)
    both_io = ne - only_out - only_in
    max_out_e = max(ents_list, key=lambda e: out_d[e]) if ents_list else ""
    max_in_e = max(ents_list, key=lambda e: in_d[e]) if ents_list else ""
    asym_cands = []
    min_r_n = max(10, len(all_t) // 2000)
    for r, n in r_cnt.items():
        if n < min_r_n and len(r_cnt) > 8:
            continue
        nh, nt_ = len(r_heads[r]), len(r_tails[r])
        ratio = max(nh / max(1, nt_), nt_ / max(1, nh))
        asym_cands.append((ratio, n, r, nh, nt_))
    asym_cands.sort(key=lambda x: (-x[0], -x[1]))
    direction = {
        "only_out": only_out, "only_out_pct": round(100 * only_out / ne, 1),
        "both": both_io, "both_pct": round(100 * both_io / ne, 1),
        "only_in": only_in, "only_in_pct": round(100 * only_in / ne, 1),
        "max_out": {"name": ent_name_fn(max_out_e), "deg": out_d[max_out_e]},
        "max_in": {"name": ent_name_fn(max_in_e), "deg": in_d[max_in_e]},
        "asymmetric_rels": [
            {"gloss": rel_gloss_fn(r), "rel": r, "nh": nh, "nt": nt_, "ratio": round(ratio, 1)}
            for ratio, _, r, nh, nt_ in asym_cands[:6]
        ],
    }
    return {"leakage": leakage, "patterns": patterns, "direction": direction}


class _LP:
    pass


def analyze_lp(specs, dataset_name="上传的数据集"):
    splits = {"train": [], "valid": [], "test": []}
    unlabeled = []
    names = {}
    bad_rows = 0
    seen_roles = []
    for s in specs:
        role = s["role"]
        if role == "names":
            names.update(_load_names(s))
        elif role in ("lp_train", "lp_valid", "lp_test", "lp_triples"):
            seen_roles.append(role)
            rows, nb = _iter_rows(s, 3)
            bad_rows += nb
            rows = [r for r in rows if r[0] and r[1] and r[2]]
            if role == "lp_triples":
                unlabeled.extend(rows)
            else:
                splits[role.split("_")[1]].extend(rows)

    if not (splits["train"] or splits["valid"] or splits["test"] or unlabeled):
        raise AnalyzeError("没有解析到三元组：请确认文件是每行 h、r、t 三列（tab / 逗号 / 空白分隔）。")

    only_unlabeled = False
    if not any(splits.values()):
        splits["train"] = unlabeled
        only_unlabeled = True
    elif unlabeled and not splits["train"]:
        splits["train"] = unlabeled

    train, valid, test = splits["train"], splits["valid"], splits["test"]
    all_triples = train + valid + test
    if not all_triples:
        raise AnalyzeError("三元组为空，无法分析。")

    def ename(e):
        return names.get(e, e)

    deg = collections.Counter()
    for h, r, t in all_triples:
        deg[h] += 1
        deg[t] += 1
    for h, r, t in train:
        deg.setdefault(h, 0)
        deg.setdefault(t, 0)

    ents = sorted(deg.keys())
    rels = sorted({r for h, r, t in all_triples})
    NE, NR = len(ents), len(rels)
    tri_total = len(all_triples)

    # 连通分量（无向）
    edges_und = [(h, t) for h, r, t in all_triples if h != t]
    comp_sizes = _union_find_components(edges_und, ents)

    # 度分布
    arr = _ccdf(deg, ents)
    maxd = max(deg.values())
    max_ent = max(ents, key=lambda e: deg[e])

    # 关系频次
    rel_freq = collections.Counter(r for h, r, t in train)
    rel_freq_all = collections.Counter(r for h, r, t in all_triples)
    top_rels = sorted(rel_freq_all.items(), key=lambda x: -x[1])[:16]
    top_rels_data = [{"rel": r, "short": _short_rel(r), "gloss": _short_rel(r),
                      "train": rel_freq[r], "all": rel_freq_all[r]} for r, _ in top_rels]

    # 关系基数
    cc = collections.Counter()
    r_heads = collections.defaultdict(set)
    r_tails = collections.defaultdict(set)
    r_n = collections.Counter()
    for h, r, t in train:
        r_heads[r].add(h)
        r_tails[r].add(t)
        r_n[r] += 1
    for r in rels:
        n = r_n.get(r, 0)
        if n == 0:
            continue
        nh, nt = len(r_heads[r]), len(r_tails[r])
        c = ("1-1" if n / nh < 1.5 else "1-N") if n / nt < 1.5 else ("N-1" if n / nh < 1.5 else "N-N")
        cc[c] += 1
    card_stats = [{"type": k, "rels": cc.get(k, 0)} for k in ["1-1", "1-N", "N-1", "N-N"]]

    # 质量检查
    seen, dup_cross = set(), 0
    for sp in (train, valid, test):
        for x in sp:
            if x in seen:
                dup_cross += 1
            seen.add(x)
    self_loops = sum(1 for h, r, t in all_triples if h == t)
    deg1 = sum(1 for e in ents if deg[e] == 1)
    if test:
        train_e = {e for h, r, t in train for e in (h, t)}
        test_e = {e for h, r, t in test for e in (h, t)}
        test_unseen_e = len(test_e - train_e)
        test_unseen_triples = sum(1 for h, r, t in test if h not in train_e or t not in train_e)
        rel_unseen = len({r for h, r, t in test} - {r for h, r, t in train})
    else:
        test_unseen_e = test_unseen_triples = rel_unseen = 0

    diagnostics = _compute_lp_diagnostics(train, test, all_triples, ents, _short_rel, ename)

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
        elif test:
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
        if bad_rows:
            items.append({"cls": "warn", "html": f"被跳过的坏行 <b>{bad_rows:,}</b> 条<small>列数不等于 3，或无法按表头映射到 h / r / t</small>"})
        return items

    top_ents = sorted(ents, key=lambda e: -deg[e])[:14]
    top_ents_data = [{"name": ename(e), "mid": e, "deg": deg[e]} for e in top_ents]

    splits_js = [
        {"name": "Train", "n": len(train), "c": "var(--s1)"},
        {"name": "Valid", "n": len(valid), "c": "var(--s2)"},
        {"name": "Test", "n": len(test), "c": "var(--s3)"},
    ]

    # ---------- 子图 ----------
    out_edges = collections.defaultdict(list)
    in_edges = collections.defaultdict(list)
    for h, r, t in train:
        out_edges[h].append((r, t))
        in_edges[t].append((r, h))
    deg_values = list(deg.values())
    HUB_CAP = max(80, int(np.percentile(deg_values, 99.5))) if deg_values else 80

    cand_ents = [e for e in ents if 4 <= deg[e] <= HUB_CAP]
    if not cand_ents:
        cand_ents = ents
    seed = None
    rel_div = collections.defaultdict(set)
    cand_set = set(cand_ents)
    for h, r, t in train:
        if h in cand_set:
            rel_div[h].add(r)
        if t in cand_set:
            rel_div[t].add(r)
    # 自动选种子：关系种类多、度数适中，并且尽量让抽出的 2 跳子图不过密
    def nbrs(e):
        return [(r, t) for r, t in out_edges.get(e, [])] + [(r, h) for r, h in in_edges.get(e, [])]

    def build_sub(seed_e, max_nodes=62):
        S = {seed_e}
        byrel = collections.defaultdict(list)
        for r, o in nbrs(seed_e):
            if o != seed_e and deg[o] <= HUB_CAP:
                byrel[r].append(o)
        l1 = []
        for r, lst in byrel.items():
            lst = sorted(set(lst), key=lambda x: -deg[x])
            l1 += lst[:4]
        l1 = sorted(set(l1), key=lambda x: -deg[x])[:16]
        S.update(l1)
        cand = collections.Counter()
        for o in l1:
            for r, x in nbrs(o):
                if x not in S and x != seed_e and deg[x] <= HUB_CAP:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -deg[kv[0]]))[: max(0, max_nodes - len(S))]]
        S.update(l2)
        hop = {seed_e: 0}
        for o in l1:
            hop.setdefault(o, 1)
        for x in l2:
            hop.setdefault(x, 2)
        pe = collections.OrderedDict()
        for h, r, t in train:
            if h in S and t in S and h != t:
                k = (h, t) if h < t else (t, h)
                pe.setdefault(k, []).append((h, r, t))
        merged = []
        for ts in pe.values():
            seen_t = set()
            uniq = []
            for x in ts:
                if x not in seen_t:
                    seen_t.add(x)
                    uniq.append(x)
            h0, r0, t0 = uniq[0]
            rels = [{"r": _short_rel(r), "full": r, "dir": 1 if h == h0 else -1} for h, r, t in uniq]
            merged.append((h0, r0, t0, rels))
        return S, hop, merged

    if cand_set:
        ranked = sorted(cand_set, key=lambda e: -(len(rel_div[e]) * math.log1p(deg[e]) + 0.001 * deg[e]))
    else:
        ranked = list(ents)[:20]
    trials = ranked[: 12 if len(train) > 400_000 else 28]
    best = None
    for cseed in trials:
        S_, hop_, E_ = build_sub(cseed, 62)
        n_, m_ = len(S_), len(E_)
        ratio = m_ / max(1, n_)
        ok = n_ >= 28 and ratio <= 5.0
        score = (ok, -abs(ratio - 1.8) if ok else -ratio, len(rel_div[cseed]), deg[cseed])
        if best is None or score > best[0]:
            best = (score, cseed, S_, hop_, E_)
    _, seed, sub_set, hop, sel_edges = best

    SG = nx.Graph()
    SG.add_nodes_from(sub_set)
    for h, r, t, _ in sel_edges:
        SG.add_edge(h, t)
    comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.0), key=len, reverse=True) if len(sub_set) > 1 else [{e} for e in sub_set]
    comm_of = {e: ci for ci, c in enumerate(comms) for e in c}

    TYPE_ORDER = ["中心实体", "1 跳邻居", "2 跳邻居"]
    node_list = sorted(sub_set, key=lambda e: (hop.get(e, 2), -SG.degree(e), ename(e)))
    nidx = {e: i for i, e in enumerate(node_list)}
    nodes = []
    for e in node_list:
        t = hop.get(e, 2)
        d = SG.degree(e)
        r = 13.0 if t == 0 else round(min(11.0, 4.2 + math.sqrt(d) * 1.45), 1)
        nd = {"id": e, "n": ename(e), "t": TYPE_ORDER[t], "c": comm_of.get(e, 0), "d": d, "g": deg[e],
              "r": r, "lbl": (t <= 1) or (d >= 4)}
        nodes.append(nd)
    links = [{"s": nidx[h], "t": nidx[t], "r": _short_rel(r), "rt": r, "full": r, "rels": rels} for h, r, t, rels in sel_edges]
    eval_links = []
    seen_ev = set()
    for sp_name, sp_data in (("test", test), ("valid", valid)):
        for h, r, t in sp_data:
            if h in sub_set and t in sub_set and h != t and (h, r, t) not in seen_ev:
                seen_ev.add((h, r, t))
                eval_links.append({"s": nidx[h], "t": nidx[t], "r": _short_rel(r), "full": r, "split": sp_name})
                if len(eval_links) >= 80:
                    break
        if len(eval_links) >= 80:
            break
    raw_tri_cnt = sum(len(l["rels"]) for l in links)
    graph_types = [{"name": n, "color": c} for n, c in zip(TYPE_ORDER, ["#111827", "#1d4ed8", "#0f766e"])]
    comm_sizes = [len(c) for c in comms]
    graph_desc = (
        f"种子实体是 <b>{html.escape(ename(seed))}</b>（按「关系种类多、度数适中」自动选出，避开巨型枢纽）：先取它的一跳邻居（按关系抽取），"
        f"再向外扩一跳，得到 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tri_cnt}</b> 条训练集三元组，悬停或点击可看全部平行/逆向关系）、"
        f"<b>{len(comms)}</b> 个 Louvain 社区"
        + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边可叠加查看。" if eval_links else "。"))

    # ---------- 全图 Louvain + 结构投影 ----------
    train_edges_und = list({(h, t) if h < t else (t, h) for h, r, t in train if h != t})
    n_train_edges = len(train_edges_und)
    partial_note = None
    Gl = nx.Graph()
    Gl.add_nodes_from(ents)
    if n_train_edges <= 450_000:
        Gl.add_edges_from(train_edges_und)
        comm_nodes = ents
    else:
        keep = set(sorted(ents, key=lambda e: -deg[e])[:30000])
        Gl.add_edges_from((a, b) for a, b in train_edges_und if a in keep and b in keep)
        comm_nodes = [e for e in ents if e in keep]
        partial_note = f"数据较大（{n_train_edges:,} 条训练边），社区只在度数最高的 30,000 个实体上计算，散点也只展示这些实体。"
    try:
        full_comms = sorted(nx.community.louvain_communities(Gl, seed=42, resolution=1.0), key=len, reverse=True)
    except Exception:
        full_comms = [set(comm_nodes)]
    TOPN = min(8, len(full_comms))
    comm_idx = {}
    for ci, c in enumerate(full_comms):
        for e in c:
            comm_idx[e] = ci

    rng = random.Random(7)
    PER, REST = 90, 60
    train_deg = collections.Counter()
    for h, r, t in train:
        train_deg[h] += 1
        train_deg[t] += 1
    sample = []
    for ci in range(TOPN):
        mem = list(full_comms[ci])
        if len(mem) <= PER:
            sample.extend(mem)
        else:
            top = sorted(mem, key=lambda x: -train_deg[x])[: PER // 2]
            top_set = set(top)
            rest = [x for x in mem if x not in top_set]
            sample.extend(top + rng.sample(rest, min(PER - len(top), len(rest))))
    others = [e for e, ci in comm_idx.items() if ci >= TOPN]
    if others:
        sample.extend(rng.sample(others, min(REST, len(others))))
    sample = list(dict.fromkeys(sample))

    comm_names = {}
    for ci in range(TOPN):
        mem = list(full_comms[ci])
        top = sorted(mem, key=lambda x: -train_deg[x])[:2]
        nm = " · ".join(ellipsis(ename(x), 20) for x in top)
        comm_names[ci] = ellipsis(nm, 48)

    # 结构特征：关系类型画像（前 24 种关系上的边占比）+ 度数 / 多样性 / 邻居度数
    top_rels_train = [r for r, _ in collections.Counter(r for h, r, t in train).most_common(24)]
    ridx = {r: i for i, r in enumerate(top_rels_train)}
    KR = len(top_rels_train)
    prof = {e: np.zeros(KR, dtype=np.float32) for e in sample}
    rel_seen = {e: set() for e in sample}
    nbr_deg_sum = collections.Counter()
    nbr_cnt = collections.Counter()
    for h, r, t in train:
        ri = ridx.get(r)
        if h in prof:
            if ri is not None:
                prof[h][ri] += 1
            rel_seen[h].add(r)
            nbr_deg_sum[h] += train_deg[t]
            nbr_cnt[h] += 1
        if t in prof:
            if ri is not None:
                prof[t][ri] += 1
            rel_seen[t].add(r)
            nbr_deg_sum[t] += train_deg[h]
            nbr_cnt[t] += 1
    pts = []
    if len(sample) >= 3:
        F = np.zeros((len(sample), KR + 3), dtype=np.float32)
        for i, e in enumerate(sample):
            row = prof[e]
            tot = float(train_deg[e]) or 1.0
            F[i, :KR] = row / tot
            F[i, KR] = math.log1p(train_deg[e])
            F[i, KR + 1] = math.log1p(len(rel_seen[e]))
            F[i, KR + 2] = math.log1p(nbr_deg_sum[e] / max(1, nbr_cnt[e]))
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
        for i, e in enumerate(sample):
            ci = comm_idx.get(e, TOPN)
            pts.append({"x": round(float(0.05 + 0.9 * XY[i, 0]), 4), "y": round(float(0.05 + 0.9 * XY[i, 1]), 4),
                        "c": ci if ci < TOPN else -1, "d": train_deg[e], "n": ename(e), "m": e,
                        "nn": [int(j) for j in nn_idx[i]]})

    scatter = {
        "points": pts,
        "comms": [{"id": i, "name": comm_names.get(i, f"社区 {i + 1}"), "size": len(full_comms[i])} for i in range(TOPN)],
        "dim": "hub-PCA", "per": PER, "rest": REST, "topn": TOPN, "note": partial_note,
    }

    named = sum(1 for e in ents if e in names and names[e] != e)
    ent_note = f"已匹配 {named:,} 个实体名" if named else "未提供名称，直接显示原始 ID"
    split_lead = "未提供 valid / test：全部三元组按训练集统计" if only_unlabeled else "按 train / valid / test 划分统计"

    ds_esc = html.escape(dataset_name)
    meta = {
        "dataset": dataset_name, "source": "用户上传", "paper": "—", "family": "—",
        "entities": NE, "relations": NR,
        "triples": {"train": len(train), "valid": len(valid), "test": len(test)},
        "avg_degree": round(sum(deg.values()) / NE, 2),
        "median_degree": sorted(deg.values())[NE // 2],
        "max_degree": maxd, "max_degree_ent": ename(max_ent),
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

    base = {
        "meta": meta,
        "splits": splits_js,
        "relations": {"top": top_rels_data, "cardinality": card_stats,
                      "max_rel": {"gloss": top_rels_data[0]["gloss"], "n": top_rels_data[0]["all"]} if top_rels_data else {"gloss": "—", "n": 0},
                      "min_rel_n": min(rel_freq.values()) if rel_freq else 0},
        "degree": {"ccdf": arr},
        "top_entities": top_ents_data,
        "components": {"count": len(comp_sizes), "largest": comp_sizes[0],
                       "largest_pct": round(100 * comp_sizes[0] / NE, 1), "sizes": comp_sizes[:6]},
        "checks": {"items": check_items(), "dup_cross_split": dup_cross, "self_loops": self_loops,
                   "deg1_entities": deg1, "test_unseen_entities": test_unseen_e,
                   "test_unseen_triples": test_unseen_triples, "test_unseen_relations": rel_unseen,
                   "bad_rows": bad_rows},
        "diagnostics": diagnostics,
        "graph": {"nodes": nodes, "links": links, "eval_links": eval_links, "seed": seed, "seed_name": ename(seed),
                  "desc": graph_desc, "types": graph_types, "n_comms": len(comms), "comm_sizes": comm_sizes},
    }
    eval_by_ent = collections.defaultdict(list)
    for sp_name, sp_data in (("test", test), ("valid", valid)):
        for h, r, t in sp_data:
            if h != t:
                eval_by_ent[h].append((h, r, t, sp_name))
                eval_by_ent[t].append((h, r, t, sp_name))
    graph_index = {
        "task": "lp",
        "ents": sorted(ents, key=lambda e: (-deg[e], ename(e))),
        "names": {e: ename(e) for e in ents},
        "deg": dict(deg),
        "out_edges": dict(out_edges),
        "in_edges": dict(in_edges),
        "eval_by_ent": dict(eval_by_ent),
        "hub_cap": HUB_CAP,
    }
    return {"base": base, "scatter": scatter, "_index": graph_index}


def _load_names(spec):
    name = spec["name"].lower()
    out = {}
    if name.endswith(".json"):
        try:
            d = json.loads(spec["text"])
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
# 实体对齐
# ==================================================================
def _new_side():
    return {"display": {}, "key2id": {}, "name2id": {}, "rel_display": {}, "triples": [], "attrs": collections.defaultdict(list)}


def _side_add_ent(side, tok, disp=None):
    if tok not in side["display"]:
        side["display"][tok] = disp if disp is not None else tok


def _resolve(side, tok):
    if tok in side["display"]:
        return tok
    n = norm_uri(tok)
    if n in side["key2id"]:
        return side["key2id"][n]
    if n in side["name2id"]:
        return side["name2id"][n]
    tail = re.split(r"[/#]", n)[-1]
    if tail in side["name2id"]:
        return side["name2id"][tail]
    return None


ATTR_NT_RE = re.compile(r'^<([^>]+)>\s+<([^>]+)>\s+(.*?)\s*\.\s*$')


def _parse_ea_attrs(spec, side):
    """解析 N-Triples 属性三元组或 3 列 TSV/CSV 属性三元组。"""
    n = 0
    for l in spec["text"].splitlines():
        if not l.strip():
            continue
        m = ATTR_NT_RE.match(l)
        if m:
            n += 1
            eid = _resolve(side, m.group(1))
            if eid is None:
                continue
            prop = norm_uri(m.group(2))
            val = m.group(3)
            val = re.sub(r'^"(.*)"(@[a-z\-]+|\^\^<[^>]+>)?$', r"\1", val)
            val = val.replace('\\"', '"').replace("\\n", " ").strip()
            side["attrs"][eid].append((prop, ellipsis(val, 120)))
            continue
        parts = split_fields(l, spec["sep"])
        if len(parts) >= 3:
            n += 1
            eid = _resolve(side, parts[0])
            if eid is None:
                continue
            prop = norm_uri(parts[1]) or parts[1]
            val = " ".join(parts[2:]).strip().strip('"')
            side["attrs"][eid].append((prop, ellipsis(val, 120)))
    return n


def analyze_ea(specs, dataset_name="上传的实体对齐数据集"):
    S = {"A": _new_side(), "B": _new_side()}
    pairs = {"train": [], "valid": [], "test": []}
    pairs_unlabeled = False
    trans = {}
    names = {}
    bad_rows = 0
    skipped_pairs = 0
    attr_specs = []
    attr_counts = {"A": 0, "B": 0}

    for s in specs:
        role = s["role"]
        if role == "ignore":
            continue
        if role in ("ea_attr_left", "ea_attr_right"):
            attr_specs.append(("A" if role.endswith("left") else "B", s))
            continue
        if role == "names":
            names.update(_load_names(s))
            continue
        if role == "ea_trans_left":
            trans.update(_load_trans(s))
            continue
        if role in ("ea_ent_left", "ea_ent_right"):
            side = S["A" if role.endswith("left") else "B"]
            rows, nb = _iter_rows(s, 2)
            bad_rows += nb
            for tok, uri in rows:
                disp = norm_uri(uri)
                _side_add_ent(side, tok, disp or tok)
                side["key2id"][norm_uri(uri)] = tok
                side["key2id"][uri.strip()] = tok
                side["name2id"][disp] = tok
            continue
        if role in ("ea_rel_left", "ea_rel_right"):
            side = S["A" if role.endswith("left") else "B"]
            rows, nb = _iter_rows(s, 2)
            bad_rows += nb
            for tok, uri in rows:
                side["rel_display"][tok] = norm_uri(uri) or tok
            continue
        if role in ("ea_left", "ea_right"):
            side = S["A" if role.endswith("left") else "B"]
            rows, nb = _iter_rows(s, 3)
            bad_rows += nb
            for h, r, t in rows:
                if not (h and r and t):
                    continue
                side["triples"].append((h, r, t))
                _side_add_ent(side, h)
                _side_add_ent(side, t)
                side["rel_display"].setdefault(r, r)
            continue
        if role in ("ea_pairs", "ea_links_train", "ea_links_valid", "ea_links_test"):
            rows, nb = _iter_rows(s, 2)
            bad_rows += nb
            sp = role.split("_")[-1] if role != "ea_pairs" else "train"
            if role == "ea_pairs":
                pairs_unlabeled = True
            pairs[sp].extend(rows)
            continue

    for side in S.values():
        for tok, nm in names.items():
            if tok in side["display"]:
                side["display"][tok] = nm

    for sk, sp in attr_specs:
        attr_counts[sk] += _parse_ea_attrs(sp, S[sk])

    if not S["A"]["triples"] or not S["B"]["triples"]:
        raise AnalyzeError("实体对齐需要左图、右图各至少一个三元组文件（每行 h、r、t）。")

    # 对齐对解析
    a2b, b2a = {}, {}
    pair_rows = {"train": [], "valid": [], "test": []}
    for sp in ("train", "valid", "test"):
        for raw_a, raw_b in pairs[sp]:
            a = _resolve(S["A"], raw_a)
            b = _resolve(S["B"], raw_b)
            if a is None or b is None:
                skipped_pairs += 1
                continue
            pair_rows[sp].append((a, b))
            a2b[a] = b
            b2a[b] = a
    all_pairs = pair_rows["train"] + pair_rows["valid"] + pair_rows["test"]
    if not all_pairs:
        raise AnalyzeError("没有可用的对齐对：请上传每行两个 id / 名称的对齐文件（如 train_links、pairs.txt）。")
    if pairs_unlabeled:
        pair_rows["train"] = all_pairs

    def ename(side):
        return lambda e: side["display"].get(e, e)

    # 度数
    def degrees(side):
        d = collections.Counter()
        for h, r, t in side["triples"]:
            d[h] += 1
            d[t] += 1
        for e in side["display"]:
            d.setdefault(e, 0)
        return d

    d1, d2 = degrees(S["A"]), degrees(S["B"])
    ent1 = sorted(S["A"]["display"].keys())
    ent2 = sorted(S["B"]["display"].keys())
    tr1, tr2 = S["A"]["triples"], S["B"]["triples"]

    # 结构同构度（邻居对齐重叠率）与对齐/未对齐度数偏差
    nbr1 = collections.defaultdict(set)
    for h, r, t in tr1:
        if h != t:
            nbr1[h].add(t)
            nbr1[t].add(h)
    nbr2 = collections.defaultdict(set)
    for h, r, t in tr2:
        if h != t:
            nbr2[h].add(t)
            nbr2[t].add(h)
    sjs = []
    for a, b in all_pairs:
        n1, n2 = nbr1[a], nbr2[b]
        m_cnt = sum(1 for u in n1 if a2b.get(u) in n2)
        u_tot = len(n1) + len(n2) - m_cnt
        sjs.append(m_cnt / u_tot if u_tot > 0 else 0.0)
    sjs_sorted = sorted(sjs)
    shist = [0] * 10
    for j in sjs:
        shist[min(9, int(j * 10))] += 1
    struct_stats = {
        "n": len(sjs),
        "median": round(sjs_sorted[len(sjs) // 2], 3) if sjs else 0.0,
        "mean": round(sum(sjs) / len(sjs), 3) if sjs else 0.0,
        "zero_pct": round(100 * sum(1 for j in sjs if j <= 1e-9) / len(sjs), 1) if sjs else 0.0,
        "ge30": round(100 * sum(1 for j in sjs if j >= 0.3) / len(sjs), 1) if sjs else 0.0,
    }
    al1_set, al2_set = set(a2b.keys()), set(b2a.keys())
    un1_ents = [e for e in ent1 if e not in al1_set]
    un2_ents = [e for e in ent2 if e not in al2_set]
    aligned_avg_deg = [
        round(sum(d1[e] for e in al1_set) / max(1, len(al1_set)), 2),
        round(sum(d2[e] for e in al2_set) / max(1, len(al2_set)), 2),
    ]
    unaligned_avg_deg = [
        round(sum(d1[e] for e in un1_ents) / max(1, len(un1_ents)), 2) if un1_ents else 0.0,
        round(sum(d2[e] for e in un2_ents) / max(1, len(un2_ents)), 2) if un2_ents else 0.0,
    ]

    # 关系频次
    def top_rels(side, k=8):
        cnt = collections.Counter(r for h, r, t in side["triples"])
        out = []
        for r, n in cnt.most_common(k):
            nm = side["rel_display"].get(r, r)
            out.append({"rel": nm, "gloss": _short_rel(nm, 18), "n": n})
        return out

    top1, top2 = top_rels(S["A"]), top_rels(S["B"])

    # 名称相似度
    left_names = {e: (trans.get(e) or S["A"]["display"].get(e, e)) for e in ent1}
    right_names = {e: S["B"]["display"].get(e, e) for e in ent2}
    def name_like(s):
        return bool(re.search(r"[A-Za-z\u00c0-\u024f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]", s or ""))
    left_readable = sum(1 for e in ent1 if name_like(left_names[e])) / max(1, len(ent1))
    right_readable = sum(1 for e in ent2 if name_like(right_names[e])) / max(1, len(ent2))
    available = left_readable > 0.2 and right_readable > 0.2
    hist = [0] * 10
    stats = {"n": 0, "median": 0, "exact": 0, "ge50": 0}
    if available:
        js = []
        for a, b in all_pairs:
            la = left_names.get(a, a)
            rb = right_names.get(b, b)
            js.append(jaccard(la, rb))
        for j in js:
            hist[min(9, int(j * 10))] += 1
        srt = sorted(js)
        stats = {"n": len(js), "median": round(srt[len(js) // 2], 3),
                 "exact": round(100 * sum(1 for j in js if j >= 0.999) / len(js), 1),
                 "ge50": round(100 * sum(1 for j in js if j >= 0.5) / len(js), 1)}
    if available:
        sim_cap = ("把左图实体名（有译名则用译名）与右图实体名都切成小写词元，算集合 Jaccard。"
                   f"最右端深绿色柱是<b>名称完全一致</b>的对齐对（{stats['exact']}%）——不做任何结构学习、只比名字就能命中这么多，"
                   "这就是实体对齐里常说的 <b>name bias</b>；评估时若只报总体 Hits@1，会高估模型「真的理解结构」的能力。")
        sim_note = ""
    else:
        sim_cap = ""
        sim_note = "两侧实体名看起来是纯编号 / ID，无法比较字面相似度；上传包含实体名的 names.json 或 ent_ids 映射后再看这一项。"

    # 度数散点
    rng = random.Random(7)
    sample_pairs = rng.sample(all_pairs, min(700, len(all_pairs)))
    deg_scatter = [{"x": d1.get(a, 0), "y": d2.get(b, 0), "a": left_names.get(a, a), "b": right_names.get(b, b)} for a, b in sample_pairs]

    # 样例对齐对
    src_pairs = pair_rows["test"] if pair_rows["test"] else all_pairs

    def sample_rows(ps, k=8):
        cand = sorted(ps, key=lambda p: -(d1.get(p[0], 0) + d2.get(p[1], 0)))[: k * 3]
        step = max(1, len(cand) // k)
        out = []
        for a, b in cand[::step][:k]:
            out.append({"a": left_names.get(a, a), "b": right_names.get(b, b), "da": d1.get(a, 0), "db": d2.get(b, 0),
                        "j": round(jaccard(left_names.get(a, a), right_names.get(b, b)), 2) if available else 0.0})
        return out

    examples = sample_rows(src_pairs, 8)

    # ---------- 双图子图 ----------
    def nbr_maps(triples):
        out_e, in_e = collections.defaultdict(list), collections.defaultdict(list)
        for h, r, t in triples:
            out_e[h].append((r, t))
            in_e[t].append((r, h))
        return out_e, in_e

    out_e1, in_e1 = nbr_maps(tr1)
    out_e2, in_e2 = nbr_maps(tr2)

    def nbrs(e, out_e, in_e):
        return [(r, t) for r, t in out_e.get(e, [])] + [(r, h) for r, h in in_e.get(e, [])]

    MAX_SIDE, CAP_SIDE = 18, 22

    def build_side(seed, out_e, in_e, triples, deg, ents, max_nodes=MAX_SIDE, hub_cap=300, l1max=10):
        Ss = {seed}
        byrel = collections.defaultdict(list)
        for r, o in nbrs(seed, out_e, in_e):
            if o != seed and deg.get(o, 0) <= hub_cap:
                byrel[r].append(o)
        l1 = []
        for r, lst in byrel.items():
            l1 += sorted(set(lst), key=lambda x: -deg.get(x, 0))[:3]
        l1 = sorted(set(l1), key=lambda x: -deg.get(x, 0))[:l1max]
        Ss.update(l1)
        cand = collections.Counter()
        for o in l1:
            for r, x in nbrs(o, out_e, in_e):
                if x not in Ss and x != seed and deg.get(x, 0) <= hub_cap:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -deg.get(kv[0], 0)))[: max(0, max_nodes - len(Ss))]]
        Ss.update(l2)
        pe = {}
        for h, r, t in triples:
            if h in Ss and t in Ss and h != t:
                k = (h, t) if h < t else (t, h)
                if k not in pe:
                    pe[k] = (h, r, t)
        return Ss, list(pe.values())

    # 选种子：优先两侧度数都在 6~80 的对，取 min 最大
    cand_pairs = [p for p in all_pairs if 6 <= min(d1.get(p[0], 0), d2.get(p[1], 0)) <= 80]
    if cand_pairs:
        sa, sb = max(cand_pairs, key=lambda p: (min(d1.get(p[0], 0), d2.get(p[1], 0)), -(d1.get(p[0], 0) + d2.get(p[1], 0))))
    else:
        sa, sb = max(all_pairs, key=lambda p: min(d1.get(p[0], 0), d2.get(p[1], 0)))

    S1, E1 = build_side(sa, out_e1, in_e1, tr1, d1, ent1)
    S2, E2 = build_side(sb, out_e2, in_e2, tr2, d2, ent2)

    def rlab(side_key, tok):
        rd = S[side_key]["rel_display"]
        if tok in rd:
            nm = rd[tok]
            return _short_rel(nm), nm
        return _short_rel(tok), tok

    def side_edges(Ss, triples, side_key):
        pe = collections.OrderedDict()
        for h, r, t in triples:
            if h in Ss and t in Ss and h != t:
                k = (h, t) if h < t else (t, h)
                pe.setdefault(k, []).append((h, r, t))
        merged = []
        for ts in pe.values():
            seen_t = set()
            uniq = []
            for x in ts:
                if x not in seen_t:
                    seen_t.add(x)
                    uniq.append(x)
            h0, r0, t0 = uniq[0]
            rels = []
            for h, r, t in uniq:
                rl, full = rlab(side_key, r)
                rels.append({"r": rl, "full": full, "dir": 1 if h == h0 else -1})
            merged.append((h0, r0, t0, rels))
        return merged

    for _ in range(2):
        for a in list(S1):
            b = a2b.get(a)
            if b is not None and b not in S2 and len(S2) < CAP_SIDE:
                S2.add(b)
        for b in list(S2):
            a = b2a.get(b)
            if a is not None and a not in S1 and len(S1) < CAP_SIDE:
                S1.add(a)
    E1, E2 = side_edges(S1, tr1, "A"), side_edges(S2, tr2, "B")

    sd1 = collections.Counter()
    for h, r, t, _ in E1:
        sd1[h] += 1
        sd1[t] += 1
    sd2 = collections.Counter()
    for h, r, t, _ in E2:
        sd2[h] += 1
        sd2[t] += 1
    for e in S1:
        sd1.setdefault(e, 0)
    for e in S2:
        sd2.setdefault(e, 0)

    def mk_node(e, side, seed, subdeg, gdeg, disp):
        d = subdeg[e]
        g = gdeg.get(e, 0)
        r = 13.0 if e == seed else round(min(10.5, 4.0 + math.sqrt(d) * 1.45), 1)
        attrs_list = [[pk, val] for pk, val in S[side]["attrs"].get(e, [])[:8]]
        return {"id": f"{side}{e}", "eid": e, "n": disp.get(e, e), "s": side, "d": d, "g": g, "r": r,
                "lbl": (e == seed) or (d >= 3), "attrs": attrs_list, "desc": ""}

    orderA = sorted(S1, key=lambda x: (x != sa, -sd1[x], left_names.get(x, x)))
    orderB = sorted(S2, key=lambda x: (x != sb, -sd2[x], right_names.get(x, x)))
    Aidx = {e: i for i, e in enumerate(orderA)}
    nodes = []
    for e in orderA:
        nd = mk_node(e, "A", sa, sd1, d1, left_names)
        if e in trans and trans[e] and trans[e] != nd["n"]:
            nd["alt"] = trans[e]
        nodes.append(nd)
    off = len(nodes)
    Bidx = {}
    for j, e in enumerate(orderB):
        nodes.append(mk_node(e, "B", sb, sd2, d2, right_names))
        Bidx[e] = off + j

    align = []
    train_set = set(pair_rows["train"])
    valid_set = set(pair_rows["valid"])
    for e, i in Aidx.items():
        b = a2b.get(e)
        if b is not None and b in Bidx:
            align.append({"a": i, "b": Bidx[b], "main": bool(e == sa and b == sb),
                          "split": "train" if (e, b) in train_set else ("valid" if (e, b) in valid_set else "test")})
    for a in align:
        nodes[a["a"]]["al"] = a["b"]
        nodes[a["b"]]["al"] = a["a"]

    links = []
    for h, r, t, rels in E1:
        rl, full = rlab("A", r)
        links.append({"s": Aidx[h], "t": Aidx[t], "r": rl, "full": full, "rels": rels})
    for h, r, t, rels in E2:
        rl, full = rlab("B", r)
        links.append({"s": Bidx[h], "t": Bidx[t], "r": rl, "full": full, "rels": rels})

    la, lb = left_names.get(sa, sa), right_names.get(sb, sb)
    ds_esc = html.escape(dataset_name)
    graph_desc = (f"种子对齐对：<b>{html.escape(la)}</b> ↔ <b>{html.escape(lb)}</b>（按两侧度数适中的对齐对自动选出）。左图取 2 跳邻域 <b>{len(S1)}</b> 个实体 / "
                  f"<b>{len(E1)}</b> 条关系三元组，右图取 <b>{len(S2)}</b> 个实体 / <b>{len(E2)}</b> 条三元组；"
                  f"两侧子图内共有 <b>{len(align)}</b> 组对齐对落在视野里（绿色虚线，其中粗线是种子对）。")

    def ccdf_side(d, ents):
        return _ccdf(d, ents, max_points=300)

    n_pairs = len(all_pairs)
    split_summary = "train {:,} / valid {:,} / test {:,}".format(len(pair_rows["train"]), len(pair_rows["valid"]), len(pair_rows["test"])) + (
        "（未划分，全部记为 train）" if pairs_unlabeled and not (pair_rows["valid"] or pair_rows["test"]) else "")
    if pairs_unlabeled and not (pair_rows["valid"] or pair_rows["test"]):
        split_txt = f"train {n_pairs:,} · valid 0 · test 0（未提供划分，全部对齐对按 train 统计）"
        pair_cap = ("对齐对是<b>两张图之间的 1-1 映射</b>：每一对 (e<sub>左</sub>, e<sub>右</sub>) 指向现实中的同一个对象。"
                    f"上传的文件没有区分 train / valid / test，demo 把全部 <b>{n_pairs:,}</b> 组对齐对都记为训练集；"
                    f"对齐实体覆盖左图 <b>{round(100 * n_pairs / max(1, len(ent1)), 1)}%</b>、右图 <b>{round(100 * n_pairs / max(1, len(ent2)), 1)}%</b>。")
    else:
        split_txt = "train {:,} · valid {:,} · test {:,}".format(len(pair_rows["train"]), len(pair_rows["valid"]), len(pair_rows["test"]))
        pair_cap = ("对齐对是<b>两张图之间的 1-1 映射</b>：每一对 (e<sub>左</sub>, e<sub>右</sub>) 指向现实中的同一个对象。"
                    "训练用 train 对齐对做监督，valid 调参，test 评测（报告 Hits@1 / MRR）。"
                    f"对齐实体覆盖左图 <b>{round(100 * n_pairs / max(1, len(ent1)), 1)}%</b>、右图 <b>{round(100 * n_pairs / max(1, len(ent2)), 1)}%</b>——其余实体没有对齐标注，是「未标注」而非「一定不对齐」。")

    meta = {
        "task": "entity-alignment", "dataset": dataset_name, "lang": "—",
        "left": "源图谱", "right": "目标图谱",
        "entities": [len(ent1), len(ent2)],
        "relations": [len(S["A"]["rel_display"]), len(S["B"]["rel_display"])],
        "rel_triples": [len(tr1), len(tr2)],
        "attr_triples": [attr_counts["A"], attr_counts["B"]],
        "pair_splits": {"train": len(pair_rows["train"]), "valid": len(pair_rows["valid"]), "test": len(pair_rows["test"])},
        "align_total": n_pairs,
        "align_cov": [round(100 * n_pairs / max(1, len(ent1)), 1), round(100 * n_pairs / max(1, len(ent2)), 1)],
        "entities_with_attrs": [len(S["A"]["attrs"]), len(S["B"]["attrs"])],
        "avg_degree": [round(sum(d1.values()) / max(1, len(ent1)), 2), round(sum(d2.values()) / max(1, len(ent2)), 2)],
        "median_degree": [sorted(d1.values())[len(ent1) // 2] if ent1 else 0, sorted(d2.values())[len(ent2) // 2] if ent2 else 0],
        "max_degree": [max(d1.values()) if d1 else 0, max(d2.values()) if d2 else 0],
        "aligned_avg_deg": aligned_avg_deg,
        "unaligned_avg_deg": unaligned_avg_deg,
        "seed": {"a": la, "b": lb, "seed_a": sa, "seed_b": sb},
        "paper": "—",
        "deg_cap": "两条曲线分别是左右两图实体的无向度补分布；尾部越靠右，说明高度数枢纽越多。两侧度分布不一致时，邻域聚合类对齐模型会受影响。",
        "pair_cap": pair_cap,
        "pairs_unlabeled": pairs_unlabeled,
        "title": f"{dataset_name} · 实体对齐数据集可视化",
        "lead": (f"由上传 demo 在本机解析：左图 <b>{len(ent1):,}</b> 个实体、右图 <b>{len(ent2):,}</b> 个实体，"
                 f"<b>{n_pairs:,}</b> 组对齐对（{split_summary}），左图 {len(tr1):,} / 右图 {len(tr2):,} 条关系三元组。"
                 "下面分为总览、结构与对齐特征、双图对齐视图三部分。"),
        "chips": [f"<b>{ds_esc}</b>", "用户上传", f"左 {len(ent1):,} · 右 {len(ent2):,} 实体",
                  f"对齐对 {n_pairs:,}", "本机服务解析 · 离线渲染"],
        "ex_sub": "按度数挑选的对齐对" + ("（test 划分）" if pair_rows["test"] else ""),
        "foot": (f"<b>数据</b>：{ds_esc}（用户上传，本机服务解析）· 左图 {len(ent1):,} 实体 / 右图 {len(ent2):,} 实体 · 对齐对 {n_pairs:,}"
                 + (f" · 跳过无法映射的对齐对 {skipped_pairs} 行" if skipped_pairs else "")
                 + (f" · 跳过坏行 {bad_rows} 行" if bad_rows else "")
                 + "。<br><b>计算</b>：统计、名称相似度与双图子图由本机 Python 服务完成，渲染用 d3 v7.9.2；子图是可读性筛选后的 2 跳邻域，不是全图采样。"),
        "skipped_pairs": skipped_pairs,
        "bad_rows": bad_rows,
    }

    base = {
        "meta": meta,
        "degree": {"left": ccdf_side(d1, ent1), "right": ccdf_side(d2, ent2)},
        "top_rels": {"left": top1, "right": top2},
        "name_sim": {"hist": hist, "stats": stats, "available": available, "cap": sim_cap, "note": sim_note},
        "struct_sim": {"hist": shist, "stats": struct_stats},
        "deg_scatter": deg_scatter,
        "examples": examples,
        "graph": {"nodes": nodes, "links": links, "align": align, "desc": graph_desc, "seedA": sa, "seedB": sb,
                  "n_align_total": n_pairs},
    }
    ea_index = {
        "task": "ea",
        "ent1": sorted(ent1, key=lambda e: (-d1[e], left_names.get(e, e))),
        "ent2": sorted(ent2, key=lambda e: (-d2[e], right_names.get(e, e))),
        "left_names": left_names,
        "right_names": right_names,
        "trans": trans,
        "d1": dict(d1),
        "d2": dict(d2),
        "out_e1": dict(out_e1),
        "in_e1": dict(in_e1),
        "out_e2": dict(out_e2),
        "in_e2": dict(in_e2),
        "rel_display_a": dict(S["A"]["rel_display"]),
        "rel_display_b": dict(S["B"]["rel_display"]),
        "attrs_a": {k: list(v[:8]) for k, v in S["A"]["attrs"].items()},
        "attrs_b": {k: list(v[:8]) for k, v in S["B"]["attrs"].items()},
        "a2b": a2b,
        "b2a": b2a,
        "train_pairs": train_set,
        "valid_pairs": valid_set,
    }
    return base, ea_index


def _load_trans(spec):
    out = {}
    try:
        d = json.loads(spec["text"])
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
def analyze(files, mapping=None, task=None, dataset_name=None):
    expanded = expand_files(files)
    ins, layouts = _inspect_expanded(expanded)
    specs = _build_specs(expanded, ins, layouts, mapping or {})
    task = task if task in ("lp", "ea") else ins.get("task")
    if task is None:
        raise AnalyzeError("无法判定任务类型：没有读到三元组文件。")
    name = dataset_name or "上传的数据集"
    if task == "lp":
        res = analyze_lp(specs, name)
        res["task"] = "lp"
        return res
    res, ea_idx = analyze_ea(specs, name)
    res["__task"] = "ea"
    return {"task": "ea", "base": res, "_index": ea_idx}


# ------------------------------------------------------------------
# 全图动态探索：实体搜索 / 动态子图 / 展开邻居 / 最短推理路径
# ------------------------------------------------------------------
def _merge_lp_induced(sub_set, out_edges, nidx):
    pe = collections.OrderedDict()
    for h in sub_set:
        for r, t in out_edges.get(h, ()):
            if t in sub_set and h != t:
                k = (h, t) if h < t else (t, h)
                pe.setdefault(k, []).append((h, r, t))
    links = []
    for ts in pe.values():
        seen_t, uniq = set(), []
        for x in ts:
            if x not in seen_t:
                seen_t.add(x)
                uniq.append(x)
        h0, r0, t0 = uniq[0]
        rels = [{"r": _short_rel(r), "full": r, "dir": 1 if h == h0 else -1} for h, r, t in uniq]
        links.append({"s": nidx[h0], "t": nidx[t0], "r": _short_rel(r0), "rt": r0, "full": r0, "rels": rels})
    return links


def _collect_eval_from_index(sub_set, eval_by_ent, nidx, limit=80):
    out, seen_e = [], set()
    for e in sub_set:
        for h, r, t, sp in eval_by_ent.get(e, ()):
            if h in sub_set and t in sub_set and (h, r, t) not in seen_e:
                seen_e.add((h, r, t))
                out.append({"s": nidx[h], "t": nidx[t], "r": _short_rel(r), "full": r, "split": sp})
                if len(out) >= limit:
                    return out
    return out


def search_entities(index, q, side="all", limit=20):
    q = (q or "").strip().lower()
    limit = max(1, min(50, int(limit or 20)))
    if not index:
        return []
    if index["task"] == "lp":
        names, deg = index["names"], index["deg"]
        pref, sub = [], []
        for e in index["ents"]:
            nm = names.get(e, e)
            lo = nm.lower()
            eid_lo = e.lower()
            if not q:
                pref.append({"id": e, "name": nm, "deg": deg.get(e, 0)})
                if len(pref) >= limit:
                    break
            elif lo.startswith(q) or eid_lo.startswith(q):
                pref.append({"id": e, "name": nm, "deg": deg.get(e, 0)})
            elif q in lo or q in eid_lo:
                sub.append({"id": e, "name": nm, "deg": deg.get(e, 0)})
            if len(pref) >= limit:
                break
        return (pref + sub)[:limit]

    # EA search
    res_pref, res_sub = [], []
    sides = [("A", index["ent1"], index["left_names"], index["d1"], index["a2b"], index["right_names"]),
             ("B", index["ent2"], index["right_names"], index["d2"], index["b2a"], index["left_names"])]
    if side in ("A", "B"):
        sides = [x for x in sides if x[0] == side]
    for sk, elist, nms, degs, pmap, pnms in sides:
        trans = index["trans"] if sk == "A" else {}
        for e in elist:
            nm = nms.get(e, e)
            alt = trans.get(e, "")
            lo, alt_lo, eid_lo = nm.lower(), alt.lower(), e.lower()
            partner = pmap.get(e)
            item = {"id": e, "name": nm, "side": sk, "deg": degs.get(e, 0),
                    "aligned": partner is not None, "partner": pnms.get(partner, partner) if partner is not None else ""}
            if not q:
                res_pref.append(item)
                if len(res_pref) >= limit:
                    break
            elif lo.startswith(q) or alt_lo.startswith(q) or eid_lo.startswith(q):
                res_pref.append(item)
            elif q in lo or q in alt_lo or q in eid_lo:
                res_sub.append(item)
            if len(res_pref) >= limit * 2:
                break
    res_pref.sort(key=lambda x: (-int(x["aligned"]), -x["deg"]))
    res_sub.sort(key=lambda x: (-int(x["aligned"]), -x["deg"]))
    return (res_pref + res_sub)[:limit]


def build_lp_subgraph_from_index(index, seed, hops=2, max_nodes=62):
    names, deg = index["names"], index["deg"]
    if seed not in deg:
        raise AnalyzeError(f"实体不存在：{seed}")
    hops = 1 if int(hops) <= 1 else 2
    max_nodes = max(12, min(120, int(max_nodes or 62)))
    out_edges, in_edges, hub_cap = index["out_edges"], index["in_edges"], index["hub_cap"]

    def nbrs(e):
        return [(r, t) for r, t in out_edges.get(e, ())] + [(r, h) for r, h in in_edges.get(e, ())]

    S = {seed}
    byrel = collections.defaultdict(list)
    for r, o in nbrs(seed):
        if o != seed:
            byrel[r].append(o)
    l1 = []
    per_rel = 8 if hops == 1 else 4
    for r, lst in byrel.items():
        # 优先避开巨型枢纽，但如果没有普通邻居也保留
        non_hub = [x for x in set(lst) if deg.get(x, 0) <= hub_cap]
        pool = non_hub if non_hub else list(set(lst))
        l1 += sorted(pool, key=lambda x: -deg.get(x, 0))[:per_rel]
    l1_cap = max_nodes - 1 if hops == 1 else min(18, max_nodes - 1)
    l1 = sorted(set(l1), key=lambda x: -deg.get(x, 0))[:l1_cap]
    S.update(l1)
    l2 = []
    if hops >= 2 and len(S) < max_nodes:
        cand = collections.Counter()
        for o in l1:
            for r, x in nbrs(o):
                if x not in S and x != seed and deg.get(x, 0) <= hub_cap:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -deg.get(kv[0], 0)))[: max(0, max_nodes - len(S))]]
        S.update(l2)
    hop_map = {seed: 0}
    for o in l1:
        hop_map.setdefault(o, 1)
    for x in l2:
        hop_map.setdefault(x, 2)

    return _pack_lp_subgraph(index, S, hop_map, seed,
                             f"动态子图（以 <b>{html.escape(names.get(seed, seed))}</b> 为种子，{hops} 跳邻域）")


def _pack_lp_subgraph(index, sub_set, type_map, seed, desc_prefix, custom_types=None):
    names, deg, out_edges = index["names"], index["deg"], index["out_edges"]
    SG = nx.Graph()
    SG.add_nodes_from(sub_set)
    for h in sub_set:
        for r, t in out_edges.get(h, ()):
            if t in sub_set and h != t:
                SG.add_edge(h, t)
    comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.0), key=len, reverse=True) if len(sub_set) > 1 else [{e} for e in sub_set]
    comm_of = {e: ci for ci, c in enumerate(comms) for e in c}

    if custom_types:
        type_order, graph_types = custom_types
        node_list = sorted(sub_set, key=lambda e: (type_order.index(type_map.get(e, type_order[-1])), -SG.degree(e), names.get(e, e)))
    else:
        type_order = ["中心实体", "1 跳邻居", "2 跳邻居", "扩展邻居"]
        graph_types = [
            {"name": "中心实体", "color": "#111827"},
            {"name": "1 跳邻居", "color": "#1d4ed8"},
            {"name": "2 跳邻居", "color": "#0f766e"},
            {"name": "扩展邻居", "color": "#b45309"},
        ]
        node_list = sorted(sub_set, key=lambda e: (type_map.get(e, 2) if isinstance(type_map.get(e, 2), int) else 3, -SG.degree(e), names.get(e, e)))

    nidx = {e: i for i, e in enumerate(node_list)}
    nodes = []
    for e in node_list:
        raw_t = type_map.get(e, 2)
        t_lbl = raw_t if isinstance(raw_t, str) else type_order[min(raw_t, len(type_order) - 1)]
        d = SG.degree(e)
        is_center = (e == seed) or t_lbl in ("中心实体", "起点", "终点")
        r = 13.0 if is_center else round(min(11.0, 4.2 + math.sqrt(d) * 1.45), 1)
        nodes.append({"id": e, "n": names.get(e, e), "t": t_lbl, "c": comm_of.get(e, 0),
                      "d": d, "g": deg.get(e, 0), "r": r, "lbl": is_center or (t_lbl in ("1 跳邻居", "扩展邻居", "路径节点")) or (d >= 4)})
    links = _merge_lp_induced(sub_set, out_edges, nidx)
    eval_links = _collect_eval_from_index(sub_set, index["eval_by_ent"], nidx)
    raw_tris = sum(len(l["rels"]) for l in links)
    desc = (f"{desc_prefix}：共 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tris}</b> 条训练集三元组）、"
            f"<b>{len(comms)}</b> 个社区" + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边。" if eval_links else "。"))
    return {"nodes": nodes, "links": links, "eval_links": eval_links, "seed": seed, "seed_name": names.get(seed, seed),
            "desc": desc, "types": graph_types, "n_comms": len(comms), "comm_sizes": [len(c) for c in comms]}


def expand_lp_node(index, node_id, existing_ids, limit=15):
    deg, out_edges, in_edges = index["deg"], index["out_edges"], index["in_edges"]
    if node_id not in deg:
        raise AnalyzeError(f"实体不存在：{node_id}")
    limit = max(1, min(40, int(limit or 15)))
    S = {e for e in (existing_ids or []) if e in deg}
    S.add(node_id)
    if len(S) >= 140:
        raise AnalyzeError("当前子图节点已达 140 个上限，建议改用「以此节点为种子」重新聚焦。")
    cands = collections.Counter()
    for r, o in out_edges.get(node_id, ()):
        if o not in S:
            cands[o] += 1
    for r, o in in_edges.get(node_id, ()):
        if o not in S:
            cands[o] += 1
    add = [x for x, _ in sorted(cands.items(), key=lambda kv: (-kv[1], -deg.get(kv[0], 0)))[: min(limit, 140 - len(S))]]
    type_map = {e: (0 if e == node_id else 1) for e in S}
    for x in add:
        S.add(x)
        type_map[x] = 3
    names = index["names"]
    return {
        "added": len(add),
        "graph": _pack_lp_subgraph(index, S, type_map, node_id,
                                   f"按需展开 <b>{html.escape(names.get(node_id, node_id))}</b>（新加入 {len(add)} 个邻居）"),
    }


def find_lp_paths(index, src, dst, max_hops=4):
    names, deg, out_edges, in_edges = index["names"], index["deg"], index["out_edges"], index["in_edges"]
    if src not in deg or dst not in deg:
        raise AnalyzeError("起点或终点实体不存在。")
    if src == dst:
        raise AnalyzeError("起点与终点不能为同一实体。")
    max_hops = max(1, min(5, int(max_hops or 4)))

    # BFS 找最短跳数（无向，支持反向推理边）
    def adj(e):
        out = {}
        for r, t in out_edges.get(e, ()):
            if t != e and t not in out:
                out[t] = (r, 1)
        for r, h in in_edges.get(e, ()):
            if h != e and h not in out:
                out[h] = (r, -1)
        return out

    dist_s = {src: 0}
    parents = collections.defaultdict(list)
    q = collections.deque([src])
    found_len = None
    while q:
        u = q.popleft()
        du = dist_s[u]
        if found_len is not None and du >= found_len:
            continue
        if du >= max_hops:
            continue
        for v, (r, dr) in adj(u).items():
            if v not in dist_s:
                dist_s[v] = du + 1
                parents[v].append((u, r, dr))
                if v == dst:
                    found_len = du + 1
                elif du + 1 < max_hops:
                    q.append(v)
            elif dist_s[v] == du + 1 and len(parents[v]) < 6:
                parents[v].append((u, r, dr))

    if found_len is None:
        return {"found": False, "length": None, "paths": [], "graph": None}

    # 回溯最多 5 条最短路径
    paths = []

    def backtrack(cur, acc):
        if len(paths) >= 5:
            return
        if cur == src:
            paths.append(list(reversed(acc)))
            return
        for prev, r, dr in parents[cur]:
            backtrack(prev, acc + [{"s": prev, "s_name": names.get(prev, prev),
                                    "t": cur, "t_name": names.get(cur, cur),
                                    "r": _short_rel(r), "full": r, "dir": dr}])

    backtrack(dst, [])
    sub_set = {src, dst}
    for p in paths:
        for step in p:
            sub_set.add(step["s"])
            sub_set.add(step["t"])
    type_map = {e: "路径节点" for e in sub_set}
    type_map[src] = "起点"
    type_map[dst] = "终点"
    custom_types = (["起点", "终点", "路径节点"],
                    [{"name": "起点", "color": "#111827"}, {"name": "终点", "color": "#b45309"}, {"name": "路径节点", "color": "#1d4ed8"}])
    g = _pack_lp_subgraph(
        index, sub_set, type_map, src,
        f"最短推理路径：<b>{html.escape(names.get(src, src))}</b> → <b>{html.escape(names.get(dst, dst))}</b>（{found_len} 跳，展示 {len(paths)} 条）",
        custom_types=custom_types,
    )
    return {"found": True, "length": found_len, "paths": paths, "graph": g}


def build_ea_subgraph_from_index(index, seed_id, side="A", max_side=18):
    a2b, b2a = index["a2b"], index["b2a"]
    d1, d2 = index["d1"], index["d2"]
    out_e1, in_e1, out_e2, in_e2 = index["out_e1"], index["in_e1"], index["out_e2"], index["in_e2"]
    left_names, right_names = index["left_names"], index["right_names"]
    max_side = max(8, min(32, int(max_side or 18)))
    cap_side = max_side + 4

    if side == "B":
        if seed_id not in d2:
            raise AnalyzeError(f"右图实体不存在：{seed_id}")
        sb = seed_id
        sa = b2a.get(sb)
        if sa is None:
            # 找邻居中已对齐的实体作为左图锚点
            for _, o in list(out_e2.get(sb, ())) + list(in_e2.get(sb, ())):
                if o in b2a:
                    sa = b2a[o]
                    break
        if sa is None:
            sa = index["ent1"][0]
    else:
        if seed_id not in d1:
            raise AnalyzeError(f"左图实体不存在：{seed_id}")
        sa = seed_id
        sb = a2b.get(sa)
        if sb is None:
            for _, o in list(out_e1.get(sa, ())) + list(in_e1.get(sa, ())):
                if o in a2b:
                    sb = a2b[o]
                    break
        if sb is None:
            sb = index["ent2"][0]

    def build_side(seed, out_e, in_e, deg):
        Ss = {seed}
        byrel = collections.defaultdict(list)
        for r, o in list(out_e.get(seed, ())) + list(in_e.get(seed, ())):
            if o != seed and deg.get(o, 0) <= 300:
                byrel[r].append(o)
        l1 = []
        for r, lst in byrel.items():
            l1 += sorted(set(lst), key=lambda x: -deg.get(x, 0))[:3]
        l1 = sorted(set(l1), key=lambda x: -deg.get(x, 0))[:10]
        Ss.update(l1)
        cand = collections.Counter()
        for o in l1:
            for r, x in list(out_e.get(o, ())) + list(in_e.get(o, ())):
                if x not in Ss and x != seed and deg.get(x, 0) <= 300:
                    cand[x] += 1
        l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -deg.get(kv[0], 0)))[: max(0, max_side - len(Ss))]]
        Ss.update(l2)
        return Ss

    S1 = build_side(sa, out_e1, in_e1, d1)
    S2 = build_side(sb, out_e2, in_e2, d2)
    for _ in range(2):
        for a in list(S1):
            b = a2b.get(a)
            if b is not None and b not in S2 and len(S2) < cap_side:
                S2.add(b)
        for b in list(S2):
            a = b2a.get(b)
            if a is not None and a not in S1 and len(S1) < cap_side:
                S1.add(a)

    def induced(Ss, out_e, rel_disp):
        pe = collections.OrderedDict()
        for h in Ss:
            for r, t in out_e.get(h, ()):
                if t in Ss and h != t:
                    k = (h, t) if h < t else (t, h)
                    pe.setdefault(k, []).append((h, r, t))
        merged = []
        for ts in pe.values():
            seen_t, uniq = set(), []
            for x in ts:
                if x not in seen_t:
                    seen_t.add(x)
                    uniq.append(x)
            h0, r0, t0 = uniq[0]
            rels = [{"r": _short_rel(rel_disp.get(r, r)), "full": rel_disp.get(r, r), "dir": 1 if h == h0 else -1} for h, r, t in uniq]
            merged.append((h0, r0, t0, rels))
        return merged

    E1 = induced(S1, out_e1, index["rel_display_a"])
    E2 = induced(S2, out_e2, index["rel_display_b"])
    sd1, sd2 = collections.Counter(), collections.Counter()
    for h, r, t, _ in E1:
        sd1[h] += 1; sd1[t] += 1
    for h, r, t, _ in E2:
        sd2[h] += 1; sd2[t] += 1

    orderA = sorted(S1, key=lambda x: (x != sa, -sd1[x], left_names.get(x, x)))
    orderB = sorted(S2, key=lambda x: (x != sb, -sd2[x], right_names.get(x, x)))
    Aidx = {e: i for i, e in enumerate(orderA)}
    nodes = []
    for e in orderA:
        d = sd1[e]
        nd = {"id": f"A{e}", "eid": e, "n": left_names.get(e, e), "s": "A", "d": d, "g": d1.get(e, 0),
              "r": 13.0 if e == sa else round(min(10.5, 4.0 + math.sqrt(d) * 1.45), 1),
              "lbl": (e == sa) or (d >= 3), "attrs": [[pk, v] for pk, v in index["attrs_a"].get(e, [])], "desc": ""}
        if e in index["trans"] and index["trans"][e] and index["trans"][e] != nd["n"]:
            nd["alt"] = index["trans"][e]
        nodes.append(nd)
    off = len(nodes)
    Bidx = {}
    for j, e in enumerate(orderB):
        d = sd2[e]
        nodes.append({"id": f"B{e}", "eid": e, "n": right_names.get(e, e), "s": "B", "d": d, "g": d2.get(e, 0),
                      "r": 13.0 if e == sb else round(min(10.5, 4.0 + math.sqrt(d) * 1.45), 1),
                      "lbl": (e == sb) or (d >= 3), "attrs": [[pk, v] for pk, v in index["attrs_b"].get(e, [])], "desc": ""})
        Bidx[e] = off + j

    align = []
    for e, i in Aidx.items():
        b = a2b.get(e)
        if b is not None and b in Bidx:
            sp = "train" if (e, b) in index["train_pairs"] else ("valid" if (e, b) in index["valid_pairs"] else "test")
            align.append({"a": i, "b": Bidx[b], "main": bool(e == sa and b == sb), "split": sp})
    for a in align:
        nodes[a["a"]]["al"] = a["b"]
        nodes[a["b"]]["al"] = a["a"]

    links = []
    for h, r, t, rels in E1:
        nm = index["rel_display_a"].get(r, r)
        links.append({"s": Aidx[h], "t": Aidx[t], "r": _short_rel(nm), "full": nm, "rels": rels})
    for h, r, t, rels in E2:
        nm = index["rel_display_b"].get(r, r)
        links.append({"s": Bidx[h], "t": Bidx[t], "r": _short_rel(nm), "full": nm, "rels": rels})

    la, lb = left_names.get(sa, sa), right_names.get(sb, sb)
    desc = (f"动态双图子图：<b>{html.escape(la)}</b> ↔ <b>{html.escape(lb)}</b>。左图 <b>{len(S1)}</b> 实体 / <b>{len(E1)}</b> 边，"
            f"右图 <b>{len(S2)}</b> 实体 / <b>{len(E2)}</b> 边，视野内含 <b>{len(align)}</b> 条对齐链接。")
    return {"nodes": nodes, "links": links, "align": align, "desc": desc, "seedA": sa, "seedB": sb, "n_align_total": len(a2b)}


# ---- 内置示例（读取仓库 data/ 下的公开数据集） ----
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def example_payload(name):
    """返回可直接用于 analyze 的 (files, mapping, task, dataset_name)。"""
    data_dir = os.path.join(ROOT, "data")
    files, mapping = [], {}
    if name == "fb15k237":
        d = os.path.join(data_dir, "FB15k-237")
        for sp in ("train", "valid", "test"):
            p = os.path.join(d, f"{sp}.txt")
            if os.path.exists(p):
                files.append({"name": f"{sp}.txt", "text": open(p, encoding="utf-8").read()})
                mapping[f"{sp}.txt"] = "lp_" + sp
        nm = os.path.join(data_dir, "FB15k_mid2name.txt")
        if os.path.exists(nm):
            files.append({"name": "names.tsv", "text": open(nm, encoding="utf-8").read()})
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
                files.append({"name": fn, "text": open(p, encoding="utf-8").read()})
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
