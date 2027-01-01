#!/usr/bin/env python3
"""Step 2: 用 numpy 训练 TransE（FB15k-237），过滤评测 valid MRR，t-SNE 降维 -> out/emb.npz, out/scatter.json"""
import json, os, time, random, collections
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "FB15k-237")
OUT = os.path.join(ROOT, "out")
rng = np.random.default_rng(42)

def load(split):
    with open(os.path.join(DATA, f"{split}.txt")) as f:
        return [tuple(l.rstrip("\n").split("\t")) for l in f if l.strip()]

train, valid, test = load("train"), load("valid"), load("test")
all_triples = train + valid + test
ents = sorted({e for h, r, t in all_triples for e in (h, t)})
rels = sorted({r for h, r, t in all_triples})
eidx = {e: i for i, e in enumerate(ents)}
ridx = {r: i for i, r in enumerate(rels)}
NE, NR = len(ents), len(rels)

names = {}
with open(os.path.join(ROOT, "data", "FB15k_mid2name.txt"), encoding="utf-8") as f:
    for l in f:
        p = l.rstrip("\n").split("\t")
        if len(p) >= 2:
            names[p[0]] = p[1].replace("_", " ").strip()

def to_idx(ts):
    return np.array([[eidx[h], ridx[r], eidx[t]] for h, r, t in ts], dtype=np.int64)

TR = to_idx(train); VA = to_idx(valid); TE = to_idx(test)

# ---------- TransE 训练 ----------
D = 100
MARGIN = 1.0
LR = 0.05
BATCH = 4096
EPOCHS = 120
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
        neg = rng.integers(0, NE, len(idx))
        # 尾部替换的负样本 (h, r, t')：对每个 active 样本，
        # 梯度 h: a-b, r: a-b, t: -a, t': +b（其中 a、b 为单位化的 pos / neg 差值向量）
        pos = E[h] + R[r] - E[t]
        negd = E[h] + R[r] - E[neg]
        sp = np.sqrt((pos * pos).sum(1) + eps); sn = np.sqrt((negd * negd).sum(1) + eps)
        active = (MARGIN + sp - sn) > 0
        if active.any():
            ia = np.where(active)[0]
            hh, rr, tt, nn = h[ia], r[ia], t[ia], neg[ia]
            a = pos[ia] / sp[ia, None]; b = negd[ia] / sn[ia, None]
            gh = a - b; gt = -a; gn = b
            np.add.at(E2, hh, gh * gh); np.add.at(E, hh, -LR * gh / (np.sqrt(E2[hh]) + eps))
            np.add.at(R2, rr, gh * gh); np.add.at(R, rr, -LR * gh / (np.sqrt(R2[rr]) + eps))
            np.add.at(E2, tt, gt * gt); np.add.at(E, tt, -LR * gt / (np.sqrt(E2[tt]) + eps))
            np.add.at(E2, nn, gn * gn); np.add.at(E, nn, -LR * gn / (np.sqrt(E2[nn]) + eps))
    # 归一化实体向量
    E /= (np.linalg.norm(E, axis=1, keepdims=True) + 1e-12)
    if (ep + 1) % 10 == 0:
        print(f"epoch {ep+1}/{EPOCHS}  {time.time()-t0:.1f}s")

print("train done", round(time.time() - t0, 1), "s")

# ---------- 过滤评测（valid） ----------
# 全部真值（用于 filtered 设置）
true_tails = collections.defaultdict(set)
true_heads = collections.defaultdict(set)
for h, r, t in all_triples:
    true_tails[(h, r)].add(t)
    true_heads[(r, t)].add(h)

def evaluate(triples, n_eval=1000, seed=0):
    rs = np.random.default_rng(seed)
    pick = rs.choice(len(triples), min(n_eval, len(triples)), replace=False)
    E2n = (E * E).sum(1)
    ranks_t, ranks_h = [], []
    for i in pick:
        h, r, t = triples[i]
        h = int(h); r = int(r); t = int(t)
        # tail prediction
        q = E[h] + R[r]
        sc = E2n + (q * q).sum() - 2 * (E @ q)
        target = sc[t]
        filt = [eidx[x] for x in true_tails[(ents[h], rels[r])] if x != ents[t]]
        sc2 = sc.copy(); sc2[filt] = np.inf
        rank = int((sc2 < target).sum()) + 1
        ranks_t.append(rank)
        # head prediction
        q = E[t] - R[r]
        sc = E2n + (q * q).sum() - 2 * (E @ q)
        target = sc[h]
        filt = [eidx[x] for x in true_heads[(rels[r], ents[t])] if x != ents[h]]
        sc2 = sc.copy(); sc2[filt] = np.inf
        ranks_h.append(int((sc2 < target).sum()) + 1)
    ranks = np.array(ranks_t + ranks_h)
    return {"MRR": float((1.0 / ranks).mean()), "Hits@1": float((ranks <= 1).mean()),
            "Hits@3": float((ranks <= 3).mean()), "Hits@10": float((ranks <= 10).mean()),
            "n": len(ranks)}

