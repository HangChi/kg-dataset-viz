#!/usr/bin/env python3
"""通用流水线：分析 + TransE 嵌入 + 子图 + t-SNE，产出 out/<DS>/{base,scatter,transe_metrics}.json"""
from array import array
import html, json, os, sys, time, collections, math, random
import numpy as np
import networkx as nx
from sklearn.manifold import TSNE
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datasets import DATASETS
from kg_engine import (
    build_csr,
    compute_cardinality,
    compute_ccdf,
    compute_lp_diagnostics_vec,
    compute_schema_graph_vec,
    connected_components_sizes,
    count_duplicates,
    dedup_undirected_edges,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "out")

KEY = sys.argv[1]
BASE_ONLY = "--base-only" in sys.argv[2:]
CFG = DATASETS[KEY]
DS = os.path.join(DATA, CFG["dir"])
OUTD = os.path.join(OUT, KEY)
os.makedirs(OUTD, exist_ok=True)
random.seed(42)
rng = np.random.default_rng(42)

# ---------- 流式读取为紧凑 int32 数组（零百万级字符串元组开销） ----------
e2i_raw, i2e_raw = {}, []
r2i_raw, i2r_raw = {}, []

def load_split(split):
    hs, rs, ts = array("i"), array("i"), array("i")
    e_get = e2i_raw.get
    r_get = r2i_raw.get
    with open(os.path.join(DS, f"{split}.txt"), encoding="utf-8") as f:
        for line in f:
            s = line.rstrip("\r\n")
            if not s:
                continue
            parts = s.split("\t")
            if len(parts) < 3:
                continue
            h, r, t = parts[0], parts[1], parts[2]
            hi = e_get(h)
            if hi is None:
                hi = len(i2e_raw)
                e2i_raw[h] = hi
                i2e_raw.append(h)
            ri = r_get(r)
            if ri is None:
                ri = len(i2r_raw)
                r2i_raw[r] = ri
                i2r_raw.append(r)
            ti = e_get(t)
            if ti is None:
                ti = len(i2e_raw)
                e2i_raw[t] = ti
                i2e_raw.append(t)
            hs.append(hi)
            rs.append(ri)
            ts.append(ti)
    n = len(hs)
    if n == 0:
        return np.empty((0, 3), dtype=np.int32)
    arr = np.empty((n, 3), dtype=np.int32)
    arr[:, 0] = np.frombuffer(hs, dtype=np.int32)
    arr[:, 1] = np.frombuffer(rs, dtype=np.int32)
    arr[:, 2] = np.frombuffer(ts, dtype=np.int32)
    return arr

TR, VA, TE = load_split("train"), load_split("valid"), load_split("test")
NE, NR = len(i2e_raw), len(i2r_raw)
# 按字典序重排实体/关系 ID，保持确定性与既有产物兼容
e_ord = sorted(range(NE), key=i2e_raw.__getitem__)
r_ord = sorted(range(NR), key=i2r_raw.__getitem__)
ents = [i2e_raw[i] for i in e_ord]
rels = [i2r_raw[i] for i in r_ord]
e_map = np.empty(NE, dtype=np.int32)
e_map[e_ord] = np.arange(NE, dtype=np.int32)
r_map = np.empty(NR, dtype=np.int32)
r_map[r_ord] = np.arange(NR, dtype=np.int32)
for arr in (TR, VA, TE):
    if len(arr):
        arr[:, 0] = e_map[arr[:, 0]]
        arr[:, 1] = r_map[arr[:, 1]]
        arr[:, 2] = e_map[arr[:, 2]]
eidx = {e: i for i, e in enumerate(ents)}
ridx = {r: i for i, r in enumerate(rels)}
del e2i_raw, i2e_raw, r2i_raw, i2r_raw, e_ord, r_ord, e_map, r_map

non_empty = [a for a in (TR, VA, TE) if len(a)]
ALL = np.vstack(non_empty) if non_empty else np.empty((0, 3), dtype=np.int32)

names_path = os.path.join(DS, "names.json")
if os.path.exists(names_path):
    names = json.load(open(names_path, encoding="utf-8"))
elif CFG["family"] == "Freebase" and os.path.exists(os.path.join(DATA, "FB15k_mid2name.txt")):
    names = {}
    with open(os.path.join(DATA, "FB15k_mid2name.txt"), encoding="utf-8") as f:
        for l in f:
            p = l.rstrip("\n").split("\t")
            if len(p) >= 2:
                names[p[0]] = p[1].replace("_", " ").strip()
else:
    names = {}
defs_path = os.path.join(DS, "defs.json")
defs = json.load(open(defs_path, encoding="utf-8")) if os.path.exists(defs_path) else {}

def ename(e):
    return names.get(e, e)

def rshort(rel):
    seg = rel.split("/")[-1] or rel
    if CFG["family"] == "WordNet":
        return seg.lstrip("_")
    seg = seg.replace("_", " ")
    return seg[:28] + ("…" if len(seg) > 28 else "")

def gloss(rel):
    return CFG["gloss"].get(rel, rshort(rel))

