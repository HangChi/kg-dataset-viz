#!/usr/bin/env python3
"""通用流水线：分析 + TransE 嵌入 + 子图 + t-SNE，产出 out/<DS>/{base,scatter,transe_metrics}.json"""
import html, json, os, sys, time, collections, math, random
import numpy as np
import networkx as nx
from sklearn.manifold import TSNE
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datasets import DATASETS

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

# ---------- 读取 ----------
def load(split):
    with open(os.path.join(DS, f"{split}.txt"), encoding="utf-8") as f:
        return [tuple(l.rstrip("\n").split("\t")) for l in f if l.strip()]

train, valid, test = load("train"), load("valid"), load("test")
all_triples = train + valid + test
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

# ---------- 度数 / 连通分量 ----------
deg = collections.Counter()
for h, r, t in all_triples:
    deg[h] += 1; deg[t] += 1
for e in {e for h, r, t in all_triples for e in (h, t)}:
    deg.setdefault(e, 0)

ents = sorted(deg.keys())
rels = sorted({r for h, r, t in all_triples})
NE, NR = len(ents), len(rels)
print(KEY, f"entities={NE} relations={NR} train={len(train)} valid={len(valid)} test={len(test)}")

G = nx.Graph(); G.add_nodes_from(ents)
for h, r, t in all_triples:
    if h != t:
        G.add_edge(h, t)
comps = sorted(nx.connected_components(G), key=len, reverse=True)
comp_sizes = [len(c) for c in comps]

# 度分布 CCDF
dc = collections.Counter(deg.values())
maxd = max(deg.values()); tot = NE
surv = 0; arr = []
for k in range(maxd, 0, -1):
    surv += dc.get(k, 0)
    if k <= 40 or k % 10 == 0 or k == maxd:
        arr.append({"k": k, "p": round(surv / tot, 6)})
arr.reverse()

# ---------- 关系频次 ----------
rel_freq = collections.Counter(r for h, r, t in train)
rel_freq_all = collections.Counter(r for h, r, t in all_triples)
top_rels = sorted(rel_freq_all.items(), key=lambda x: -x[1])[:16]
top_rels_data = [{"rel": r, "short": rshort(r), "gloss": gloss(r),
                  "train": rel_freq[r], "all": rel_freq_all[r]} for r, _ in top_rels]

# ---------- 关系基数 ----------
counts = collections.Counter()
for r in rels:
    tr = [(h, t) for h, rr, t in train if rr == r]
    n = len(tr)
    if n == 0:
        continue
    nh = len({h for h, _ in tr}); nt = len({t for _, t in tr})
    c = ("1-1" if n / nh < 1.5 else "1-N") if n / nt < 1.5 else ("N-1" if n / nh < 1.5 else "N-N")
    counts[c] += 1
card_stats = [{"type": k, "rels": counts.get(k, 0)} for k in ["1-1", "1-N", "N-1", "N-N"]]

# ---------- 质量检查 ----------
seen = set(); dup_cross = 0
for s in (train, valid, test):
    for x in s:
        if x in seen: dup_cross += 1
        seen.add(x)
self_loops = sum(1 for h, r, t in all_triples if h == t)
self_loop_by_rel = collections.Counter(r for h, r, t in all_triples if h == t)
train_e = {e for h, r, t in train for e in (h, t)}
test_e = {e for h, r, t in test for e in (h, t)}
test_unseen_e = len(test_e - train_e)
test_unseen_triples = sum(1 for h, r, t in test if h not in train_e or t not in train_e)
test_rel_set = {r for h, r, t in test}
test_rel_n = len(test_rel_set)
rel_test_unseen = len(test_rel_set - {r for h, r, t in train})
deg1 = sum(1 for e in ents if deg[e] == 1)

# ---------- 泄漏量化 / 关系语义模式 / 出入度不对称 ----------
def compute_lp_diagnostics(train_t, test_t, all_t, ents_list, rel_gloss_fn, ent_name_fn):
    # 1) 测试集实体对泄漏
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

    # 2) 关系语义模式（基于训练集非自环边）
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
            in_inv.add(r1); in_inv.add(r2)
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

    # 3) 出度 / 入度不对称
    out_d = collections.Counter()
    in_d = collections.Counter()
    r_heads = collections.defaultdict(set)
    r_tails = collections.defaultdict(set)
    r_cnt = collections.Counter()
    for h, r, t in all_t:
        out_d[h] += 1; in_d[t] += 1
        r_heads[r].add(h); r_tails[r].add(t); r_cnt[r] += 1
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

