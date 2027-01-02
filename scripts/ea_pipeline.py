#!/usr/bin/env python3
"""实体对齐数据集（DBP15K 三个语言对）流水线：解析两图 + 对齐对 -> out/EA_<LANG>/base.json"""
from array import array
import os, sys, re, json, pickle, collections, random, math
import urllib.parse, unicodedata
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kg_engine import build_csr, compute_ccdf, compute_ea_struct_sim_vec

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "out")
random.seed(42)

CFG = {
    "zh": {"lang": "ZH-EN", "dir": "DBP15K_ZH_EN", "split_char": "\t", "seeds": [("阿尔伯特·爱因斯坦", "Albert Einstein"), ("清华大学", "Tsinghua University"), ("北京大学", "Peking University")], "max_side": 52, "cap_side": 62},
    "ja": {"lang": "JA-EN", "dir": "DBP15K_JA_EN", "split_char": "\t", "seeds": [("フリードリヒ・ニーチェ", "Friedrich Nietzsche"), ("プラトン", "Plato"), ("日本", "Japan")], "max_side": 52, "cap_side": 62},
    "fr": {"lang": "FR-EN", "dir": "DBP15K_FR_EN", "split_char": "\t", "seeds": [("René Descartes", "René Descartes"), ("Napoléon Ier", "Napoleon"), ("Paris", "Paris")], "max_side": 52, "cap_side": 62},
}
LANG = sys.argv[1]
C = CFG[LANG]
DS = os.path.join(DATA, C["dir"])
OUTD = os.path.join(OUT, "EA_" + C["lang"].replace("-", "_"))
os.makedirs(OUTD, exist_ok=True)

REL_GLOSS = {
    "birthPlace": "出生地", "deathPlace": "逝世地", "clubs": "效力俱乐部", "club": "俱乐部",
    "nationalteam": "国家队", "predecessor": "前任", "successor": "继任", "title": "头衔",
    "occupation": "职业", "almaMater": "母校", "spouse": "配偶", "knownFor": "知名于",
    "birthDate": "出生日期", "deathDate": "逝世日期", "team": "球队", "league": "联赛",
    "position": "位置", "manager": "主教练", "city": "城市", "country": "国家", "location": "地点",
    "genre": "流派", "affiliation": "隶属", "owner": "所有者", "parent": "母公司", "subsidiary": "子公司",
    "founded": "成立", "founder": "创始人", "author": "作者", "publisher": "出版者", "website": "网站",
    "nickname": "昵称", "name": "名称", "region": "地区", "population": "人口", "area": "面积",
    "leader": "领导人", "capital": "首府", "language": "语言", "currency": "货币", "religion": "宗教",
    "nationality": "国籍", "ethnicity": "民族", "party": "政党", "field": "领域",
    "doctoralAdvisor": "学术导师", "doctoralStudent": "指导学生", "award": "奖项", "residence": "居住地",
    "hometown": "家乡", "education": "教育", "currentclub": "当前俱乐部", "managername": "主教练",
    "manageryears": "执教年份", "capacity": "容量", "chairman": "主席", "chairperson": "主席",
    "mainorgan": "主办方", "associatedActs": "关联艺人", "associatedacts": "关联艺人",
    "instrument": "乐器", "label": "唱片公司", "recordLabel": "唱片公司", "years": "年代",
    "birthName": "本名", "birthname": "本名", "height": "身高", "weight": "体重", "number": "号码",
    "formerband": "原乐队", "yearsactive": "活跃年份", "yearsActive": "活跃年份", "child": "子女",
    "school": "学校", "sport": "运动", "formerteam": "前东家",
    "birthYear": "出生年份", "deathYear": "逝世年份", "deathCause": "死因", "restingPlace": "安葬地",
    # 法语属性名（FR-EN）
    "ancienClub": "曾效力俱乐部", "anciensClubs": "曾效力俱乐部", "prédécesseur": "前任", "successeur": "继任",
    "lieuDeNaissance": "出生地", "lieuDeDécès": "逝世地", "parti": "政党", "artiste": "艺人", "premierMinistre": "总理",
    "nationalité": "国籍", "président": "总统/主席", "fonction": "职务", "producteur": "制作人", "piste": "曲目",
    "après": "之后", "avant": "之前", "université": "大学", "équipe": "球队", "originesStylistiques": "风格来源",
    "album": "专辑", "région": "地区", "auteur": "作者", "réalisation": "导演", "né": "出生", "mort": "逝世",
    # 日语侧常见属性
    "after": "之后", "before": "之前",
}