# ---------- 度数 / 连通分量 / CCDF ----------
print(KEY, f"entities={NE} relations={NR} train={len(TR)} valid={len(VA)} test={len(TE)}")
deg_arr = (
    (np.bincount(ALL[:, 0], minlength=NE) + np.bincount(ALL[:, 2], minlength=NE)).astype(np.int32)
    if len(ALL) else np.zeros(NE, dtype=np.int32)
)
comp_sizes = connected_components_sizes(ALL, NE)
ccdf_arr = compute_ccdf(deg_arr)
maxd = int(deg_arr.max()) if NE else 0
max_deg_i = int(np.argmax(deg_arr)) if NE else 0
median_deg = int(np.sort(deg_arr)[NE // 2]) if NE else 0

# ---------- 关系频次 / 关系基数 ----------
rel_freq = np.bincount(TR[:, 1], minlength=NR) if len(TR) else np.zeros(NR, dtype=np.int64)
rel_freq_all = np.bincount(ALL[:, 1], minlength=NR) if len(ALL) else np.zeros(NR, dtype=np.int64)
top_r_idx = np.argsort(-rel_freq_all, kind="stable")[:16]
top_rels_data = [
    {"rel": rels[ri], "short": rshort(rels[ri]), "gloss": gloss(rels[ri]),
     "train": int(rel_freq[ri]), "all": int(rel_freq_all[ri])}
    for ri in top_r_idx.tolist()
]
card_stats = compute_cardinality(TR, NE, NR)

# ---------- 质量检查（向量化） ----------
dup_cross = count_duplicates(ALL)
sl_mask = (ALL[:, 0] == ALL[:, 2]) if len(ALL) else np.zeros(0, dtype=bool)
self_loops = int(sl_mask.sum())
self_loop_by_rel = collections.Counter()
if self_loops:
    sl_r, sl_c = np.unique(ALL[sl_mask, 1], return_counts=True)
    for ri, ci in zip(sl_r.tolist(), sl_c.tolist()):
        self_loop_by_rel[rels[ri]] = int(ci)

tr_seen_e = np.zeros(NE, dtype=bool)
if len(TR):
    tr_seen_e[TR[:, 0]] = True
    tr_seen_e[TR[:, 2]] = True
te_seen_e = np.zeros(NE, dtype=bool)
if len(TE):
    te_seen_e[TE[:, 0]] = True
    te_seen_e[TE[:, 2]] = True
test_unseen_e = int((te_seen_e & (~tr_seen_e)).sum())
test_unseen_triples = int(((~tr_seen_e[TE[:, 0]]) | (~tr_seen_e[TE[:, 2]])).sum()) if len(TE) else 0

tr_seen_r = np.zeros(NR, dtype=bool)
if len(TR):
    tr_seen_r[TR[:, 1]] = True
te_seen_r = np.zeros(NR, dtype=bool)
if len(TE):
    te_seen_r[TE[:, 1]] = True
test_rel_n = int(te_seen_r.sum())
rel_test_unseen = int((te_seen_r & (~tr_seen_r)).sum())
deg1 = int((deg_arr == 1).sum())

# ---------- 泄漏量化 / 关系语义模式 / 出入度不对称 ----------
diagnostics = compute_lp_diagnostics_vec(TR, TE, ALL, NE, NR, ents, rels, gloss, ename)

top_e_idx = np.argsort(-deg_arr, kind="stable")[:14]
top_ents_data = [{"name": ename(ents[i]), "mid": ents[i], "deg": int(deg_arr[i])} for i in top_e_idx.tolist()]

splits = [
    {"name": "Train", "n": len(TR), "c": "var(--s1)"},
    {"name": "Valid", "n": len(VA), "c": "var(--s2)"},
    {"name": "Test", "n": len(TE), "c": "var(--s3)"},
]

# 自环示例（最多 3 个不同关系）
sl_examples = [html.escape(gloss(r)) for r, _ in self_loop_by_rel.most_common(3)]
sl_note = ("，如 " + "、".join(sl_examples)) if sl_examples else ""

tri_total = len(ALL)

def check_items():
    dup_note = "；三个划分内与划分间均无重复三元组" if dup_cross == 0 else ""
    items = [
        {"cls": "", "html": f"<b>{NE:,}</b> 个实体、<b>{NR:,}</b> 个关系、<b>{tri_total:,}</b> 条三元组{dup_note}"},
        {"cls": "", "html": f"连通分量 <b>{len(comp_sizes)}</b> 个，最大分量 <b>{comp_sizes[0]:,}</b> 个实体（占 <b>{round(100*comp_sizes[0]/NE,1)}%</b>）" + (f"<small>其余分量合计 {NE-comp_sizes[0]:,} 个节点</small>" if comp_sizes[0] < NE else "")},
    ]
    if dup_cross:
        items.append({"cls": "warn", "html": f"重复三元组 <b>{dup_cross:,}</b> 条<small>同一三元组出现在多个划分或同一划分内多次</small>"})
    if self_loops:
        items.append({"cls": "warn", "html": f"自环三元组 <b>{self_loops:,}</b> 条{sl_note}<small>头尾为同一实体，TransE 会给出「r ≈ 0」的退化解</small>"})
    else:
        items.append({"cls": "", "html": "没有自环三元组（h = t）"})
    items.append({"cls": "warn" if deg1 else "", "html": f"度数为 1 的悬挂实体 <b>{deg1:,}</b> 个<small>训练信号极少，链路预测时往往是难点</small>"})
    if test_unseen_e:
        items.append({"cls": "warn", "html": f"test 中出现但 train 未见过的实体 <b>{test_unseen_e:,}</b> 个，涉及 <b>{test_unseen_triples:,}</b> 条三元组<small>直推式（transductive）模型只能靠邻居猜，细分评测常把它们单列</small>"})
    else:
        items.append({"cls": "", "html": "test 中所有实体都在 train 中出现过（无实体冷启动）"})
    if rel_test_unseen:
        items.append({"cls": "warn", "html": f"test 中出现但 train 未见过的关系 <b>{rel_test_unseen:,}</b> 个（test 共涉及 {test_rel_n:,} 个关系）"})
    else:
        items.append({"cls": "", "html": f"test 涉及的 <b>{test_rel_n:,}</b> 个关系在 train 中全部出现，无「关系冷启动」"})
    lk = diagnostics["leakage"]
    if lk["available"]:
        warn_lk = lk["rev_pct"] >= 10 or lk["same_pct"] >= 15
        items.append({"cls": "warn" if warn_lk else "", "html": f"test 实体对泄漏：逆向 (t, h) 在 train 出现占 <b>{lk['rev_pct']}%</b>，同向 (h, t) 占 <b>{lk['same_pct']}%</b><small>合计 {lk['either_pct']}%（{lk['either_hit']:,}/{lk['test_n']:,}）的测试三元组两端已在 train 直接相连</small>"})
    return items

# ---------- 通用子图抽取（基于 CSR，O(|S|·deg) 而非全图扫描） ----------
out_ptr, out_dst, out_rel, in_ptr, in_dst, in_rel = build_csr(TR, NE)

HUB_CAP = max(80, int(np.percentile(deg_arr, 99.5)))
seed = CFG["seed"]
assert seed in eidx, f"seed {seed} not found"
seed_i = eidx[seed]

def nbrs_i(u):
    s1, e1 = int(out_ptr[u]), int(out_ptr[u + 1])
    s2, e2 = int(in_ptr[u]), int(in_ptr[u + 1])
    out = [(int(out_rel[k]), int(out_dst[k]), 1) for k in range(s1, e1)]
    out.extend((int(in_rel[k]), int(in_dst[k]), -1) for k in range(s2, e2))
    return out

def induced_train_edges(S_ids):
    edges = []
    for u in sorted(S_ids):
        s1, e1 = int(out_ptr[u]), int(out_ptr[u + 1])
        hu = ents[u]
        for k in range(s1, e1):
            v = int(out_dst[k])
            if v in S_ids and u != v:
                edges.append((hu, rels[int(out_rel[k])], ents[v]))
    return edges

def build_sub(seed_idx, max_nodes=150):
    S = {seed_idx}
    byrel = collections.defaultdict(list)
    for r, o, d in nbrs_i(seed_idx):
        if o != seed_idx and int(deg_arr[o]) <= HUB_CAP:
            byrel[r].append(o)
    l1 = []
    for r, lst in byrel.items():
        lst = sorted(set(lst), key=lambda x: (-int(deg_arr[x]), x))
        l1 += lst[:8]
    l1 = sorted(set(l1), key=lambda x: (-int(deg_arr[x]), x))[:32]
    for o in l1:
        S.add(o)
    hop = {ents[seed_idx]: 0}
    for o in l1:
        hop.setdefault(ents[o], 1)

    # 2 跳起逐层扩展（对树状稀疏图如 WN18RR / WN18 自动延展至 3–4 跳以达到目标规模）
    frontier = list(l1)
    depth = 2
    while len(S) < max_nodes and frontier and depth <= 4:
        cand = collections.Counter()
        for o in frontier:
            for r, x, d in nbrs_i(o):
                if x not in S and x != seed_idx and int(deg_arr[x]) <= HUB_CAP:
                    cand[x] += 1
        if not cand:
            break
        need = max_nodes - len(S)
        nxt = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -int(deg_arr[kv[0]]), kv[0]))[:need]]
        for x in nxt:
            S.add(x)
            hop.setdefault(ents[x], min(depth, 3))
        frontier = nxt
        depth += 1

    edges = induced_train_edges(S)
    return S, {ents[u] for u in S}, hop, edges

