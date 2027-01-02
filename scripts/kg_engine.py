#!/usr/bin/env python3
"""百万级知识图谱向量化分析内核（NumPy + 可选 SciPy，零额外重依赖）。

全部核心计算在紧凑 int32/int64 数组与 CSR 邻接表上完成，避免百万级 Python 字符串元组与 networkx 整图开销。
"""
from array import array
import collections
import math
import numpy as np

try:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components as _scipy_cc
except Exception:  # pragma: no cover
    coo_matrix = None
    _scipy_cc = None


def _isin_sorted(query: np.ndarray, sorted_keys: np.ndarray) -> np.ndarray:
    if len(query) == 0 or len(sorted_keys) == 0:
        return np.zeros(len(query), dtype=bool)
    pos = np.searchsorted(sorted_keys, query)
    valid = pos < len(sorted_keys)
    out = np.zeros(len(query), dtype=bool)
    if valid.any():
        out[valid] = sorted_keys[pos[valid]] == query[valid]
    return out


def build_csr(hrt: np.ndarray, ne: int):
    """从 (M, 3) int32 三元组数组构建出边/入边 CSR 索引（零 Python 列表开销）。"""
    if len(hrt) == 0:
        empty_ptr = np.zeros(ne + 1, dtype=np.int64)
        empty_i32 = np.empty(0, dtype=np.int32)
        return empty_ptr, empty_i32, empty_i32, empty_ptr.copy(), empty_i32, empty_i32
    h = hrt[:, 0]
    r = hrt[:, 1]
    t = hrt[:, 2]

    out_cnt = np.bincount(h, minlength=ne)
    out_ptr = np.empty(ne + 1, dtype=np.int64)
    out_ptr[0] = 0
    np.cumsum(out_cnt, out=out_ptr[1:])
    o_ord = np.argsort(h, kind="quicksort")
    out_dst = np.ascontiguousarray(t[o_ord], dtype=np.int32)
    out_rel = np.ascontiguousarray(r[o_ord], dtype=np.int32)

    in_cnt = np.bincount(t, minlength=ne)
    in_ptr = np.empty(ne + 1, dtype=np.int64)
    in_ptr[0] = 0
    np.cumsum(in_cnt, out=in_ptr[1:])
    i_ord = np.argsort(t, kind="quicksort")
    in_dst = np.ascontiguousarray(h[i_ord], dtype=np.int32)
    in_rel = np.ascontiguousarray(r[i_ord], dtype=np.int32)
    return out_ptr, out_dst, out_rel, in_ptr, in_dst, in_rel


def build_csr_with_ts(hrt: np.ndarray, ts_arr: np.ndarray, ne: int):
    """构建带时间戳对齐的出边/入边 CSR 索引（供时序知识图谱时间切片使用）。"""
    if len(hrt) == 0:
        empty_ptr = np.zeros(ne + 1, dtype=np.int64)
        empty_i32 = np.empty(0, dtype=np.int32)
        empty_i64 = np.empty(0, dtype=np.int64)
        return empty_ptr, empty_i32, empty_i32, empty_i64, empty_ptr.copy(), empty_i32, empty_i32, empty_i64
    h, r, t = hrt[:, 0], hrt[:, 1], hrt[:, 2]
    out_cnt = np.bincount(h, minlength=ne)
    out_ptr = np.empty(ne + 1, dtype=np.int64)
    out_ptr[0] = 0
    np.cumsum(out_cnt, out=out_ptr[1:])
    o_ord = np.argsort(h, kind="quicksort")
    out_dst = np.ascontiguousarray(t[o_ord], dtype=np.int32)
    out_rel = np.ascontiguousarray(r[o_ord], dtype=np.int32)
    out_ts = np.ascontiguousarray(ts_arr[o_ord], dtype=np.int64)

    in_cnt = np.bincount(t, minlength=ne)
    in_ptr = np.empty(ne + 1, dtype=np.int64)
    in_ptr[0] = 0
    np.cumsum(in_cnt, out=in_ptr[1:])
    i_ord = np.argsort(t, kind="quicksort")
    in_dst = np.ascontiguousarray(h[i_ord], dtype=np.int32)
    in_rel = np.ascontiguousarray(r[i_ord], dtype=np.int32)
    in_ts = np.ascontiguousarray(ts_arr[i_ord], dtype=np.int64)
    return out_ptr, out_dst, out_rel, out_ts, in_ptr, in_dst, in_rel, in_ts