def unq(u):
    return urllib.parse.unquote(u).replace("_", " ")


def norm_uri(u):
    return unq(u.strip())


# ---------- 实体 / 关系（流式读取 + 紧凑连续索引） ----------
def load_ents(path):
    ent, key, raw2idx, idx2raw = {}, {}, {}, []
    with open(path, encoding="utf-8") as f:
        for l in f:
            s = l.rstrip("\r\n")
            if not s:
                continue
            i_s, u = s.split("\t", 1)
            rid = int(i_s)
            name = norm_uri(u).rsplit("/", 1)[-1]
            ent[rid] = name
            key[norm_uri(u)] = rid
            if rid not in raw2idx:
                raw2idx[rid] = len(idx2raw)
                idx2raw.append(rid)
    return ent, key, raw2idx, idx2raw


ent1, key1, e2u1, u2e1 = load_ents(os.path.join(DS, "src", "ent_ids_1"))
ent2, key2, e2u2, u2e2 = load_ents(os.path.join(DS, "tgt", "ent_ids_2"))


def load_rels(path):
    r, r2idx, idx2r = {}, {}, []
    with open(path, encoding="utf-8") as f:
        for l in f:
            s = l.rstrip("\r\n")
            if not s:
                continue
            i_s, u = s.split("\t", 1)
            rid = int(i_s)
            r[rid] = norm_uri(u).rsplit("/", 1)[-1]
            if rid not in r2idx:
                r2idx[rid] = len(idx2r)
                idx2r.append(rid)
    return r, r2idx, idx2r


rel1, r2i1, i2r1 = load_rels(os.path.join(DS, "src", "rel_ids_1"))
rel2, r2i2, i2r2 = load_rels(os.path.join(DS, "tgt", "rel_ids_2"))


def load_triples_arr(path, e2u, u2e, r2i, i2r):
    hs, rs, ts = array("i"), array("i"), array("i")
    with open(path, encoding="utf-8") as f:
        for l in f:
            p = l.rstrip("\r\n").split("\t")
            if len(p) != 3:
                continue
            h_raw, r_raw, t_raw = int(p[0]), int(p[1]), int(p[2])
            hu = e2u.get(h_raw)
            if hu is None:
                hu = len(u2e); e2u[h_raw] = hu; u2e.append(h_raw)
            ri = r2i.get(r_raw)
            if ri is None:
                ri = len(i2r); r2i[r_raw] = ri; i2r.append(r_raw)
            tu = e2u.get(t_raw)
            if tu is None:
                tu = len(u2e); e2u[t_raw] = tu; u2e.append(t_raw)
            hs.append(hu); rs.append(ri); ts.append(tu)
    n = len(hs)
    if n == 0:
        return np.empty((0, 3), dtype=np.int32)
    arr = np.empty((n, 3), dtype=np.int32)
    arr[:, 0] = np.frombuffer(hs, dtype=np.int32)
    arr[:, 1] = np.frombuffer(rs, dtype=np.int32)
    arr[:, 2] = np.frombuffer(ts, dtype=np.int32)
    return arr


TR1 = load_triples_arr(os.path.join(DS, "src", "triples_1"), e2u1, u2e1, r2i1, i2r1)
TR2 = load_triples_arr(os.path.join(DS, "tgt", "triples_2"), e2u2, u2e2, r2i2, i2r2)
NE1, NE2 = len(u2e1), len(u2e2)
NR1, NR2 = len(i2r1), len(i2r2)
print("ents", len(ent1), len(ent2), "rels", len(rel1), len(rel2), "triples", len(TR1), len(TR2))

# ---------- 属性三元组（流式） ----------
ATTR_RE = re.compile(r'^<([^>]+)>\s+<([^>]+)>\s+(.*?)\s*\.\s*$')


def load_attrs(path, key_map):
    attrs = collections.defaultdict(list)
    n = 0
    with open(path, encoding="utf-8") as f:
        for l in f:
            m = ATTR_RE.match(l.rstrip("\r\n"))
            if not m:
                continue
            n += 1
            s = norm_uri(m.group(1))
            eid = key_map.get(s)
            if eid is None:
                continue
            if len(attrs[eid]) >= 8:
                continue
            prop = norm_uri(m.group(2)).rsplit("/", 1)[-1]
            val = m.group(3)
            val = re.sub(r'^"(.*)"(@[a-z\-]+|\^\^<[^>]+>)?$', r"\1", val)
            val = val.replace('\\"', '"').replace("\\n", " ").strip()
            if len(val) > 120:
                val = val[:118] + "…"
            attrs[eid].append((prop, val))
    return attrs, n