diagnostics = compute_lp_diagnostics(train, test, all_triples, ents, gloss, ename)

top_ents = sorted(ents, key=lambda e: -deg[e])[:14]
top_ents_data = [{"name": ename(e), "mid": e, "deg": deg[e]} for e in top_ents]

splits = [
    {"name": "Train", "n": len(train), "c": "var(--s1)"},
    {"name": "Valid", "n": len(valid), "c": "var(--s2)"},
    {"name": "Test", "n": len(test), "c": "var(--s3)"},
]

# 自环示例（最多 3 个不同关系）
sl_examples = [html.escape(gloss(r)) for r, _ in self_loop_by_rel.most_common(3)]
sl_note = ("，如 " + "、".join(sl_examples)) if sl_examples else ""

tri_total = len(all_triples)

def check_items():
    dup_note = "；三个划分内与划分间均无重复三元组" if dup_cross == 0 else ""
    items = [
        {"cls": "", "html": f"<b>{NE:,}</b> 个实体、<b>{NR:,}</b> 个关系、<b>{tri_total:,}</b> 条三元组{dup_note}"},
        {"cls": "", "html": f"连通分量 <b>{len(comps)}</b> 个，最大分量 <b>{comp_sizes[0]:,}</b> 个实体（占 <b>{round(100*comp_sizes[0]/NE,1)}%</b>）" + (f"<small>其余分量合计 {NE-comp_sizes[0]:,} 个节点</small>" if comp_sizes[0] < NE else "")},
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

# ---------- 通用子图抽取 ----------
out_edges = collections.defaultdict(list)
in_edges = collections.defaultdict(list)
for h, r, t in train:
    out_edges[h].append((r, t)); in_edges[t].append((r, h))

HUB_CAP = max(80, int(np.percentile(list(deg.values()), 99.5)))
seed = CFG["seed"]
assert seed in deg, f"seed {seed} not found"

def nbrs(e):
    return [(r, t, 1) for r, t in out_edges[e]] + [(r, h, -1) for r, h in in_edges[e]]

def build_sub(seed, max_nodes=62):
    S = {seed}
    byrel = collections.defaultdict(list)
    for r, o, d in nbrs(seed):
        if o != seed and deg[o] <= HUB_CAP:
            byrel[r].append(o)
    l1 = []
    for r, lst in byrel.items():
        lst = sorted(set(lst), key=lambda x: -deg[x])
        l1 += lst[:4]
    l1 = sorted(set(l1), key=lambda x: -deg[x])[:16]
    for o in l1: S.add(o)
    # 2 跳：被多少个已选节点连到，优先高连接且非悬挂
    cand = collections.Counter()
    for o in l1:
        for r, x, d in nbrs(o):
            if x not in S and x != seed and deg[x] <= HUB_CAP:
                cand[x] += 1
    l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -deg[kv[0]]))[:max_nodes - len(S)]]
    for x in l2: S.add(x)
    hop = {seed: 0}
    for o in l1: hop.setdefault(o, 1)
    for x in l2: hop.setdefault(x, 2)
    edges = [(h, r, t) for h, r, t in train if h in S and t in S and h != t]
    return S, hop, edges

sub_set, hop, sel_edges = build_sub(seed, CFG.get("max_nodes", 62))
def merge_parallel_edges(triples_list, gloss_fn):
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
        rels = [{"r": gloss_fn(r), "full": r, "dir": 1 if h == h0 else -1} for h, r, t in uniq]
        merged.append((h0, r0, t0, rels))
    return merged

def collect_eval_links(S, nidx_map, gloss_fn, limit=80):
    out = []
    seen_e = set()
    for sp_name, sp_data in (("test", test), ("valid", valid)):
        for h, r, t in sp_data:
            if h in S and t in S and h != t and (h, r, t) not in seen_e:
                seen_e.add((h, r, t))
                out.append({"s": nidx_map[h], "t": nidx_map[t], "r": gloss_fn(r), "full": r, "split": sp_name})
                if len(out) >= limit:
                    return out
    return out

merged_edges = merge_parallel_edges(sel_edges, gloss)
SG = nx.Graph(); SG.add_nodes_from(sub_set)
for h, r, t, _ in merged_edges:
    SG.add_edge(h, t)
comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.0), key=len, reverse=True)
comm_of = {e: ci for ci, c in enumerate(comms) for e in c}