sub_ids, sub_set, hop, sel_edges = build_sub(seed_i, CFG.get("max_nodes", 150))

MAX_DISPLAY_LINKS = 680

def merge_parallel_edges(triples_list, gloss_fn, priority_ents=None, max_links=MAX_DISPLAY_LINKS):
    grouped = collections.OrderedDict()
    for h, r, t in triples_list:
        if h == t:
            continue
        key = (h, t) if h < t else (t, h)
        grouped.setdefault(key, []).append((h, r, t))
    merged = []
    for key, ts in grouped.items():
        seen_t = set()
        uniq = []
        for x in ts:
            if x not in seen_t:
                seen_t.add(x)
                uniq.append(x)
        h0, r0, t0 = uniq[0]
        rels_out = [{"r": gloss_fn(r), "full": r, "dir": 1 if h == h0 else -1} for h, r, t in uniq]
        merged.append((h0, r0, t0, rels_out))
    if max_links and len(merged) > max_links:
        pri = priority_ents or set()
        merged.sort(key=lambda x: (
            -((1 if x[0] in pri else 0) + (1 if x[2] in pri else 0)),
            -len(x[3]),
            x[0], x[2],
        ))
        merged = merged[:max_links]
    return merged

def collect_eval_links(S_ids, nidx_map, gloss_fn, limit=80):
    in_S = np.zeros(NE, dtype=bool)
    if S_ids:
        in_S[list(S_ids)] = True
    out = []
    seen_e = set()
    for sp_name, sp_arr in (("test", TE), ("valid", VA)):
        if len(sp_arr) == 0:
            continue
        m = in_S[sp_arr[:, 0]] & in_S[sp_arr[:, 2]] & (sp_arr[:, 0] != sp_arr[:, 2])
        if not m.any():
            continue
        for h_i, r_i, t_i in sp_arr[m].tolist():
            key = (h_i, r_i, t_i)
            if key not in seen_e:
                seen_e.add(key)
                h_s, r_s, t_s = ents[h_i], rels[r_i], ents[t_i]
                out.append({"s": nidx_map[h_s], "t": nidx_map[t_s], "r": gloss_fn(r_s), "full": r_s, "split": sp_name})
                if len(out) >= limit:
                    return out
    return out