at1, na1 = load_attrs(os.path.join(DS, "src", "att_triples_1"), key1)
at2, na2 = load_attrs(os.path.join(DS, "tgt", "att_triples_2"), key2)
print("attrs", na1, na2, "entities with attrs", len(at1), len(at2))

# ---------- 描述 ----------
def load_desc(path, key_map):
    try:
        d = pickle.load(open(path, "rb"))
    except Exception as e:
        print("desc load fail", e); return {}
    out = {}
    for k, v in d.items():
        kk = norm_uri(k)
        eid = key_map.get(kk)
        if eid is not None:
            out[eid] = (v or "").strip().replace("\n", " ")
    return out


desc1, desc2 = load_desc(os.path.join(DS, "src", "description1.pkl"), key1), load_desc(os.path.join(DS, "tgt", "description2.pkl"), key2)

# ---------- 对齐对 ----------
pairs_by_split = {}
a2b, b2a = {}, {}
pa_buf, pb_buf = array("i"), array("i")
for sp in ("train", "valid", "test"):
    rows = []
    with open(os.path.join(DS, "pairs", f"{sp}_links"), encoding="utf-8") as f:
        for l in f:
            s = l.rstrip("\r\n")
            if not s:
                continue
            a, b = s.split("\t")
            ia, ib = key1.get(norm_uri(a)), key2.get(norm_uri(b))
            if ia is None or ib is None:
                continue
            rows.append((ia, ib))
            a2b[ia] = ib; b2a[ib] = ia
            pa_buf.append(e2u1[ia]); pb_buf.append(e2u2[ib])
    pairs_by_split[sp] = rows
    print(sp, len(rows))
all_pairs = pairs_by_split["train"] + pairs_by_split["valid"] + pairs_by_split["test"]
pairs_ab_u = np.column_stack([np.frombuffer(pa_buf, dtype=np.int32), np.frombuffer(pb_buf, dtype=np.int32)]) if len(pa_buf) else np.empty((0, 2), dtype=np.int32)

# ---------- 转写名 / 名称相似度 ----------
def load_trans(path):
    p = path if os.path.exists(path) else os.path.join(DS, "src", "translated_name.json")
    if not os.path.exists(p):
        return {}
    d = json.load(open(p, encoding="utf-8"))
    return {int(i): " ".join(t) for i, t in d}


trans = load_trans(os.path.join(DS, "src", "translated_name.json"))
if not trans:
    trans = load_trans(os.path.join(DS, "tgt", "translated_name.json"))
print("translated", len(trans))

TOKEN_RE = re.compile(r"[a-z0-9]+")