t1 = time.time()
metrics = evaluate(VA, n_eval=1000)
print("valid metrics:", {k: round(v, 4) if isinstance(v, float) else v for k, v in metrics.items()}, round(time.time() - t1, 1), "s")

# ---------- 全图 Louvain 社区（用于散点着色） ----------
import networkx as nx
G = nx.Graph(); G.add_nodes_from(range(NE))
for h, r, t in TR:
    if h != t:
        G.add_edge(int(h), int(t))
comms = nx.community.louvain_communities(G, seed=42, resolution=1.0)
comms = sorted(comms, key=len, reverse=True)
print("louvain communities:", len(comms), "top sizes", [len(c) for c in comms[:10]])
c_of = np.zeros(NE, dtype=np.int32)
for ci, c in enumerate(comms):
    for x in c:
        c_of[x] = ci
TOPN = 8
c_of_vis = np.where(c_of < TOPN, c_of, -1)

# 每社区命名：最高频的前两个实体名拼接
deg = np.zeros(NE, dtype=np.int32)
for h, r, t in TR:
    deg[h] += 1; deg[t] += 1
comm_names = {}
for ci in range(TOPN):
    mem = np.where(c_of == ci)[0]
    top = sorted(mem, key=lambda x: -deg[x])[:3]
    nm = names.get(ents[top[0]], ents[top[0]])
    comm_names[int(ci)] = nm[:26] + ("…" if len(nm) > 26 else "")
    print("community", ci, len(mem), "->", comm_names[int(ci)], "| top:", [names.get(ents[x], ents[x]) for x in top])

# ---------- 采样 + t-SNE ----------
rng2 = np.random.default_rng(7)
sample = []
per = 140
for ci in range(TOPN):
    mem = np.where(c_of == ci)[0]
    if len(mem) <= per:
        sample.extend(mem.tolist())
    else:
        # 一半取高度数，一半随机
        top = sorted(mem, key=lambda x: -deg[x])[: per // 2]
        rest = [x for x in mem if x not in set(top)]
        sample.extend(top + list(rng2.choice(rest, per - len(top), replace=False)))
# 再从其余小社区随机补 80 个（灰色「其他社区」）
rest_c = np.where(c_of >= TOPN)[0]
if len(rest_c):
    sample.extend(rng2.choice(rest_c, min(80, len(rest_c)), replace=False).tolist())
sample = np.array(sorted(set(sample)), dtype=np.int64)
print("tsne sample:", len(sample))

X = E[sample].copy()
from sklearn.manifold import TSNE
tsne = TSNE(n_components=2, perplexity=30, init="pca", learning_rate="auto", random_state=42, max_iter=750)
Y = tsne.fit_transform(X)
# 归一化到 [0,1]
Y = (Y - Y.min(0)) / (Y.max(0) - Y.min(0) + 1e-9)
print("tsne done", round(time.time() - t0, 1), "s")

points = []
for k, ei in enumerate(sample):
    points.append({"x": round(float(Y[k, 0]), 4), "y": round(float(Y[k, 1]), 4),
                   "c": int(c_of_vis[ei]), "d": int(deg[ei]),
                   "n": names.get(ents[ei], ents[ei]), "m": ents[ei]})
scatter = {"points": points,
           "comms": [{"id": i, "name": comm_names[i], "size": len(comms[i])} for i in range(TOPN)],
           "perplexity": 30, "dim": D}

np.savez_compressed(os.path.join(OUT, "emb.npz"), E=E, R=R, ents=np.array(ents), rels=np.array(rels))
with open(os.path.join(OUT, "scatter.json"), "w", encoding="utf-8") as f:
    json.dump(scatter, f, ensure_ascii=False)
with open(os.path.join(OUT, "transe_metrics.json"), "w", encoding="utf-8") as f:
    json.dump({"metrics": metrics, "dim": D, "epochs": EPOCHS, "margin": MARGIN,
               "neg": "uniform, 1 neg/triple, 50% head / 50% tail"},
              f, ensure_ascii=False)
print("wrote scatter.json", os.path.getsize(os.path.join(OUT, "scatter.json")) // 1024, "KB")
print("wrote emb.npz")