merged_edges = merge_parallel_edges(sel_edges, gloss, priority_ents={seed})
SG = nx.Graph(); SG.add_nodes_from(sub_set)
for h, r, t, _ in merged_edges:
    SG.add_edge(h, t)
comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.0), key=len, reverse=True)
comm_of = {e: ci for ci, c in enumerate(comms) for e in c}

if CFG.get("special") == "nolan":
    # FB15k / FB15k-237：「诺兰电影子图 + 关联扩展」，规模扩展至 ~150 节点便于看清多社区协作网络
    R_DIRECT = "/film/director/film"
    R_ACTOR = "/film/actor/film./film/performance/film"
    R_GENRE = "/film/film/genre"
    R_COUNTRY = "/film/film/country"
    R_MUSIC = "/film/film/music"
    R_WRITER = "/film/film/written_by"
    R_AWARD = "/award/award_winning_work/awards_won./award/award_honor/award"
    TYPES = {"导演": "#111827", "电影": "#1d4ed8", "演员": "#0f766e", "类型": "#7c3aed",
             "国家": "#be185d", "主创": "#64748b", "奖项": "#d97706", "关联扩展": "#0284c7"}
    seed = "/m/0184dt"
    seed_i = eidx[seed]
    def _out_of(ui):
        s1, e1 = int(out_ptr[ui]), int(out_ptr[ui + 1])
        return [(rels[int(out_rel[k])], ents[int(out_dst[k])]) for k in range(s1, e1)]
    def _in_of(ui):
        s2, e2 = int(in_ptr[ui]), int(in_ptr[ui + 1])
        return [(rels[int(in_rel[k])], ents[int(in_dst[k])]) for k in range(s2, e2)]
    films = [t for r, t in _out_of(seed_i) if r == R_DIRECT]
    e_type = {seed: "导演"}; sel = []
    for f in films:
        e_type[f] = "电影"; sel.append((seed, R_DIRECT, f))
        fi = eidx[f]
        f_out = _out_of(fi)
        for r, t in f_out:
            if r == R_GENRE: e_type.setdefault(t, "类型"); sel.append((f, r, t))
            elif r == R_COUNTRY: e_type.setdefault(t, "国家"); sel.append((f, r, t))
            elif r in (R_MUSIC, R_WRITER): e_type.setdefault(t, "主创"); sel.append((f, r, t))
        for a in sorted([t for r, t in f_out if r == R_AWARD and t not in e_type], key=lambda x: -int(deg_arr[eidx[x]]))[:4]:
            e_type[a] = "奖项"; sel.append((f, R_AWARD, a))
        for r, h in _in_of(fi):
            if r == R_ACTOR: e_type[h] = "演员"; sel.append((h, r, f))
    # 向外扩 1 跳关联实体（优先与多位诺兰电影演员/主创共同相连的作品或人物，避开巨型枢纽）
    target_nolan = CFG.get("max_nodes", 150)
    if len(e_type) < target_nolan:
        cand_ext = collections.Counter()
        core_actors = [e for e, t in e_type.items() if t in ("电影", "演员", "主创", "导演")]
        for e in core_actors:
            ui = eidx[e]
            for r, o, _ in nbrs_i(ui):
                oe = ents[o]
                if oe not in e_type and int(deg_arr[o]) <= HUB_CAP:
                    cand_ext[oe] += 1
        need = target_nolan - len(e_type)
        for oe, _ in sorted(cand_ext.items(), key=lambda kv: (-kv[1], -int(deg_arr[eidx[kv[0]]]), kv[0]))[:need]:
            e_type[oe] = "关联扩展"
    sub_set = set(e_type)
    sub_ids = {eidx[e] for e in sub_set}
    # 保留子图内节点间平行/逆向边（以诺兰及执导电影为优先做边预算保护，防止超稠密卡顿）
    extra = induced_train_edges(sub_ids)
    merged_edges = merge_parallel_edges(sel + extra, lambda r: CFG["gloss"].get(r, rshort(r)), priority_ents={seed, *films})
    SG = nx.Graph(); SG.add_nodes_from(sub_set)
    for h, r, t, _ in merged_edges: SG.add_edge(h, t)
    comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.2), key=len, reverse=True)
    comm_of = {e: ci for ci, c in enumerate(comms) for e in c}
    TYPE_ORDER = list(TYPES.keys())
    node_list = sorted(sub_set, key=lambda e: (TYPE_ORDER.index(e_type[e]), -SG.degree(e), ename(e)))
    nidx = {e: i for i, e in enumerate(node_list)}
    top_deg_lbl = set(sorted(sub_set, key=lambda e: -SG.degree(e))[:22])
    nodes = []
    for e in node_list:
        t = e_type[e]; d = SG.degree(e)
        r = 13.0 if t == "导演" else (10.0 if t == "电影" else round(min(10.5, 4.2 + math.sqrt(d) * 1.05), 1))
        lbl = t in ("导演", "电影", "国家") or (e in top_deg_lbl)
        nd = {"id": e, "n": ename(e), "t": t, "c": comm_of.get(e, 0), "d": d, "g": int(deg_arr[eidx[e]]), "r": r, "lbl": lbl}
        if e in defs: nd["def"] = defs[e][1]
        nodes.append(nd)
    links = [{"s": nidx[h], "t": nidx[t], "r": CFG["gloss"].get(r, rshort(r)), "rt": r, "full": r, "rels": rs} for h, r, t, rs in merged_edges]
    eval_links = collect_eval_links(sub_ids, nidx, lambda r: CFG["gloss"].get(r, rshort(r)))
    raw_tri_cnt = sum(len(l["rels"]) for l in links)
    used_types = {e_type[e] for e in node_list}
    graph_types = [{"name": k, "color": v} for k, v in TYPES.items() if k in used_types]
    comm_sizes = [len(c) for c in comms]
    graph_desc = (f"种子实体是 <b>Christopher Nolan</b>：取他执导的 {len(films)} 部电影与一跳主创/演员/类型/奖项，再按共现关联向外扩 1 跳，"
                  f"得到 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tri_cnt}</b> 条训练集三元组，悬停或点击可看全部平行/逆向关系）、"
                  f"<b>{len(comms)}</b> 个 Louvain 社区"
                  + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边可叠加查看。" if eval_links else "。"))
else:
    TYPE_ORDER = ["中心实体", "1 跳邻居", "2 跳邻居", "3+ 跳扩展"]
    TYPE_COLS = ["#111827", "#1d4ed8", "#0f766e", "#7c3aed"]
    def etype(e):
        return min(3, hop.get(e, 2))
    node_list = sorted(sub_set, key=lambda e: (etype(e), -SG.degree(e), ename(e)))
    nidx = {e: i for i, e in enumerate(node_list)}
    top_deg_lbl = set(sorted(sub_set, key=lambda e: -SG.degree(e))[:24])
    nodes = []
    for e in node_list:
        t = etype(e)
        d = SG.degree(e)
        r = 13.0 if t == 0 else min(10.5, 4.0 + math.sqrt(d) * 1.35)
        lbl = (t == 0) or (t == 1 and d >= 2) or (e in top_deg_lbl)
        nd = {"id": e, "n": ename(e), "t": TYPE_ORDER[t], "c": comm_of.get(e, 0),
              "d": d, "g": int(deg_arr[eidx[e]]), "r": round(r, 1), "lbl": lbl}
        if e in defs:
            nd["def"] = defs[e][1]
        nodes.append(nd)
    links = [{"s": nidx[h], "t": nidx[t], "r": gloss(r), "rt": r, "full": r, "rels": rs} for h, r, t, rs in merged_edges]
    eval_links = collect_eval_links(sub_ids, nidx, gloss)
    raw_tri_cnt = sum(len(l["rels"]) for l in links)
    max_hop_used = max((etype(e) for e in node_list), default=2)
    graph_types = [{"name": TYPE_ORDER[i], "color": TYPE_COLS[i]} for i in range(max_hop_used + 1)]
    comm_sizes = [len(c) for c in comms]
    hop_phrase = "并逐层延展至 3 跳" if max_hop_used >= 3 else "再向外扩一跳"
    graph_desc = (f"种子实体是 <b>{html.escape(CFG['seed_name'])}</b>：先取它的一跳邻居（按关系类型抽取、避开巨型枢纽），"
                  f"{hop_phrase}，得到 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tri_cnt}</b> 条训练集三元组，悬停或点击可看全部平行/逆向关系）、"
                  f"<b>{len(comms)}</b> 个 Louvain 社区"
                  + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边可叠加查看。" if eval_links else "。"))

print(f"subgraph: nodes={len(nodes)} links={len(links)} comms={len(comms)} hubcap={HUB_CAP}",
      collections.Counter(n["t"] for n in nodes))

# ---------- 组装并写入 base.json ----------
named_cnt = sum(1 for e in ents if e in names and names[e] != e) or NE
min_rel_n = int(rel_freq[rel_freq > 0].min()) if (rel_freq > 0).any() else 0

base = {
    "meta": {
        "dataset": KEY, "source": CFG["source"], "paper": CFG["paper"], "family": CFG["family"],
        "entities": NE, "relations": NR,
        "triples": {"train": len(TR), "valid": len(VA), "test": len(TE)},
        "avg_degree": round(float(deg_arr.sum()) / max(1, NE), 2),
        "median_degree": median_deg,
        "max_degree": maxd,
        "max_degree_ent": ename(ents[max_deg_i]) if NE else "",
        "named": named_cnt,
        "ent_note": CFG["ent_note"], "rel_note": CFG["rel_note"],
        "rel_cap": CFG["rel_cap"], "deg_cap": CFG["deg_cap"], "ent_cap": CFG["ent_cap"],
        "scatter_desc": CFG["scatter_desc"],
        "foot": CFG["foot"].format(tri=f"{tri_total:,}"),
        "has_defs": bool(defs),
    },
    "splits": splits,
    "relations": {"top": top_rels_data, "cardinality": card_stats,
                  "max_rel": {"gloss": top_rels_data[0]["gloss"], "n": top_rels_data[0]["all"]},
                  "min_rel_n": min_rel_n},
    "degree": {"ccdf": ccdf_arr},
    "top_entities": top_ents_data,
    "components": {"count": len(comp_sizes), "largest": comp_sizes[0],
                   "largest_pct": round(100 * comp_sizes[0] / NE, 1), "sizes": comp_sizes[:6]},
    "checks": {"items": check_items(), "dup_cross_split": dup_cross, "self_loops": self_loops,
               "deg1_entities": deg1, "test_unseen_entities": test_unseen_e,
               "test_unseen_triples": test_unseen_triples, "test_unseen_relations": rel_test_unseen,
               "test_relations": test_rel_n},
    "diagnostics": diagnostics,
    "schema_graph": compute_schema_graph_vec(TR, NE, NR, rels, gloss, max_rels=26, max_edges=64),
    "graph": {"nodes": nodes, "links": links, "eval_links": eval_links, "seed": seed, "seed_name": CFG["seed_name"],
              "desc": graph_desc, "types": graph_types, "n_comms": len(comms),
              "comm_sizes": comm_sizes},
}
json.dump(base, open(os.path.join(OUTD, "base.json"), "w", encoding="utf-8"), ensure_ascii=False)
if BASE_ONLY:
    print("DONE (base-only)", KEY)
    sys.exit(0)

# ---------- TransE ----------
D = CFG.get("dim", 100)
MARGIN = 1.0; LR = 0.05; BATCH = 4096
EPOCHS = CFG.get("epochs", 100)
scale = 6 / np.sqrt(D)
E = rng.uniform(-scale, scale, (NE, D)).astype(np.float32)
R = rng.uniform(-scale, scale, (NR, D)).astype(np.float32)
E2 = np.zeros_like(E); R2 = np.zeros_like(R)
eps = 1e-8
t0 = time.time()
for ep in range(EPOCHS):
    perm = rng.permutation(len(TR))
    for b in range(0, len(TR), BATCH):
        idx = perm[b:b + BATCH]
        h = TR[idx, 0]; r = TR[idx, 1]; t = TR[idx, 2]
        flip = rng.random(len(idx)) < 0.5
        neg = rng.integers(0, NE, len(idx), dtype=np.int32)
        hh0 = np.where(flip, neg, h); tt0 = np.where(flip, t, neg)
        pos = E[h] + R[r] - E[t]
        negd = E[hh0] + R[r] - E[tt0]
        sp = np.sqrt((pos * pos).sum(1) + eps); sn = np.sqrt((negd * negd).sum(1) + eps)
        active = (MARGIN + sp - sn) > 0
        if active.any():
            ia = np.where(active)[0]
            hh, rr, tt = h[ia], r[ia], t[ia]
            fl = flip[ia]; nh = hh0[ia]; nt = tt0[ia]
            a = pos[ia] / sp[ia, None]; b_ = negd[ia] / sn[ia, None]
            # 关系：正负样本共用，梯度 a - b
            rg = a - b_
            np.add.at(R2, rr, rg * rg); np.add.at(R, rr, -LR * rg / (np.sqrt(R2[rr]) + eps))
            # 正样本头/尾：梯度 +a / -a
            np.add.at(E2, hh, a * a); np.add.at(E, hh, -LR * a / (np.sqrt(E2[hh]) + eps))
            np.add.at(E2, tt, a * a); np.add.at(E, tt, +LR * a / (np.sqrt(E2[tt]) + eps))
            # 负样本被替换的那一端：头替换时梯度 -b（步长 +LR*b），尾替换时梯度 +b（步长 -LR*b）
            ih = nh[fl]; bh = b_[fl]
            it = nt[~fl]; bt = b_[~fl]
            if len(ih):
                np.add.at(E2, ih, bh * bh); np.add.at(E, ih, +LR * bh / (np.sqrt(E2[ih]) + eps))
            if len(it):
                np.add.at(E2, it, bt * bt); np.add.at(E, it, -LR * bt / (np.sqrt(E2[it]) + eps))
    E /= (np.linalg.norm(E, axis=1, keepdims=True) + 1e-12)
    if (ep + 1) % 10 == 0:
        print(f"epoch {ep+1}/{EPOCHS}  {time.time()-t0:.1f}s")
print("train done", round(time.time() - t0, 1), "s")

# ---------- 批量矩阵过滤评测（仅按需索引评测集涉及的过滤表，省去百万级字典开销） ----------
def evaluate(triples, n_eval=1000, seed=0, batch_size=128):
    rs = np.random.default_rng(seed)
    pick = rs.choice(len(triples), min(n_eval, len(triples)), replace=False)
    eval_tr = triples[pick]
    # 仅针对评测查询构建 (h,r)->tails 与 (r,t)->heads 过滤表
    hr_q = np.unique(eval_tr[:, 0].astype(np.int64) * NR + eval_tr[:, 1].astype(np.int64))
    rt_q = np.unique(eval_tr[:, 1].astype(np.int64) * NE + eval_tr[:, 2].astype(np.int64))
    all_hr = ALL[:, 0].astype(np.int64) * NR + ALL[:, 1].astype(np.int64)
    all_rt = ALL[:, 1].astype(np.int64) * NE + ALL[:, 2].astype(np.int64)
    pos_hr = np.searchsorted(hr_q, all_hr)
    m_hr = (pos_hr < len(hr_q)) & (hr_q[np.minimum(pos_hr, len(hr_q) - 1)] == all_hr)
    true_tails = collections.defaultdict(list)
    for h_i, r_i, t_i in ALL[m_hr].tolist():
        true_tails[(h_i, r_i)].append(t_i)
    pos_rt = np.searchsorted(rt_q, all_rt)
    m_rt = (pos_rt < len(rt_q)) & (rt_q[np.minimum(pos_rt, len(rt_q) - 1)] == all_rt)
    true_heads = collections.defaultdict(list)
    for h_i, r_i, t_i in ALL[m_rt].tolist():
        true_heads[(r_i, t_i)].append(h_i)

    E2n = (E * E).sum(1)
    ranks_t, ranks_h = [], []
    for b in range(0, len(eval_tr), batch_size):
        chunk = eval_tr[b:b + batch_size]
        hs, rs_, ts = chunk[:, 0], chunk[:, 1], chunk[:, 2]
        # Tail prediction: Q = E[h] + R[r]
        Qt = E[hs] + R[rs_]
        sc_t = (Qt * Qt).sum(1, keepdims=True) + E2n[None, :] - 2.0 * (Qt @ E.T)
        for j in range(len(chunk)):
            h_i, r_i, t_i = int(hs[j]), int(rs_[j]), int(ts[j])
            row = sc_t[j]
            target = row[t_i]
            filt = [x for x in true_tails[(h_i, r_i)] if x != t_i]
            if filt:
                row[filt] = np.inf
            ranks_t.append(int((row < target).sum()) + 1)
        # Head prediction: Q = E[t] - R[r]
        Qh = E[ts] - R[rs_]
        sc_h = (Qh * Qh).sum(1, keepdims=True) + E2n[None, :] - 2.0 * (Qh @ E.T)
        for j in range(len(chunk)):
            h_i, r_i, t_i = int(hs[j]), int(rs_[j]), int(ts[j])
            row = sc_h[j]
            target = row[h_i]
            filt = [x for x in true_heads[(r_i, t_i)] if x != h_i]
            if filt:
                row[filt] = np.inf
            ranks_h.append(int((row < target).sum()) + 1)
    ranks = np.array(ranks_t + ranks_h)
    return {"MRR": float((1.0 / ranks).mean()), "Hits@1": float((ranks <= 1).mean()),
            "Hits@3": float((ranks <= 3).mean()), "Hits@10": float((ranks <= 10).mean()), "n": len(ranks)}

t1 = time.time()
metrics = evaluate(VA, n_eval=1000)
print("valid metrics:", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics.items()}, round(time.time() - t1, 1), "s")

# ---------- 全图 Louvain 社区（超百万唯一无向边自动抽核心子图防卡顿） ----------
deg_tr = (
    (np.bincount(TR[:, 0], minlength=NE) + np.bincount(TR[:, 2], minlength=NE)).astype(np.int32)
    if len(TR) else np.zeros(NE, dtype=np.int32)
)
u_all, v_all = dedup_undirected_edges(TR, NE)
c_of = np.full(NE, -1, dtype=np.int32)
if len(u_all) <= 1_200_000:
    Gl = nx.Graph()
    Gl.add_nodes_from(range(NE))
    Gl.add_edges_from(zip(u_all.tolist(), v_all.tolist()))
    comms_all = sorted(nx.community.louvain_communities(Gl, seed=42, resolution=1.0), key=len, reverse=True)
    for ci, c in enumerate(comms_all):
        for x in c:
            c_of[x] = ci
else:
    core_k = min(NE, 60_000)
    core_nodes = np.argsort(-deg_tr)[:core_k]
    core_mask = np.zeros(NE, dtype=bool)
    core_mask[core_nodes] = True
    cu, cv = dedup_undirected_edges(TR, NE, keep_mask=core_mask)
    Gl = nx.Graph()
    Gl.add_nodes_from(core_nodes.tolist())
    Gl.add_edges_from(zip(cu.tolist(), cv.tolist()))
    comms_all = sorted(nx.community.louvain_communities(Gl, seed=42, resolution=1.0), key=len, reverse=True)
    for ci, c in enumerate(comms_all):
        for x in c:
            c_of[x] = ci
    del cu, cv
del u_all, v_all
print("louvain:", len(comms_all), "top", [len(c) for c in comms_all[:10]])

TOPN = min(8, len(comms_all))
c_of_vis = np.where((c_of >= 0) & (c_of < TOPN), c_of, -1)
comm_names = {}
for ci in range(TOPN):
    mem = np.where(c_of == ci)[0]
    top = sorted(mem.tolist(), key=lambda x: -int(deg_tr[x]))[:2]
    nm = " · ".join(ename(ents[x])[:22] for x in top)
    comm_names[ci] = nm[:48] + ("…" if len(nm) > 48 else "")
    print(" community", ci, len(mem), "->", comm_names[ci])

# ---------- 采样 + t-SNE ----------
rng2 = np.random.default_rng(7)
sample = []; per = 140
for ci in range(TOPN):
    mem = np.where(c_of == ci)[0]
    if len(mem) <= per:
        sample.extend(mem.tolist())
    else:
        top = sorted(mem.tolist(), key=lambda x: -int(deg_tr[x]))[: per // 2]
        top_set = set(top)
        rest = [x for x in mem.tolist() if x not in top_set]
        sample.extend(top + list(rng2.choice(rest, per - len(top), replace=False)))
rest_c = np.where((c_of >= TOPN) | (c_of < 0))[0]
if len(rest_c):
    sample.extend(rng2.choice(rest_c, min(80, len(rest_c)), replace=False).tolist())
sample = np.array(sorted(set(sample)), dtype=np.int64)
print("tsne sample:", len(sample))
Y = TSNE(n_components=2, perplexity=30, init="pca", learning_rate="auto", random_state=42, max_iter=750).fit_transform(E[sample].copy())
Y = (Y - Y.min(0)) / (Y.max(0) - Y.min(0) + 1e-9)
Es = E[sample]
En = Es / (np.linalg.norm(Es, axis=1, keepdims=True) + 1e-12)
sim_mat = En @ En.T
np.fill_diagonal(sim_mat, -2.0)
nn_k = min(5, max(0, len(sample) - 1))
nn_idx = np.argsort(-sim_mat, axis=1)[:, :nn_k] if nn_k else np.empty((len(sample), 0), dtype=np.int64)
points = [{"x": round(float(Y[k, 0]), 4), "y": round(float(Y[k, 1]), 4),
           "c": int(c_of_vis[ei]), "d": int(deg_tr[ei]), "n": ename(ents[ei]), "m": ents[ei],
           "nn": [int(j) for j in nn_idx[k]]}
          for k, ei in enumerate(sample)]
scatter = {"points": points,
           "comms": [{"id": i, "name": comm_names[i], "size": len(comms_all[i])} for i in range(TOPN)],
           "perplexity": 30, "dim": D, "topn": TOPN, "per": per, "rest": 80}

# ---------- 写入嵌入产物 ----------
json.dump(scatter, open(os.path.join(OUTD, "scatter.json"), "w", encoding="utf-8"), ensure_ascii=False)
json.dump({"metrics": metrics, "dim": D, "epochs": EPOCHS, "margin": MARGIN,
           "neg": "uniform, 1 neg/triple, 50% head / 50% tail"},
          open(os.path.join(OUTD, "transe_metrics.json"), "w", encoding="utf-8"), ensure_ascii=False)
np.savez_compressed(os.path.join(OUTD, "emb.npz"), E=E, R=R, ents=np.array(ents), rels=np.array(rels))
print("DONE", KEY, "total", round(time.time() - t0, 1), "s")
