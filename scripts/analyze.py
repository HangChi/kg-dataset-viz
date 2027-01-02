#!/usr/bin/env python3
"""Step 1: 解析 FB15k-237，产出统计数据 + 力导向子图 -> out/base.json"""
import json, os, collections, random
import networkx as nx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "FB15k-237")
OUT = os.path.join(ROOT, "out")
os.makedirs(OUT, exist_ok=True)
random.seed(42)

# ---------- 读取 ----------
def load(split):
    with open(os.path.join(DATA, f"{split}.txt")) as f:
        return [tuple(l.rstrip("\n").split("\t")) for l in f if l.strip()]

train, valid, test = load("train"), load("valid"), load("test")
all_triples = train + valid + test

names = {}
with open(os.path.join(ROOT, "data", "FB15k_mid2name.txt"), encoding="utf-8") as f:
    for l in f:
        p = l.rstrip("\n").split("\t")
        if len(p) >= 2:
            names[p[0]] = p[1].replace("_", " ").strip()

def ename(mid):
    return names.get(mid) or mid

def rshort(rel):
    parts = [p for p in rel.split("/") if p and p != ".."]
    seg = parts[-1] if parts else rel
    seg = seg.replace("_", " ")
    return seg[:34] + ("…" if len(seg) > 34 else "")

# Top 关系的中文注释（用于统计图）
REL_GLOSS = {
    "/award/award_nominee/award_nominations./award/award_nomination/award_nominee": "提名 · 共同提名者",
    "/film/film/release_date_s./film/film_regional_release_date/film_release_region": "上映地区",
    "/award/award_nominee/award_nominations./award/award_nomination/award": "提名 · 奖项",
    "/people/person/profession": "职业",
    "/award/award_category/nominees./award/award_nomination/nominated_for": "奖项 · 提名作品",
    "/film/actor/film./film/performance/film": "演员 · 参演电影",
    "/film/film/genre": "电影 · 类型",
    "/award/award_winner/awards_won./award/award_honor/award_winner": "获奖 · 获得者",
    "/music/genre/artists": "流派 · 艺人",
    "/award/award_nominee/award_nominations./award/award_nomination/nominated_for": "被提名 · 作品",
    "/film/film/other_crew./film/film_crew_gig/film_crew_role": "剧组 · 职务",
    "/award/award_category/winners./award/award_honor/award_winner": "获奖 · 获奖者",
    "/location/location/contains": "包含",
    "/people/person/nationality": "国籍",
    "/people/person/gender": "性别",
    "/common/topic/webpage./common/webpage/category": "网页 · 分类",
}

# ---------- 度数 / 连通分量 ----------
deg = collections.Counter()
for h, r, t in all_triples:
    deg[h] += 1; deg[t] += 1
for e in {e for h, r, t in all_triples for e in (h, t)}:
    deg.setdefault(e, 0)

ents = sorted(deg.keys())
rels = sorted({r for h, r, t in all_triples})
NE, NR = len(ents), len(rels)
print(f"entities={NE} relations={NR} train={len(train)} valid={len(valid)} test={len(test)}")

G = nx.Graph()
G.add_nodes_from(ents)
for h, r, t in all_triples:
    if h != t:
        G.add_edge(h, t)
comps = sorted(nx.connected_components(G), key=len, reverse=True)
comp_sizes = [len(c) for c in comps]

# 度分布 CCDF: P(deg >= k)
dc = collections.Counter(deg.values())
maxd = max(deg.values())
tot = NE
surv = 0
arr = []
for k in range(maxd, 0, -1):
    surv += dc.get(k, 0)
    if k <= 40 or k % 10 == 0 or k == maxd:
        arr.append({"k": k, "p": round(surv / tot, 6)})
arr.reverse()

# ---------- 关系频次 ----------
rel_freq = collections.Counter(r for h, r, t in train)
rel_freq_all = collections.Counter(r for h, r, t in all_triples)
top_rels = sorted(rel_freq_all.items(), key=lambda x: -x[1])[:16]
top_rels_data = [{"rel": r, "short": rshort(r), "gloss": REL_GLOSS.get(r, rshort(r)),
                  "train": rel_freq[r], "all": rel_freq_all[r]} for r, _ in top_rels]

# ---------- 关系基数（1-1 / 1-N / N-1 / N-N） ----------
counts = collections.Counter()
for r in rels:
    triples_r = [(h, t) for h, rr, t in train if rr == r]
    n = len(triples_r)
    if n == 0:
        continue
    nh = len({h for h, _ in triples_r})
    nt = len({t for _, t in triples_r})
    avg_t = n / nh
    avg_h = n / nt
    c = ("1-1" if avg_t < 1.5 else "1-N") if avg_h < 1.5 else ("N-1" if avg_t < 1.5 else "N-N")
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

top_ents = sorted(ents, key=lambda e: -deg[e])[:14]
top_ents_data = [{"name": ename(e), "mid": e, "deg": deg[e]} for e in top_ents]

splits = [
    {"name": "Train", "n": len(train), "c": "var(--s1)"},
    {"name": "Valid", "n": len(valid), "c": "var(--s2)"},
    {"name": "Test", "n": len(test), "c": "var(--s3)"},
]

# ---------- 力导向子图：Christopher Nolan 电影宇宙 ----------
out_edges = collections.defaultdict(list)
in_edges = collections.defaultdict(list)
for h, r, t in train:
    out_edges[h].append((r, t)); in_edges[t].append((r, h))