def build_undirected_nbr_csr(hrt: np.ndarray, ne: int):
    """构建无向去重邻接 CSR（过滤自环），供 EA 结构同构度等快速集合运算使用。"""
    if len(hrt) == 0 or ne == 0:
        return np.zeros(ne + 1, dtype=np.int64), np.empty(0, dtype=np.int32)
    h = hrt[:, 0]
    t = hrt[:, 2]
    mask = h != t
    h = h[mask]
    t = t[mask]
    if len(h) == 0:
        return np.zeros(ne + 1, dtype=np.int64), np.empty(0, dtype=np.int32)
    u = np.concatenate([h, t])
    v = np.concatenate([t, h])
    keys = np.unique(u.astype(np.int64) * ne + v.astype(np.int64))
    uu = (keys // ne).astype(np.int32)
    vv = (keys % ne).astype(np.int32)
    cnt = np.bincount(uu, minlength=ne)
    ptr = np.empty(ne + 1, dtype=np.int64)
    ptr[0] = 0
    np.cumsum(cnt, out=ptr[1:])
    return ptr, np.ascontiguousarray(vv, dtype=np.int32)


def connected_components_sizes(all_hrt: np.ndarray, ne: int):
    """计算全图无向连通分量大小（降序），优先走 C 级 SciPy csgraph，回退扁平 int32 并查集。"""
    if ne == 0:
        return []
    if len(all_hrt) == 0:
        return [1] * ne
    h = all_hrt[:, 0]
    t = all_hrt[:, 2]
    mask = h != t
    hm = h[mask]
    tm = t[mask]
    if len(hm) == 0:
        return [1] * ne
    if coo_matrix is not None and _scipy_cc is not None:
        data = np.ones(len(hm), dtype=np.int8)
        mat = coo_matrix((data, (hm, tm)), shape=(ne, ne))
        _, labels = _scipy_cc(mat, directed=False, return_labels=True)
        sizes = np.bincount(labels)
        sizes.sort()
        return sizes[::-1].tolist()

    parent = array("i", range(ne))
    for a, b in zip(hm.tolist(), tm.tolist()):
        ra = a
        while parent[ra] != ra:
            parent[ra] = parent[parent[ra]]
            ra = parent[ra]
        rb = b
        while parent[rb] != rb:
            parent[rb] = parent[parent[rb]]
            rb = parent[rb]
        if ra != rb:
            parent[ra] = rb
    roots = array("i", (0,)) * ne
    for i in range(ne):
        r = i
        while parent[r] != r:
            parent[r] = parent[parent[r]]
            r = parent[r]
        roots[i] = r
    sizes = np.bincount(np.frombuffer(roots, dtype=np.int32))
    sizes = sizes[sizes > 0]
    sizes.sort()
    return sizes[::-1].tolist()


def unique_triples(hrt: np.ndarray) -> np.ndarray:
    """对 (M, 3) int32 三元组数组去重。"""
    if len(hrt) <= 1:
        return hrt
    c = np.ascontiguousarray(hrt, dtype=np.int32)
    view = c.view(np.dtype((np.void, 12))).ravel()
    _, idx = np.unique(view, return_index=True)
    return c[idx]


def count_duplicates(all_hrt: np.ndarray) -> int:
    if len(all_hrt) <= 1:
        return 0
    c = np.ascontiguousarray(all_hrt, dtype=np.int32)
    view = c.view(np.dtype((np.void, 12))).ravel()
    return int(len(view) - len(np.unique(view)))


def compute_ccdf(deg_arr: np.ndarray, max_points: int = 400):
    """向量化计算无向度双对数 CCDF P(deg >= k)，高最大度数时自动对数采样以保低度精度与体积。"""
    ne = len(deg_arr)
    if ne == 0:
        return []
    u_d, u_c = np.unique(deg_arr, return_counts=True)
    maxd = int(u_d[-1])
    if maxd <= 0:
        return []
    surv_u = np.cumsum(u_c[::-1])[::-1]
    if maxd <= 3600:
        ks = [k for k in range(1, maxd + 1) if k <= 40 or k % 10 == 0 or k == maxd]
    else:
        low = list(range(1, 41))
        n_hi = max(50, max_points - len(low) - 1)
        hi = np.unique(np.geomspace(41, maxd, num=n_hi).astype(np.int64)).tolist()
        if not hi or hi[-1] != maxd:
            hi.append(maxd)
        ks = low + hi
    k_arr = np.asarray(ks, dtype=u_d.dtype)
    idx = np.searchsorted(u_d, k_arr, side="left")
    surv = np.where(idx < len(u_d), surv_u[np.minimum(idx, len(u_d) - 1)], 0)
    return [{"k": int(k), "p": round(float(s) / ne, 6)} for k, s in zip(ks, surv.tolist())]


def _unique_heads_tails_per_rel(hrt: np.ndarray, ne: int, nr: int):
    """向量化计算每种关系的去重头实体数 nh 与去重尾实体数 nt（支持亿级实体不溢出 int64）。"""
    if len(hrt) == 0 or nr == 0 or ne == 0:
        z = np.zeros(nr, dtype=np.int64)
        return z, z
    r64 = hrt[:, 1].astype(np.int64)
    u_rh = np.unique(r64 * ne + hrt[:, 0].astype(np.int64))
    u_rt = np.unique(r64 * ne + hrt[:, 2].astype(np.int64))
    nh = np.bincount((u_rh // ne).astype(np.int32), minlength=nr).astype(np.int64)
    nt = np.bincount((u_rt // ne).astype(np.int32), minlength=nr).astype(np.int64)
    return nh, nt


def compute_cardinality(tr_hrt: np.ndarray, ne: int, nr: int):
    """向量化计算关系基数分布（1-1 / 1-N / N-1 / N-N），复杂度 O(|train| log |train|)。"""
    r_n = np.bincount(tr_hrt[:, 1], minlength=nr) if len(tr_hrt) else np.zeros(nr, dtype=np.int64)
    nh, nt = _unique_heads_tails_per_rel(tr_hrt, ne, nr)
    counts = {"1-1": 0, "1-N": 0, "N-1": 0, "N-N": 0}
    nz = np.where(r_n > 0)[0]
    if len(nz):
        n_v = r_n[nz].astype(np.float64)
        avg_t = n_v / np.maximum(1, nh[nz])
        avg_h = n_v / np.maximum(1, nt[nz])
        h_one = avg_h < 1.5
        t_one = avg_t < 1.5
        counts["1-1"] = int((h_one & t_one).sum())
        counts["1-N"] = int((h_one & (~t_one)).sum())
        counts["N-1"] = int(((~h_one) & t_one).sum())
        counts["N-N"] = int(((~h_one) & (~t_one)).sum())
    return [{"type": k, "rels": counts[k]} for k in ("1-1", "1-N", "N-1", "N-N")]


def compute_lp_diagnostics_vec(tr_hrt, te_hrt, all_hrt, ne, nr, i2e, i2r, rel_gloss_fn, ent_name_fn):
    """向量化计算链路预测三项深度诊断：测试集实体对泄漏、关系语义模式、出入度不对称。"""
    # 1) 测试集实体对泄漏
    if len(te_hrt) > 0 and len(tr_hrt) > 0:
        tr_keys = np.unique(tr_hrt[:, 0].astype(np.int64) * ne + tr_hrt[:, 2].astype(np.int64))
        te_fwd = te_hrt[:, 0].astype(np.int64) * ne + te_hrt[:, 2].astype(np.int64)
        te_rev = te_hrt[:, 2].astype(np.int64) * ne + te_hrt[:, 0].astype(np.int64)
        same_m = _isin_sorted(te_fwd, tr_keys)
        rev_m = _isin_sorted(te_rev, tr_keys)
        nt_len = len(te_hrt)
        rev_hit = int(rev_m.sum())
        same_hit = int(same_m.sum())
        either_hit = int((same_m | rev_m).sum())
        leakage = {
            "available": True, "test_n": nt_len,
            "rev_hit": rev_hit, "rev_pct": round(100 * rev_hit / nt_len, 1),
            "same_hit": same_hit, "same_pct": round(100 * same_hit / nt_len, 1),
            "either_hit": either_hit, "either_pct": round(100 * either_hit / nt_len, 1),
        }
    else:
        leakage = {
            "available": False, "test_n": 0,
            "rev_hit": 0, "rev_pct": 0.0, "same_hit": 0, "same_pct": 0.0, "either_hit": 0, "either_pct": 0.0,
        }

    # 2) 关系语义模式（基于训练集非自环去重边）
    rel_tri_n = np.bincount(tr_hrt[:, 1], minlength=nr) if len(tr_hrt) else np.zeros(nr, dtype=np.int64)
    non_sl = tr_hrt[tr_hrt[:, 0] != tr_hrt[:, 2]] if len(tr_hrt) else tr_hrt
    u_tr = unique_triples(non_sl) if len(non_sl) else non_sl
    rel_pair_n = np.bincount(u_tr[:, 1], minlength=nr) if len(u_tr) else np.zeros(nr, dtype=np.int64)
    sym_cnt = np.zeros(nr, dtype=np.int64)
    inv_co = collections.Counter()

    if len(u_tr) > 0:
        pk = u_tr[:, 0].astype(np.int64) * ne + u_tr[:, 2].astype(np.int64)
        ord_pk = np.argsort(pk, kind="quicksort")
        sp_pk = pk[ord_pk]
        sp_r = u_tr[ord_pk, 1]
        u_pk, starts, counts = np.unique(sp_pk, return_index=True, return_counts=True)
        rev_pk = (u_pk % ne) * ne + (u_pk // ne)
        pos = np.searchsorted(u_pk, rev_pk)
        valid = pos < len(u_pk)
        has_rev = np.zeros(len(u_pk), dtype=bool)
        if valid.any():
            has_rev[valid] = u_pk[pos[valid]] == rev_pk[valid]
        bi_idx = np.where(has_rev)[0]
        if len(bi_idx) > 0:
            rev_idx = pos[bi_idx]
            # 快路径：双向均只有 1 条关系（覆盖绝大部分实体对）
            single = (counts[bi_idx] == 1) & (counts[rev_idx] == 1)
            if single.any():
                r1s = sp_r[starts[bi_idx[single]]]
                r2s = sp_r[starts[rev_idx[single]]]
                eq_m = r1s == r2s
                if eq_m.any():
                    sym_cnt += np.bincount(r1s[eq_m], minlength=nr)
                lt_m = r1s < r2s
                if lt_m.any():
                    packed = r1s[lt_m].astype(np.int64) * nr + r2s[lt_m].astype(np.int64)
                    up, uc = np.unique(packed, return_counts=True)
                    for k_p, c_p in zip(up.tolist(), uc.tolist()):
                        inv_co[(k_p // nr, k_p % nr)] += int(c_p)
            # 慢路径：仅对双向存在多条平行关系的少量实体对做集合交叉
            multi_pos = np.where(~single)[0]
            for mp in multi_pos.tolist():
                i1 = int(bi_idx[mp])
                i2 = int(rev_idx[mp])
                rs1 = sp_r[starts[i1] : starts[i1] + counts[i1]].tolist()
                rs2 = sp_r[starts[i2] : starts[i2] + counts[i2]].tolist()
                rs2_set = set(rs2)
                for r1 in rs1:
                    if r1 in rs2_set:
                        sym_cnt[r1] += 1
                    for r2 in rs2:
                        if r1 < r2:
                            inv_co[(r1, r2)] += 1

    sym_rates = np.zeros(nr, dtype=np.float64)
    nz_r = rel_pair_n > 0
    sym_rates[nz_r] = sym_cnt[nz_r] / rel_pair_n[nz_r]

    in_inv = set()
    inv_pairs_list = []
    for (r1, r2), co in inv_co.items():
        if sym_rates[r1] >= 0.5 or sym_rates[r2] >= 0.5:
            continue
        denom = int(min(rel_pair_n[r1], rel_pair_n[r2]))
        if denom >= 3 and co / denom >= 0.5:
            in_inv.add(r1)
            in_inv.add(r2)
            inv_pairs_list.append((co, round(100 * co / denom, 0), r1, r2))
    inv_pairs_list.sort(key=lambda x: (-x[0], -x[1]))

    pat_rels = collections.Counter()
    pat_tris = collections.Counter()
    sym_examples = []
    for r in np.where(nz_r)[0].tolist():
        sr = float(sym_rates[r])
        if sr >= 0.5:
            k = "sym"
            sym_examples.append((int(rel_pair_n[r]), round(100 * sr, 0), r))
        elif r in in_inv:
            k = "inv"
        elif sr < 0.05:
            k = "anti"
        else:
            k = "mixed"
        pat_rels[k] += 1
        pat_tris[k] += int(rel_tri_n[r])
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
        "sym_examples": [f"{rel_gloss_fn(i2r[r])} ({int(pct)}%)" for _, pct, r in sym_examples[:4]],
        "inv_examples": [f"{rel_gloss_fn(i2r[r1])} ↔ {rel_gloss_fn(i2r[r2])} ({int(pct)}%)" for _, pct, r1, r2 in inv_pairs_list[:4]],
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
    out_d = np.bincount(all_hrt[:, 0], minlength=ne) if len(all_hrt) else np.zeros(ne, dtype=np.int64)
    in_d = np.bincount(all_hrt[:, 2], minlength=ne) if len(all_hrt) else np.zeros(ne, dtype=np.int64)
    ne_safe = max(1, ne)
    only_out = int(((out_d > 0) & (in_d == 0)).sum())
    only_in = int(((in_d > 0) & (out_d == 0)).sum())
    both_io = ne - only_out - only_in
    max_out_i = int(np.argmax(out_d)) if ne else 0
    max_in_i = int(np.argmax(in_d)) if ne else 0

    all_r_cnt = np.bincount(all_hrt[:, 1], minlength=nr) if len(all_hrt) else np.zeros(nr, dtype=np.int64)
    nh_all, nt_all = _unique_heads_tails_per_rel(all_hrt, ne, nr)
    min_r_n = max(10, len(all_hrt) // 2000)
    asym_cands = []
    for r in range(nr):
        n = int(all_r_cnt[r])
        if n == 0 or (n < min_r_n and nr > 8):
            continue
        nh_v, nt_v = int(nh_all[r]), int(nt_all[r])
        ratio = max(nh_v / max(1, nt_v), nt_v / max(1, nh_v))
        asym_cands.append((ratio, n, r, nh_v, nt_v))
    asym_cands.sort(key=lambda x: (-x[0], -x[1]))

    direction = {
        "only_out": only_out, "only_out_pct": round(100 * only_out / ne_safe, 1),
        "both": both_io, "both_pct": round(100 * both_io / ne_safe, 1),
        "only_in": only_in, "only_in_pct": round(100 * only_in / ne_safe, 1),
        "max_out": {"name": ent_name_fn(i2e[max_out_i]) if ne else "", "deg": int(out_d[max_out_i]) if ne else 0},
        "max_in": {"name": ent_name_fn(i2e[max_in_i]) if ne else "", "deg": int(in_d[max_in_i]) if ne else 0},
        "asymmetric_rels": [
            {"gloss": rel_gloss_fn(i2r[r]), "rel": i2r[r], "nh": nh_v, "nt": nt_v, "ratio": round(ratio, 1)}
            for ratio, _, r, nh_v, nt_v in asym_cands[:6]
        ],
    }
    return {"leakage": leakage, "patterns": patterns, "direction": direction}


def dedup_undirected_edges(hrt: np.ndarray, ne: int, keep_mask: np.ndarray = None):
    """返回去重后的无向非自环边 (u_arr, v_arr)，u < v，可选按节点掩码过滤。"""
    if len(hrt) == 0 or ne == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e
    h = hrt[:, 0]
    t = hrt[:, 2]
    m = h != t
    if keep_mask is not None:
        m = m & keep_mask[h] & keep_mask[t]
    hm = h[m]
    tm = t[m]
    if len(hm) == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e
    u = np.minimum(hm, tm)
    v = np.maximum(hm, tm)
    keys = np.unique(u.astype(np.int64) * ne + v.astype(np.int64))
    return (keys // ne).astype(np.int32), (keys % ne).astype(np.int32)


def compute_ea_struct_sim_vec(tr1_hrt, tr2_hrt, ne1, ne2, pairs_ab):
    """用无向 CSR + int32 对齐表快速计算 1 跳邻居跨图对齐 Jaccard 直方图（支持十万/百万级对齐对）。"""
    if len(pairs_ab) == 0:
        return [0] * 10, {"n": 0, "median": 0.0, "mean": 0.0, "zero_pct": 0.0, "ge30": 0.0}
    ptr1, nbr1 = build_undirected_nbr_csr(tr1_hrt, ne1)
    ptr2, nbr2 = build_undirected_nbr_csr(tr2_hrt, ne2)
    a2b = np.full(ne1, -1, dtype=np.int32)
    pa = pairs_ab[:, 0]
    pb = pairs_ab[:, 1]
    a2b[pa] = pb

    sjs = np.zeros(len(pairs_ab), dtype=np.float32)
    for k in range(len(pairs_ab)):
        a = int(pa[k])
        b = int(pb[k])
        s1, e1 = int(ptr1[a]), int(ptr1[a + 1])
        s2, e2 = int(ptr2[b]), int(ptr2[b + 1])
        l1 = e1 - s1
        l2 = e2 - s2
        if l1 == 0 and l2 == 0:
            continue
        if l1 == 0 or l2 == 0:
            continue
        mapped = a2b[nbr1[s1:e1]]
        mapped = mapped[mapped >= 0]
        if len(mapped) == 0:
            continue
        nb2 = nbr2[s2:e2]
        # nb2 已按升序排列（由 np.unique 保证），直接二分查找
        pos = np.searchsorted(nb2, mapped)
        valid = pos < l2
        m_cnt = int((nb2[pos[valid]] == mapped[valid]).sum()) if valid.any() else 0
        u_tot = l1 + l2 - m_cnt
        if u_tot > 0:
            sjs[k] = m_cnt / u_tot

    bins = np.minimum(9, (sjs * 10.0).astype(np.int32))
    shist = np.bincount(bins, minlength=10).tolist()
    n = len(sjs)
    stats = {
        "n": n,
        "median": round(float(np.median(sjs)), 3),
        "mean": round(float(sjs.mean()), 3),
        "zero_pct": round(100.0 * float((sjs <= 1e-9).sum()) / n, 1),
        "ge30": round(100.0 * float((sjs >= 0.3).sum()) / n, 1),
    }
    return shist, stats


def compute_schema_graph_vec(tr_hrt, ne, nr, i2r, rel_gloss_fn, max_rels=26, max_edges=64):
    """向量化计算宏观关系 Schema 骨架图：Top 关系节点 + 跨实体串联(r1∘r2)/共头共现边。"""
    if len(tr_hrt) == 0 or nr == 0 or ne == 0:
        return {"nodes": [], "links": []}
    r_cnt = np.bincount(tr_hrt[:, 1], minlength=nr)
    nz = np.where(r_cnt > 0)[0]
    if len(nz) == 0:
        return {"nodes": [], "links": []}
    top_r = nz[np.argsort(-r_cnt[nz], kind="stable")[:max_rels]]
    K = len(top_r)
    nh_all, nt_all = _unique_heads_tails_per_rel(tr_hrt, ne, nr)

    r2slot = np.full(nr, -1, dtype=np.int32)
    r2slot[top_r] = np.arange(K, dtype=np.int32)
    slots = r2slot[tr_hrt[:, 1]]
    m = slots >= 0
    hs = tr_hrt[m, 0]
    ts = tr_hrt[m, 2]
    sl = slots[m]

    # 去重 (entity, rel_slot) 二值矩阵，通过稀疏矩阵乘法在毫秒内算完 KxK 串联与共现
    u_h = np.unique(hs.astype(np.int64) * K + sl.astype(np.int64))
    u_t = np.unique(ts.astype(np.int64) * K + sl.astype(np.int64))
    he, hsl = (u_h // K).astype(np.int32), (u_h % K).astype(np.int32)
    te, tsl = (u_t // K).astype(np.int32), (u_t % K).astype(np.int32)

    if coo_matrix is not None:
        H_mat = coo_matrix((np.ones(len(he), dtype=np.float32), (he, hsl)), shape=(ne, K)).tocsr()
        T_mat = coo_matrix((np.ones(len(te), dtype=np.float32), (te, tsl)), shape=(ne, K)).tocsr()
        chain_mat = (T_mat.T @ H_mat).toarray().astype(np.int64)
        cohead_mat = (H_mat.T @ H_mat).toarray().astype(np.int64)
    else:
        chain_mat = np.zeros((K, K), dtype=np.int64)
        cohead_mat = np.zeros((K, K), dtype=np.int64)
        h_sets = [set(he[hsl == j].tolist()) for j in range(K)]
        t_sets = [set(te[tsl == j].tolist()) for j in range(K)]
        for a in range(K):
            for b in range(K):
                if a != b:
                    chain_mat[a, b] = len(t_sets[a] & h_sets[b])
                    if a < b:
                        cohead_mat[a, b] = len(h_sets[a] & h_sets[b])

    max_cnt = float(r_cnt[top_r[0]]) or 1.0
    nodes = []
    for j, ri in enumerate(top_r.tolist()):
        cnt = int(r_cnt[ri])
        nh_v, nt_v = int(nh_all[ri]), int(nt_all[ri])
        avg_t = cnt / max(1, nh_v)
        avg_h = cnt / max(1, nt_v)
        card = ("1-1" if avg_t < 1.5 else "1-N") if avg_h < 1.5 else ("N-1" if avg_t < 1.5 else "N-N")
        rad = round(6.5 + 11.5 * math.sqrt(cnt / max_cnt), 1)
        nodes.append({
            "id": i2r[ri], "n": rel_gloss_fn(i2r[ri]), "cnt": cnt,
            "nh": nh_v, "nt": nt_v, "card": card, "r": rad,
        })

    # 优先抽取高重叠的串联组合边 r_a -> r_b（尾接头的共同实体），不足时用共头共现边补足
    chain_cands = []
    for a in range(K):
        for b in range(K):
            if a == b:
                continue
            w = int(chain_mat[a, b])
            if w < 2:
                continue
            denom = max(1, min(nodes[a]["nt"], nodes[b]["nh"]))
            ratio = w / denom
            if ratio >= 0.08 or w >= 20:
                chain_cands.append((ratio * math.log1p(w), w, round(100 * ratio, 1), a, b))
    chain_cands.sort(key=lambda x: (-x[0], -x[1]))

    links = []
    used_pairs = set()
    for _, w, pct, a, b in chain_cands[:max_edges]:
        links.append({"s": a, "t": b, "kind": "chain", "w": w, "pct": pct, "label": f"串联 {w:,} 实体"})
        used_pairs.add((min(a, b), max(a, b)))

    if len(links) < min(max_edges // 2, K * 2):
        co_cands = []
        for a in range(K):
            for b in range(a + 1, K):
                if (a, b) in used_pairs:
                    continue
                w = int(cohead_mat[a, b])
                if w < 2:
                    continue
                denom = max(1, min(nodes[a]["nh"], nodes[b]["nh"]))
                ratio = w / denom
                if ratio >= 0.12 or w >= 25:
                    co_cands.append((ratio * math.log1p(w), w, round(100 * ratio, 1), a, b))
        co_cands.sort(key=lambda x: (-x[0], -x[1]))
        for _, w, pct, a, b in co_cands[: max_edges - len(links)]:
            links.append({"s": a, "t": b, "kind": "cohead", "w": w, "pct": pct, "label": f"共头 {w:,} 实体"})

    return {"nodes": nodes, "links": links}


def compute_comm_supergraph_vec(tr_hrt, comm_idx_arr, comm_sizes, comm_names, topn, i2r, rel_gloss_fn, deg_arr, i2e):
    """向量化计算 Louvain 社区超图（社区节点规模、内部边、主关系与跨社区边权重）。"""
    if topn <= 0 or len(tr_hrt) == 0:
        return {"nodes": [], "links": []}
    ca = comm_idx_arr[tr_hrt[:, 0]]
    cb = comm_idx_arr[tr_hrt[:, 2]]
    valid = (ca >= 0) & (ca < topn) & (cb >= 0) & (cb < topn)
    intra = np.bincount(ca[valid & (ca == cb)], minlength=topn) if valid.any() else np.zeros(topn, dtype=np.int64)

    # 每个社区的代表性主关系 & 核心枢纽种子
    nodes = []
    max_sz = max(1, max(comm_sizes[:topn])) if comm_sizes else 1
    for ci in range(topn):
        m_ci = (ca == ci) | (cb == ci)
        top_rel = ""
        if m_ci.any() and len(i2r):
            rc = np.bincount(tr_hrt[m_ci, 1], minlength=len(i2r))
            top_rel = rel_gloss_fn(i2r[int(np.argmax(rc))])
        mem = np.where(comm_idx_arr == ci)[0]
        seed_id = i2e[int(mem[int(np.argmax(deg_arr[mem]))])] if len(mem) else ""
        sz = int(comm_sizes[ci]) if ci < len(comm_sizes) else int(len(mem))
        nodes.append({
            "ci": ci, "n": f"社区 {ci + 1}", "name": comm_names.get(ci, f"社区 {ci + 1}"),
            "size": sz, "intra": int(intra[ci]), "top_rel": top_rel, "seed": seed_id,
            "r": round(11.0 + 16.0 * math.sqrt(sz / max_sz), 1),
        })

    cross_m = valid & (ca != cb)
    links = []
    if cross_m.any():
        u = np.minimum(ca[cross_m], cb[cross_m]).astype(np.int64)
        v = np.maximum(ca[cross_m], cb[cross_m]).astype(np.int64)
        uk, uc = np.unique(u * topn + v, return_counts=True)
        ord_c = np.argsort(-uc)
        for k_val, cnt in zip(uk[ord_c].tolist(), uc[ord_c].tolist()):
            links.append({"s": int(k_val // topn), "t": int(k_val % topn), "w": int(cnt)})
    return {"nodes": nodes, "links": links}
