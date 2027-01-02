#!/usr/bin/env python3
"""实体对齐数据集（DBP15K 三个语言对）流水线：解析两图 + 对齐对 -> out/EA_<LANG>/base.json"""
import os, sys, re, json, pickle, collections, random, math
import urllib.parse, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "out")
random.seed(42)

CFG = {
    "zh": {"lang": "ZH-EN", "dir": "DBP15K_ZH_EN", "split_char": "\t", "seeds": [("阿尔伯特·爱因斯坦", "Albert Einstein"), ("清华大学", "Tsinghua University"), ("北京大学", "Peking University")], "max_side": 22, "cap_side": 26},
    "ja": {"lang": "JA-EN", "dir": "DBP15K_JA_EN", "split_char": "\t", "seeds": [("フリードリヒ・ニーチェ", "Friedrich Nietzsche"), ("プラトン", "Plato"), ("日本", "Japan")], "max_side": 10, "cap_side": 12},
    "fr": {"lang": "FR-EN", "dir": "DBP15K_FR_EN", "split_char": "\t", "seeds": [("René Descartes", "René Descartes"), ("Napoléon Ier", "Napoleon"), ("Paris", "Paris")], "max_side": 12, "cap_side": 14},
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

def rd(p):
    return open(p, encoding="utf-8").read().splitlines()

def unq(u):
    return urllib.parse.unquote(u).replace("_", " ")

def norm_uri(u):
    return unq(u.strip())

# ---------- 实体 / 关系 ----------
def load_ents(path):
    ent, key = {}, {}
    for l in rd(path):
        i, u = l.split("\t", 1)
        name = norm_uri(u).rsplit("/", 1)[-1]
        ent[int(i)] = name
        key[norm_uri(u)] = int(i)
    return ent, key

ent1, key1 = load_ents(os.path.join(DS, "src", "ent_ids_1"))
ent2, key2 = load_ents(os.path.join(DS, "tgt", "ent_ids_2"))

def load_rels(path):
    r = {}
    for l in rd(path):
        i, u = l.split("\t", 1)
        r[int(i)] = norm_uri(u).rsplit("/", 1)[-1]
    return r

rel1, rel2 = load_rels(os.path.join(DS, "src", "rel_ids_1")), load_rels(os.path.join(DS, "tgt", "rel_ids_2"))

def load_triples(path):
    out = []
    for l in rd(path):
        p = l.split("\t")
        if len(p) == 3:
            out.append((int(p[0]), int(p[1]), int(p[2])))
    return out

tr1, tr2 = load_triples(os.path.join(DS, "src", "triples_1")), load_triples(os.path.join(DS, "tgt", "triples_2"))
print("ents", len(ent1), len(ent2), "rels", len(rel1), len(rel2), "triples", len(tr1), len(tr2))

# ---------- 属性三元组 ----------
ATTR_RE = re.compile(r'^<([^>]+)>\s+<([^>]+)>\s+(.*?)\s*\.\s*$')

def load_attrs(path, key_map):
    attrs = collections.defaultdict(list)
    n = 0
    for l in rd(path):
        m = ATTR_RE.match(l)
        if not m:
            continue
        n += 1
        s = norm_uri(m.group(1))
        eid = key_map.get(s)
        if eid is None:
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
for sp in ("train", "valid", "test"):
    rows = []
    for l in rd(os.path.join(DS, "pairs", f"{sp}_links")):
        a, b = l.split("\t")
        ia, ib = key1.get(norm_uri(a)), key2.get(norm_uri(b))
        if ia is None or ib is None:
            continue
        rows.append((ia, ib))
        a2b[ia] = ib; b2a[ib] = ia
    pairs_by_split[sp] = rows
    print(sp, len(rows))
all_pairs = pairs_by_split["train"] + pairs_by_split["valid"] + pairs_by_split["test"]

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

# ---------- 度数 / CCDF ----------
def degrees(triples, ents):
    d = collections.Counter()
    for h, r, t in triples:
        d[h] += 1; d[t] += 1
    for e in ents:
        d.setdefault(e, 0)
    return d

d1, d2 = degrees(tr1, ent1), degrees(tr2, ent2)

# ---------- 结构同构度（邻居对齐重叠率）与对齐度数偏差 ----------
nbr1 = collections.defaultdict(set)
for h, r, t in tr1:
    if h != t:
        nbr1[h].add(t); nbr1[t].add(h)
nbr2 = collections.defaultdict(set)
for h, r, t in tr2:
    if h != t:
        nbr2[h].add(t); nbr2[t].add(h)

sjs = []
for a, b in all_pairs:
    n1, n2 = nbr1[a], nbr2[b]
    m = sum(1 for u in n1 if a2b.get(u) in n2)
    u_tot = len(n1) + len(n2) - m
    sjs.append(m / u_tot if u_tot > 0 else 0.0)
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

def ccdf(deg, ents):
    cnt = collections.Counter(deg.get(e, 0) for e in ents)
    mx = max(cnt); tot = len(ents); surv = 0; arr = []
    for k in range(mx, 0, -1):
        surv += cnt.get(k, 0)
        if k <= 30 or k % 10 == 0 or k == mx:
            arr.append({"k": k, "p": round(surv / tot, 6)})
    arr.reverse()
    return arr

ccdf1, ccdf2 = ccdf(d1, ent1), ccdf(d2, ent2)

# ---------- 关系频次 ----------
def top_rels(triples, relmap, k=8):
    c = collections.Counter(relmap.get(r, str(r)) for h, r, t in triples)
    out = []
    for name, n in c.most_common(k):
        out.append({"rel": name, "gloss": REL_GLOSS.get(name, name), "n": n})
    return out

top1, top2 = top_rels(tr1, rel1), top_rels(tr2, rel2)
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

# ---------- 双图子图 ----------
out_e1 = collections.defaultdict(list); in_e1 = collections.defaultdict(list)
out_e2 = collections.defaultdict(list); in_e2 = collections.defaultdict(list)
for h, r, t in tr1: out_e1[h].append((r, t)); in_e1[t].append((r, h))
for h, r, t in tr2: out_e2[h].append((r, t)); in_e2[t].append((r, h))

def nbrs(e, out_e, in_e):
    return [(r, t) for r, t in out_e[e]] + [(r, h) for r, h in in_e[e]]

MAX_SIDE = int(os.environ.get("EA_MAX", C.get("max_side", 22)))
CAP_SIDE = int(os.environ.get("EA_CAP", C.get("cap_side", 26)))

def build_side(seed, out_e, in_e, triples, deg, ents, max_nodes=None, hub_cap=300, l1max=11):
    max_nodes = max_nodes or MAX_SIDE
    S = {seed}
    byrel = collections.defaultdict(list)
    for r, o in nbrs(seed, out_e, in_e):
        if o != seed and deg[o] <= hub_cap:
            byrel[r].append(o)
    l1 = []
    for r, lst in byrel.items():
        l1 += sorted(set(lst), key=lambda x: -deg[x])[:3]
    l1 = sorted(set(l1), key=lambda x: -deg[x])[:l1max]
    S.update(l1)
    cand = collections.Counter()
    for o in l1:
        for r, x in nbrs(o, out_e, in_e):
            if x not in S and x != seed and deg[x] <= hub_cap:
                cand[x] += 1
    l2 = [x for x, _ in sorted(cand.items(), key=lambda kv: (-kv[1], -deg[kv[0]]))[:max_nodes - len(S)]]
    S.update(l2)
    pe = {}
    for h, r, t in triples:
        if h in S and t in S and h != t:
            k = (h, t) if h < t else (t, h)
            if k not in pe:
                pe[k] = (h, r, t)
    return S, list(pe.values())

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

S1, E1 = build_side(sa, out_e1, in_e1, tr1, d1, ent1)
S2, E2 = build_side(sb, out_e2, in_e2, tr2, d2, ent2)

def side_edges(S, triples, relmap):
    pe = collections.OrderedDict()
    for h, r, t in triples:
        if h in S and t in S and h != t:
            k = (h, t) if h < t else (t, h)
            pe.setdefault(k, []).append((h, r, t))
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
E1, E2 = side_edges(S1, tr1, rel1), side_edges(S2, tr2, rel2)
print("side subgraphs", len(S1), len(E1), len(S2), len(E2))

def node(ent, side, S, seed, subdeg, gdeg, attrs, descs, relmap):
    d = subdeg[ent]; g = gdeg.get(ent, 0)
    r = 13.0 if side == "A" and ent == seed or side == "B" and ent == seed else round(min(10.5, 4.0 + math.sqrt(d) * 1.45), 1)
    attrs_list = [[pk, val] for pk, val in attrs.get(ent, [])[:8]]
    return {"id": f"{side}{ent}", "eid": ent, "n": ent_[side].get(ent, str(ent)), "s": side,
            "d": d, "g": g, "r": r,
            "lbl": (ent == seed) or (d >= 3),
            "attrs": attrs_list,
            "desc": (descs.get(ent) or "")[:240]}

ent_ = {"A": ent1, "B": ent2}
# 子图度
sd1 = collections.Counter()
for h, r, t, _ in E1: sd1[h] += 1; sd1[t] += 1
sd2 = collections.Counter()
for h, r, t, _ in E2: sd2[h] += 1; sd2[t] += 1
for e in S1: sd1.setdefault(e, 0)
for e in S2: sd2.setdefault(e, 0)

nodes = []
for e in sorted(S1, key=lambda x: (x != sa, -sd1[x], ent1[x])):
    nd = node(e, "A", S1, sa, sd1, d1, at1, desc1, rel1)
    if e in trans: nd["alt"] = trans[e]
    nodes.append(nd)
Aidx = {e: i for i, e in enumerate(sorted(S1, key=lambda x: (x != sa, -sd1[x], ent1[x])))}
Bidx = {}
off = len(nodes)
for j, e in enumerate(sorted(S2, key=lambda x: (x != sb, -sd2[x], ent2[x]))):
    nodes.append(node(e, "B", S2, sb, sd2, d2, at2, desc2, rel2))
    Bidx[e] = off + j

# 对齐关系（落在两侧子图内的全部对齐对）
align = []
for e, i in Aidx.items():
    b = a2b.get(e)
    if b is not None and b in Bidx:
        align.append({"a": i, "b": Bidx[b], "main": bool(e == sa and b == sb),
                      "split": "train" if (e, b) in set(pairs_by_split["train"]) else ("valid" if (e, b) in set(pairs_by_split["valid"]) else "test")})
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
        "rel_triples": [len(tr1), len(tr2)],
        "attr_triples": [na1, na2],
        "pair_splits": {k: len(v) for k, v in pairs_by_split.items()},
        "align_total": len(all_pairs),
        "align_cov": [round(100 * len(all_pairs) / len(ent1), 1), round(100 * len(all_pairs) / len(ent2), 1)],
        "entities_with_attrs": [len(at1), len(at2)],
        "avg_degree": [round(sum(d1.values()) / len(ent1), 2), round(sum(d2.values()) / len(ent2), 2)],
        "median_degree": [sorted(d1.values())[len(ent1) // 2], sorted(d2.values())[len(ent2) // 2]],
        "max_degree": [max(d1.values()), max(d2.values())],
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