if CFG.get("special") == "nolan":
    # FB15k / FB15k-237：「诺兰电影子图」，便于两页对照看逆向关系带来的边数差异
    R_DIRECT = "/film/director/film"
    R_ACTOR = "/film/actor/film./film/performance/film"
    R_GENRE = "/film/film/genre"
    R_COUNTRY = "/film/film/country"
    R_MUSIC = "/film/film/music"
    R_WRITER = "/film/film/written_by"
    R_AWARD = "/award/award_winning_work/awards_won./award/award_honor/award"
    TYPES = {"导演": "#111827", "电影": "#1d4ed8", "演员": "#0f766e", "类型": "#7c3aed",
             "国家": "#be185d", "主创": "#64748b", "奖项": "#d97706"}
    seed = "/m/0184dt"
    films = [t for r, t in out_edges[seed] if r == R_DIRECT]
    e_type = {seed: "导演"}; sel = []
    for f in films:
        e_type[f] = "电影"; sel.append((seed, R_DIRECT, f))
        for r, t in out_edges[f]:
            if r == R_GENRE: e_type.setdefault(t, "类型"); sel.append((f, r, t))
            elif r == R_COUNTRY: e_type.setdefault(t, "国家"); sel.append((f, r, t))
            elif r in (R_MUSIC, R_WRITER): e_type.setdefault(t, "主创"); sel.append((f, r, t))
        for a in sorted([t for r, t in out_edges[f] if r == R_AWARD and t not in e_type], key=lambda x: -deg[x])[:2]:
            e_type[a] = "奖项"; sel.append((f, R_AWARD, a))
        for r, h in in_edges[f]:
            if r == R_ACTOR: e_type[h] = "演员"; sel.append((h, r, f))
    sub_set = set(e_type)
    # 同时保留子图内节点间的全部平行/逆向边，悬停与详情可完整查看
    extra = [(h, r, t) for h, r, t in train if h in sub_set and t in sub_set and h != t]
    merged_edges = merge_parallel_edges(sel + extra, lambda r: CFG["gloss"].get(r, rshort(r)))
    SG = nx.Graph(); SG.add_nodes_from(sub_set)
    for h, r, t, _ in merged_edges: SG.add_edge(h, t)
    comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.2), key=len, reverse=True)
    comm_of = {e: ci for ci, c in enumerate(comms) for e in c}
    TYPE_ORDER = list(TYPES.keys())
    node_list = sorted(sub_set, key=lambda e: (TYPE_ORDER.index(e_type[e]), -SG.degree(e), ename(e)))
    nidx = {e: i for i, e in enumerate(node_list)}
    nodes = []
    for e in node_list:
        t = e_type[e]; d = SG.degree(e)
        r = 13.0 if t == "导演" else (10.0 if t == "电影" else round(min(11.0, 4.4 + math.sqrt(d) * 1.15), 1))
        lbl = t in ("导演", "电影", "类型", "国家", "主创")
        nd = {"id": e, "n": ename(e), "t": t, "c": comm_of.get(e, 0), "d": d, "g": deg[e], "r": r, "lbl": lbl}
        if e in defs: nd["def"] = defs[e][1]
        nodes.append(nd)
    links = [{"s": nidx[h], "t": nidx[t], "r": CFG["gloss"].get(r, rshort(r)), "rt": r, "full": r, "rels": rels} for h, r, t, rels in merged_edges]
    eval_links = collect_eval_links(sub_set, nidx, lambda r: CFG["gloss"].get(r, rshort(r)))
    raw_tri_cnt = sum(len(l["rels"]) for l in links)
    graph_types = [{"name": k, "color": v} for k, v in TYPES.items()]
    comm_sizes = [len(c) for c in comms]
    graph_desc = (f"种子实体是 <b>Christopher Nolan</b>：取他执导的 {len(films)} 部电影，再取这些电影的一跳邻域（演员 / 类型 / 国家 / 主创 / 获奖）"
                  f"及其之间的连边，得到 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tri_cnt}</b> 条训练集三元组，悬停或点击可看全部平行/逆向关系）、"
                  f"<b>{len(comms)}</b> 个 Louvain 社区"
                  + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边可叠加查看。" if eval_links else "。"))
else:
    TYPE_ORDER = ["中心实体", "1 跳邻居", "2 跳邻居"]
    def etype(e):
        return hop.get(e, 2)
    node_list = sorted(sub_set, key=lambda e: (etype(e), -SG.degree(e), ename(e)))
    nidx = {e: i for i, e in enumerate(node_list)}
    nodes = []
    for e in node_list:
        t = etype(e)
        d = SG.degree(e)
        r = 13.0 if t == 0 else min(11.0, 4.2 + math.sqrt(d) * 1.45)
        lbl = (t == 0) or (t == 1) or (d >= 4)
        nd = {"id": e, "n": ename(e), "t": TYPE_ORDER[t], "c": comm_of.get(e, 0),
              "d": d, "g": deg[e], "r": round(r, 1), "lbl": lbl}
        if e in defs:
            nd["def"] = defs[e][1]
        nodes.append(nd)
    links = [{"s": nidx[h], "t": nidx[t], "r": gloss(r), "rt": r, "full": r, "rels": rels} for h, r, t, rels in merged_edges]
    eval_links = collect_eval_links(sub_set, nidx, gloss)
    raw_tri_cnt = sum(len(l["rels"]) for l in links)
    graph_types = [{"name": n, "color": c} for n, c in zip(TYPE_ORDER, ["#111827", "#1d4ed8", "#0f766e"])]
    comm_sizes = [len(c) for c in comms]
    graph_desc = (f"种子实体是 <b>{html.escape(CFG['seed_name'])}</b>：先取它的一跳邻居（按关系类型抽取、避开巨型枢纽），"
                  f"再向外扩一跳，得到 <b>{len(nodes)}</b> 个实体、<b>{len(links)}</b> 条展示边（合并自 <b>{raw_tri_cnt}</b> 条训练集三元组，悬停或点击可看全部平行/逆向关系）、"
                  f"<b>{len(comms)}</b> 个 Louvain 社区"
                  + (f"；另含 <b>{len(eval_links)}</b> 条 Valid/Test 边可叠加查看。" if eval_links else "。"))

print(f"subgraph: nodes={len(nodes)} links={len(links)} comms={len(comms)} hubcap={HUB_CAP}",
      collections.Counter(n["t"] for n in nodes))

# ---------- 组装并写入 base.json ----------
base = {
    "meta": {
        "dataset": KEY, "source": CFG["source"], "paper": CFG["paper"], "family": CFG["family"],
        "entities": NE, "relations": NR,
        "triples": {"train": len(train), "valid": len(valid), "test": len(test)},
        "avg_degree": round(sum(deg.values()) / NE, 2),
        "median_degree": sorted(deg.values())[NE // 2],
        "max_degree": maxd,
        "max_degree_ent": ename(max(ents, key=lambda e: deg[e])),
        "named": sum(1 for e in ents if e in names and names[e] != e) or NE,
        "ent_note": CFG["ent_note"], "rel_note": CFG["rel_note"],
        "rel_cap": CFG["rel_cap"], "deg_cap": CFG["deg_cap"], "ent_cap": CFG["ent_cap"],
        "scatter_desc": CFG["scatter_desc"],
        "foot": CFG["foot"].format(tri=f"{tri_total:,}"),
        "has_defs": bool(defs),
    },
    "splits": splits,
    "relations": {"top": top_rels_data, "cardinality": card_stats,
                  "max_rel": {"gloss": top_rels_data[0]["gloss"], "n": top_rels_data[0]["all"]},
                  "min_rel_n": min(rel_freq.values()) if rel_freq else 0},
    "degree": {"ccdf": arr},
    "top_entities": top_ents_data,
    "components": {"count": len(comps), "largest": comp_sizes[0],
                   "largest_pct": round(100 * comp_sizes[0] / NE, 1), "sizes": comp_sizes[:6]},
    "checks": {"items": check_items(), "dup_cross_split": dup_cross, "self_loops": self_loops,
               "deg1_entities": deg1, "test_unseen_entities": test_unseen_e,
               "test_unseen_triples": test_unseen_triples, "test_unseen_relations": rel_test_unseen,
               "test_relations": test_rel_n},
    "diagnostics": diagnostics,
    "graph": {"nodes": nodes, "links": links, "eval_links": eval_links, "seed": seed, "seed_name": CFG["seed_name"],
              "desc": graph_desc, "types": graph_types, "n_comms": len(comms),
              "comm_sizes": comm_sizes},
}
json.dump(base, open(os.path.join(OUTD, "base.json"), "w", encoding="utf-8"), ensure_ascii=False)
if BASE_ONLY:
    print("DONE (base-only)", KEY)
    sys.exit(0)

# ---------- TransE ----------
all_e = sorted({e for h, r, t in all_triples for e in (h, t)})
rels_sorted = sorted({r for h, r, t in all_triples})
eidx = {e: i for i, e in enumerate(all_e)}
ridx = {r: i for i, r in enumerate(rels_sorted)}
def to_idx(ts):
    return np.array([[eidx[h], ridx[r], eidx[t]] for h, r, t in ts], dtype=np.int64)
TR, VA, TE = to_idx(train), to_idx(valid), to_idx(test)
NE2, NR2 = len(all_e), len(rels_sorted)

D = CFG.get("dim", 100)
MARGIN = 1.0; LR = 0.05; BATCH = 4096
EPOCHS = CFG.get("epochs", 100)
scale = 6 / np.sqrt(D)
E = rng.uniform(-scale, scale, (NE2, D)).astype(np.float32)
R = rng.uniform(-scale, scale, (NR2, D)).astype(np.float32)
E2 = np.zeros_like(E); R2 = np.zeros_like(R)
eps = 1e-8
t0 = time.time()
for ep in range(EPOCHS):
    perm = rng.permutation(len(TR))
    for b in range(0, len(TR), BATCH):
        idx = perm[b:b + BATCH]
        h = TR[idx, 0]; r = TR[idx, 1]; t = TR[idx, 2]
        flip = rng.random(len(idx)) < 0.5
        neg = rng.integers(0, NE2, len(idx))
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

# 过滤评测
true_tails = collections.defaultdict(set); true_heads = collections.defaultdict(set)
for h, r, t in all_triples:
    true_tails[(h, r)].add(t); true_heads[(r, t)].add(h)

def evaluate(triples, n_eval=1000, seed=0):
    rs = np.random.default_rng(seed)
    pick = rs.choice(len(triples), min(n_eval, len(triples)), replace=False)
    E2n = (E * E).sum(1)
    ranks_t, ranks_h = [], []
    for i in pick:
        h, r, t = map(int, triples[i])
        q = E[h] + R[r]
        sc = E2n + (q * q).sum() - 2 * (E @ q)
        target = sc[t]
        filt = [eidx[x] for x in true_tails[(all_e[h], rels_sorted[r])] if x != all_e[t]]
        sc2 = sc.copy(); sc2[filt] = np.inf
        ranks_t.append(int((sc2 < target).sum()) + 1)
        q = E[t] - R[r]
        sc = E2n + (q * q).sum() - 2 * (E @ q)
        target = sc[h]
        filt = [eidx[x] for x in true_heads[(rels_sorted[r], all_e[t])] if x != all_e[h]]
        sc2 = sc.copy(); sc2[filt] = np.inf
        ranks_h.append(int((sc2 < target).sum()) + 1)
    ranks = np.array(ranks_t + ranks_h)
    return {"MRR": float((1.0 / ranks).mean()), "Hits@1": float((ranks <= 1).mean()),
            "Hits@3": float((ranks <= 3).mean()), "Hits@10": float((ranks <= 10).mean()), "n": len(ranks)}

t1 = time.time()
metrics = evaluate(VA, n_eval=1000)
print("valid metrics:", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics.items()}, round(time.time() - t1, 1), "s")

# ---------- 全图 Louvain 社区 ----------
Gl = nx.Graph(); Gl.add_nodes_from(range(NE2))
for h, r, t in TR:
    if h != t:
        Gl.add_edge(int(h), int(t))
comms_all = sorted(nx.community.louvain_communities(Gl, seed=42, resolution=1.0), key=len, reverse=True)
print("louvain:", len(comms_all), "top", [len(c) for c in comms_all[:10]])
c_of = np.zeros(NE2, dtype=np.int32)
for ci, c in enumerate(comms_all):
    for x in c:
        c_of[x] = ci
TOPN = 8
c_of_vis = np.where(c_of < TOPN, c_of, -1)
deg_tr = np.zeros(NE2, dtype=np.int32)
for h, r, t in TR:
    deg_tr[h] += 1; deg_tr[t] += 1
comm_names = {}
for ci in range(TOPN):
    mem = np.where(c_of == ci)[0]
    top = sorted(mem, key=lambda x: -deg_tr[x])[:2]
    nm = " · ".join(ename(all_e[x])[:22] for x in top)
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
        top = sorted(mem, key=lambda x: -deg_tr[x])[: per // 2]
        rest = [x for x in mem if x not in set(top)]
        sample.extend(top + list(rng2.choice(rest, per - len(top), replace=False)))
rest_c = np.where(c_of >= TOPN)[0]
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
           "c": int(c_of_vis[ei]), "d": int(deg_tr[ei]), "n": ename(all_e[ei]), "m": all_e[ei],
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
np.savez_compressed(os.path.join(OUTD, "emb.npz"), E=E, R=R, ents=np.array(all_e), rels=np.array(rels_sorted))
print("DONE", KEY, "total", round(time.time() - t0, 1), "s")