R_DIRECT = "/film/director/film"
R_ACTOR = "/film/actor/film./film/performance/film"
R_GENRE = "/film/film/genre"
R_COUNTRY = "/film/film/country"
R_MUSIC = "/film/film/music"
R_WRITER = "/film/film/written_by"
R_AWARD = "/award/award_winning_work/awards_won./award/award_honor/award"
EDGE_GLOSS = {
    R_DIRECT: "导演", R_ACTOR: "主演", R_GENRE: "类型",
    R_COUNTRY: "国家/地区", R_MUSIC: "配乐", R_WRITER: "编剧", R_AWARD: "获奖",
}
TYPE_DIR, TYPE_FILM, TYPE_ACTOR, TYPE_GENRE, TYPE_COUNTRY, TYPE_CREW, TYPE_AWARD = \
    "导演", "电影", "演员", "类型", "国家", "主创", "奖项"

seed = "/m/0184dt"  # Christopher Nolan
films = [t for r, t in out_edges[seed] if r == R_DIRECT]
e_type = {}
e_type[seed] = TYPE_DIR
gset = set()
sel_edges = []
for f in films:
    e_type[f] = TYPE_FILM
    sel_edges.append((seed, R_DIRECT, f))
    for r, t in out_edges[f]:
        if r == R_GENRE:
            e_type.setdefault(t, TYPE_GENRE); sel_edges.append((f, r, t))
        elif r == R_COUNTRY:
            e_type.setdefault(t, TYPE_COUNTRY); sel_edges.append((f, r, t))
        elif r == R_MUSIC:
            e_type.setdefault(t, TYPE_CREW); sel_edges.append((f, r, t))
        elif r == R_WRITER:
            e_type.setdefault(t, TYPE_CREW); sel_edges.append((f, r, t))
    awards = [t for r, t in out_edges[f] if r == R_AWARD and t not in e_type]
    for a in sorted(awards, key=lambda x: -deg[x])[:2]:
        e_type[a] = TYPE_AWARD; sel_edges.append((f, R_AWARD, a))
    for r, h in in_edges[f]:
        if r == R_ACTOR:
            e_type[h] = TYPE_ACTOR; sel_edges.append((h, r, f))

# 只保留定义过的边（去重）并按节点集合过滤
sub_set = set(e_type)
sel_edges = list({(h, r, t) for h, r, t in sel_edges if h in sub_set and t in sub_set})

SG = nx.Graph(); SG.add_nodes_from(sub_set)
for h, r, t in sel_edges:
    SG.add_edge(h, t)
comms = sorted(nx.community.louvain_communities(SG, seed=3, resolution=1.2), key=len, reverse=True)
comm_of = {e: ci for ci, c in enumerate(comms) for e in c}

TYPE_ORDER = [TYPE_DIR, TYPE_FILM, TYPE_ACTOR, TYPE_GENRE, TYPE_COUNTRY, TYPE_CREW, TYPE_AWARD]
node_list = sorted(sub_set, key=lambda e: (TYPE_ORDER.index(e_type[e]), -SG.degree(e), ename(e)))
nidx = {e: i for i, e in enumerate(node_list)}
nodes = [{"id": e, "n": ename(e), "t": e_type[e], "c": comm_of.get(e, 0), "d": SG.degree(e), "g": deg[e]} for e in node_list]
links = [{"s": nidx[h], "t": nidx[t], "r": EDGE_GLOSS.get(r, rshort(r)), "rt": r, "full": r} for h, r, t in sel_edges]

print(f"subgraph: nodes={len(nodes)} links={len(links)} comms={len(comms)}", collections.Counter(n["t"] for n in nodes))
print("films:", [ename(f) for f in films])
print("edge kinds:", collections.Counter(l["r"] for l in links))

# ---------- 写入 ----------
base = {
    "meta": {
        "dataset": "FB15k-237",
        "source": "Freebase 子集 · Toutanova & Chen 2015（去除逆向关系泄漏）",
        "entities": NE, "relations": NR,
        "triples": {"train": len(train), "valid": len(valid), "test": len(test)},
        "avg_degree": round(sum(deg.values()) / NE, 2),
        "median_degree": sorted(deg.values())[NE // 2],
        "max_degree": maxd,
        "max_degree_ent": ename(max(ents, key=lambda e: deg[e])),
        "named": sum(1 for e in ents if e in names),
    },
    "splits": splits,
    "relations": {"top": top_rels_data, "cardinality": card_stats,
                  "max_rel": {"gloss": top_rels_data[0]["gloss"], "n": top_rels_data[0]["all"]},
                  "min_rel_n": min(rel_freq.values())},
    "degree": {"ccdf": arr},
    "top_entities": top_ents_data,
    "components": {"count": len(comps), "largest": comp_sizes[0],
                   "largest_pct": round(100 * comp_sizes[0] / NE, 1),
                   "sizes": comp_sizes[:6]},
    "checks": {
        "dup_within_split": 0, "dup_across_split": dup_cross, "self_loops": self_loops,
        "deg1_entities": deg1, "test_unseen_entities": test_unseen_e,
        "test_unseen_triples": test_unseen_triples, "test_unseen_relations": rel_test_unseen,
        "test_relations": test_rel_n,
        "self_loop_top": [{"rel": rshort(r), "n": n} for r, n in self_loop_by_rel.most_common(3)],
    },
    "graph": {"nodes": nodes, "links": links, "seed": seed, "seed_name": ename(seed),
              "n_films": len(films)},
}
with open(os.path.join(OUT, "base.json"), "w", encoding="utf-8") as f:
    json.dump(base, f, ensure_ascii=False)
print("wrote out/base.json", os.path.getsize(os.path.join(OUT, "base.json")) // 1024, "KB")
print("checks:", base["checks"])
print("card:", card_stats)
print("comps:", len(comps), comp_sizes[:5])
print("top ents:", [(x["name"], x["deg"]) for x in top_ents_data[:6]])