def toks(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return set(TOKEN_RE.findall(s))


def name_jaccard(ia, ib):
    ta = toks(trans.get(ia, ent1[ia])); tb = toks(ent2[ib])
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


js = [name_jaccard(a, b) for a, b in all_pairs]
js_sorted = sorted(js)
hist = [0] * 10
for j in js:
    hist[min(9, int(j * 10))] += 1
sim_stats = {
    "n": len(js), "median": round(js_sorted[len(js) // 2], 3),
    "exact": round(100 * sum(1 for j in js if j >= 0.999) / len(js), 1),
    "ge50": round(100 * sum(1 for j in js if j >= 0.5) / len(js), 1),
}
print("name sim", sim_stats)

# ---------- 度数 / 结构同构度 / CCDF（向量化） ----------
d1_u = (np.bincount(TR1[:, 0], minlength=NE1) + np.bincount(TR1[:, 2], minlength=NE1)).astype(np.int32)
d2_u = (np.bincount(TR2[:, 0], minlength=NE2) + np.bincount(TR2[:, 2], minlength=NE2)).astype(np.int32)
d1 = {u2e1[u]: int(d1_u[u]) for u in range(NE1)}
d2 = {u2e2[u]: int(d2_u[u]) for u in range(NE2)}

shist, struct_stats = compute_ea_struct_sim_vec(TR1, TR2, NE1, NE2, pairs_ab_u)
print("struct sim", struct_stats)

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

ccdf1 = compute_ccdf(d1_u, max_points=300)
ccdf2 = compute_ccdf(d2_u, max_points=300)

# ---------- 关系频次 ----------
def top_rels_vec(tr_arr, i2r, relmap, nr, k=8):
    cnt = np.bincount(tr_arr[:, 1], minlength=nr)
    # 兼容不同关系 ID 映射到同一可读名时的合并
    by_name = collections.Counter()
    for ri, c in enumerate(cnt.tolist()):
        if c:
            by_name[relmap.get(i2r[ri], str(i2r[ri]))] += c
    return [{"rel": name, "gloss": REL_GLOSS.get(name, name), "n": n} for name, n in by_name.most_common(k)]


top1, top2 = top_rels_vec(TR1, i2r1, rel1, NR1), top_rels_vec(TR2, i2r2, rel2, NR2)
print("top1", top1[:4]); print("top2", top2[:4])

# ---------- 度数散点（对齐对） ----------
rng = random.Random(7)
sample_pairs = rng.sample(all_pairs, min(700, len(all_pairs)))
deg_scatter = [{"x": d1.get(a, 0), "y": d2.get(b, 0), "a": ent1[a], "b": ent2[b]} for a, b in sample_pairs]

# ---------- 样例对齐对 ----------
def sample_rows(pairs, k=8):
    cand = sorted(pairs, key=lambda p: -(d1.get(p[0], 0) + d2.get(p[1], 0)))[:k * 3]
    step = max(1, len(cand) // k)
    return [{"a": ent1[a], "b": ent2[b], "da": d1.get(a, 0), "db": d2.get(b, 0), "j": round(name_jaccard(a, b), 2)}
            for a, b in cand[::step][:k]]


example_rows = sample_rows(pairs_by_split["test"], 8)

# ---------- 双图子图（基于 CSR，无需扫描全量三元组） ----------
out1_ptr, out1_dst, out1_rel, in1_ptr, in1_dst, in1_rel = build_csr(TR1, NE1)
out2_ptr, out2_dst, out2_rel, in2_ptr, in2_dst, in2_rel = build_csr(TR2, NE2)

MAX_SIDE = int(os.environ.get("EA_MAX", C.get("max_side", 22)))
CAP_SIDE = int(os.environ.get("EA_CAP", C.get("cap_side", 26)))


def build_side_csr(seed_raw, e2u, u2e, o_ptr, o_dst, o_rel, i_ptr, i_dst, i_rel, d_u, max_nodes=None, hub_cap=300, l1max=20):
    max_nodes = max_nodes or MAX_SIDE
    su = e2u[seed_raw]
    S = {su}
    byrel = collections.defaultdict(list)
    for k in range(int(o_ptr[su]), int(o_ptr[su + 1])):
        o = int(o_dst[k])
        if o != su and int(d_u[o]) <= hub_cap:
            byrel[int(o_rel[k])].append(o)
    for k in range(int(i_ptr[su]), int(i_ptr[su + 1])):
        o = int(i_dst[k])
        if o != su and int(d_u[o]) <= hub_cap:
            byrel[int(i_rel[k])].append(o)
    l1 = []
    for r_i, lst in byrel.items():
        l1 += sorted(set(lst), key=lambda x: -int(d_u[x]))[:5]
    l1 = sorted(set(l1), key=lambda x: -int(d_u[x]))[:l1max]
    S.update(l1)
    frontier = list(l1)
    depth = 2
    while len(S) < max_nodes and frontier and depth <= 3:
        cand = collections.Counter()
        for o in frontier:
            for k in range(int(o_ptr[o]), int(o_ptr[o + 1])):
                x = int(o_dst[k])
                if x not in S and x != su and int(d_u[x]) <= hub_cap:
                    cand[x] += 1
            for k in range(int(i_ptr[o]), int(i_ptr[o + 1])):
                x = int(i_dst[k])
                if x not in S and x != su and int(d_u[x]) <= hub_cap:
                    cand[x] += 1
        if not cand:
            break
        nxt = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -int(d_u[kv[0]])))[: max(0, max_nodes - len(S))]]
        S.update(nxt)
        frontier = nxt
        depth += 1
    return {u2e[u] for u in S}


# 选种子：优先配置里能对上、且两侧度数适中的一对
seed_pair = None
for na, nb in C["seeds"]:
    ia = next((i for i, n in ent1.items() if n == na), None)
    ib = next((i for i, n in ent2.items() if n == nb), None)
    if ia is not None and ib is not None:
        if a2b.get(ia) == ib or b2a.get(ib) == ia:
            seed_pair = (ia, ib); break
        if seed_pair is None:
            seed_pair = (ia, ib)
if seed_pair is None:
    seed_pair = max(all_pairs, key=lambda p: min(d1[p[0]], d2[p[1]]) if 6 <= min(d1[p[0]], d2[p[1]]) <= 60 else 0)
sa, sb = seed_pair
print("seed", ent1[sa], "<->", ent2[sb], "deg", d1[sa], d2[sb], "aligned:", a2b.get(sa) == sb)

S1 = build_side_csr(sa, e2u1, u2e1, out1_ptr, out1_dst, out1_rel, in1_ptr, in1_dst, in1_rel, d1_u)
S2 = build_side_csr(sb, e2u2, u2e2, out2_ptr, out2_dst, out2_rel, in2_ptr, in2_dst, in2_rel, d2_u)


def side_edges_csr(S_raw, e2u, u2e, i2r, o_ptr, o_dst, o_rel, relmap):
    S_u = {e2u[e] for e in S_raw}
    pe = collections.OrderedDict()
    for u in sorted(S_u):
        hu = u2e[u]
        for k in range(int(o_ptr[u]), int(o_ptr[u + 1])):
            v = int(o_dst[k])
            if v in S_u and u != v:
                tv = u2e[v]
                rr = i2r[int(o_rel[k])]
                key = (hu, tv) if hu < tv else (tv, hu)
                pe.setdefault(key, []).append((hu, rr, tv))
    merged = []
    for ts in pe.values():
        seen_t = set(); uniq = []
        for x in ts:
            if x not in seen_t:
                seen_t.add(x); uniq.append(x)
        h0, r0, t0 = uniq[0]
        rels = [{"r": REL_GLOSS.get(relmap.get(r, ""), relmap.get(r, str(r))),
                 "full": relmap.get(r, str(r)), "dir": 1 if h == h0 else -1}
                for h, r, t in uniq]
        merged.append((h0, r0, t0, rels))
    return merged


# 对齐补全：把已选节点的对齐伙伴补进另一侧，让视野里出现更多「对齐线」
for _ in range(2):
    for a in list(S1):
        b = a2b.get(a)
        if b is not None and b not in S2 and len(S2) < CAP_SIDE: S2.add(b)
    for b in list(S2):
        a = b2a.get(b)
        if a is not None and a not in S1 and len(S1) < CAP_SIDE: S1.add(a)
E1 = side_edges_csr(S1, e2u1, u2e1, i2r1, out1_ptr, out1_dst, out1_rel, rel1)
E2 = side_edges_csr(S2, e2u2, u2e2, i2r2, out2_ptr, out2_dst, out2_rel, rel2)
print("side subgraphs", len(S1), len(E1), len(S2), len(E2))

ent_ = {"A": ent1, "B": ent2}


def node(ent, side, seed, subdeg, gdeg, attrs, descs, lbl_set):
    d = subdeg[ent]; g = gdeg.get(ent, 0)
    r = 13.0 if ent == seed else round(min(10.0, 3.8 + math.sqrt(d) * 1.35), 1)
    attrs_list = [[pk, val] for pk, val in attrs.get(ent, [])[:8]]
    return {"id": f"{side}{ent}", "eid": ent, "n": ent_[side].get(ent, str(ent)), "s": side,
            "d": d, "g": g, "r": r,
            "lbl": ent in lbl_set,
            "attrs": attrs_list,
            "desc": (descs.get(ent) or "")[:240]}


# 子图度
sd1 = collections.Counter()
for h, r, t, _ in E1: sd1[h] += 1; sd1[t] += 1
sd2 = collections.Counter()
for h, r, t, _ in E2: sd2[h] += 1; sd2[t] += 1
for e in S1: sd1.setdefault(e, 0)
for e in S2: sd2.setdefault(e, 0)

orderA = sorted(S1, key=lambda x: (x != sa, -sd1[x], ent1[x]))
orderB = sorted(S2, key=lambda x: (x != sb, -sd2[x], ent2[x]))
lblA = set(orderA[:12]) | {sa}
lblB = set(orderB[:12]) | {sb}
nodes = []
for e in orderA:
    nd = node(e, "A", sa, sd1, d1, at1, desc1, lblA)
    if e in trans: nd["alt"] = trans[e]
    nodes.append(nd)
Aidx = {e: i for i, e in enumerate(orderA)}
Bidx = {}
off = len(nodes)
for j, e in enumerate(orderB):
    nodes.append(node(e, "B", sb, sd2, d2, at2, desc2, lblB))
    Bidx[e] = off + j

# 对齐关系（落在两侧子图内的全部对齐对）
train_pair_set = set(pairs_by_split["train"])
valid_pair_set = set(pairs_by_split["valid"])
align = []
for e, i in Aidx.items():
    b = a2b.get(e)
    if b is not None and b in Bidx:
        align.append({"a": i, "b": Bidx[b], "main": bool(e == sa and b == sb),
                      "split": "train" if (e, b) in train_pair_set else ("valid" if (e, b) in valid_pair_set else "test")})
for a in align:
    nodes[a["a"]]["al"] = a["b"]; nodes[a["b"]]["al"] = a["a"]

links = []
for h, r, t, rels in E1:
    links.append({"s": Aidx[h], "t": Aidx[t], "r": REL_GLOSS.get(rel1.get(r, ""), rel1.get(r, str(r))), "full": rel1.get(r, str(r)), "rels": rels})
for h, r, t, rels in E2:
    links.append({"s": Bidx[h], "t": Bidx[t], "r": REL_GLOSS.get(rel2.get(r, ""), rel2.get(r, str(r))), "full": rel2.get(r, str(r)), "rels": rels})

graph_desc = (f"种子对齐对：<b>{ent1[sa]}</b> ↔ <b>{ent2[sb]}</b>。左图（{C['lang'].split('-')[0].upper()} DBpedia）取它的 2 跳邻域 "
              f"<b>{len(S1)}</b> 个实体 / <b>{len(E1)}</b> 条关系三元组，右图（英文 DBpedia）取 <b>{len(S2)}</b> 个实体 / <b>{len(E2)}</b> 条三元组；"
              f"两侧子图内共有 <b>{len(align)}</b> 组对齐对落在视野里（绿色虚线，其中粗线是种子对）。")

base = {
    "meta": {
        "task": "entity-alignment", "dataset": f"DBP15K（{C['lang']}）", "lang": C["lang"],
        "left": f"{C['lang'].split('-')[0].upper()} DBpedia", "right": "英文 DBpedia",
        "entities": [len(ent1), len(ent2)],
        "relations": [len(rel1), len(rel2)],
        "rel_triples": [len(TR1), len(TR2)],
        "attr_triples": [na1, na2],
        "pair_splits": {k: len(v) for k, v in pairs_by_split.items()},
        "align_total": len(all_pairs),
        "align_cov": [round(100 * len(all_pairs) / len(ent1), 1), round(100 * len(all_pairs) / len(ent2), 1)],
        "entities_with_attrs": [len(at1), len(at2)],
        "avg_degree": [round(float(d1_u.sum()) / len(ent1), 2), round(float(d2_u.sum()) / len(ent2), 2)],
        "median_degree": [int(np.sort(d1_u)[len(ent1) // 2]), int(np.sort(d2_u)[len(ent2) // 2])],
        "max_degree": [int(d1_u.max()), int(d2_u.max())],
        "aligned_avg_deg": aligned_avg_deg,
        "unaligned_avg_deg": unaligned_avg_deg,
        "seed": {"a": ent1[sa], "b": ent2[sb], "seed_a": sa, "seed_b": sb},
        "paper": "Sun et al., 2017 / 2018（DBP15K）",
    },
    "degree": {"left": ccdf1, "right": ccdf2},
    "top_rels": {"left": top1, "right": top2},
    "name_sim": {"hist": hist, "stats": sim_stats},
    "struct_sim": {"hist": shist, "stats": struct_stats},
    "deg_scatter": deg_scatter,
    "examples": example_rows,
    "graph": {"nodes": nodes, "links": links, "align": align, "desc": graph_desc, "seedA": sa, "seedB": sb,
              "n_align_total": len(all_pairs)},
}

json.dump(base, open(os.path.join(OUTD, "base.json"), "w", encoding="utf-8"), ensure_ascii=False)
print("wrote", os.path.join(OUTD, "base.json"), os.path.getsize(os.path.join(OUTD, "base.json")) // 1024, "KB",
      "nodes", len(nodes), "links", len(links), "align", len(align))
