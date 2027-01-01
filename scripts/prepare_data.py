#!/usr/bin/env python3
"""统一整理各公开数据集的文本形式：data/<DS>/{train,valid,test}.txt + names.json"""
import os, csv, json, collections, shutil
import nltk
from nltk.corpus import wordnet as wn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

def write_split(ds, split, rows):
    d = os.path.join(DATA, ds); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{split}.txt"), "w", encoding="utf-8") as f:
        for h, r, t in rows:
            f.write(f"{h}\t{r}\t{t}\n")
    print(ds, split, len(rows))

def load_csv_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f); next(rd)
        for row in rd:
            if len(row) == 3:
                yield row[0], row[1], row[2]

# ---------- FB15k ----------
def prep_fb15k():
    names = {}
    for l in open(os.path.join(DATA, "FB15k_mid2name.txt"), encoding="utf-8"):
        p = l.rstrip("\n").split("\t")
        if len(p) >= 2:
            names[p[0]] = p[1].replace("_", " ").strip()
    for sp in ("train", "valid", "test"):
        rows = list(load_csv_rows(os.path.join(DATA, "VLyb_FB15k", f"{sp}.csv")))
        write_split("FB15k", sp, rows)
    json.dump(names, open(os.path.join(DATA, "FB15k", "names.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("FB15k names", len(names))

# ---------- YAGO3-10 ----------
def prep_yago():
    for sp in ("train", "valid", "test"):
        rows = list(load_csv_rows(os.path.join(DATA, "VLyb_YAGO310", f"{sp}.csv")))
        write_split("YAGO3-10", sp, rows)
    # 展示名：下划线换空格（保留 ID 原名作为键）
    ents = set()
    for sp in ("train", "valid", "test"):
        for l in open(os.path.join(DATA, "YAGO3-10", f"{sp}.txt"), encoding="utf-8"):
            h, r, t = l.rstrip("\n").split("\t"); ents.update((h, t))
    names = {e: e.replace("_", " ") for e in ents}
    json.dump(names, open(os.path.join(DATA, "YAGO3-10", "names.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("YAGO3-10 names", len(names))

# ---------- WN18 / WN18RR：数字 synset offset -> WordNet 词名 ----------
POS_HINT = {
    "_hypernym": "n", "_instance_hypernym": "n", "_hyponym": "n", "_instance_hyponym": "n",
    "_member_meronym": "n", "_member_holonym": "n", "_has_part": "n", "_part_of": "n",
    "_synset_domain_topic_of": "n", "_member_of_domain_topic": "n", "_member_of_domain_region": "n",
    "_synset_domain_region_of": "n", "_member_of_domain_usage": "n", "_synset_domain_usage_of": "n",
    "_verb_group": "v", "_also_see": "v", "_similar_to": "a",
}

def prep_wn(ds, rows_by_split):
    for sp, rows in rows_by_split.items():
        write_split(ds, sp, rows)
    by_off = collections.defaultdict(list)
    for s in wn.all_synsets():
        by_off[str(s.offset()).zfill(8)].append(s)
    rel_hint = collections.defaultdict(collections.Counter)
    ents = set()
    for rows in rows_by_split.values():
        for h, r, t in rows:
            ents.update((h, t))
            rel_hint[h][r] += 1; rel_hint[t][r] += 1
    names, defs = {}, {}
    for e in ents:
        cands = by_off.get(e, [])
        if not cands:
            names[e] = e; continue
        score = collections.Counter()
        for r, c in rel_hint[e].items():
            p = POS_HINT.get(r)
            if p:
                score[p] += c
        best = max(cands, key=lambda s: (score.get(s.pos(), 0), -cands.index(s)))
        names[e] = best.lemma_names()[0].replace("_", " ")
        defs[e] = (best.pos(), best.definition())
    json.dump(names, open(os.path.join(DATA, ds, "names.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(defs, open(os.path.join(DATA, ds, "defs.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(ds, "names", len(names))

def prep_wn18rr():
    rows_by = {}
    for sp in ("train", "valid", "test"):
        rows_by[sp] = [tuple(l.rstrip("\n").split("\t")) for l in open(os.path.join(DATA, "wn18rr_check", "WN18RR", f"{sp}.txt")) if l.strip()]
    prep_wn("WN18RR", rows_by)

def prep_wn18():
    rows_by = {sp: list(load_csv_rows(os.path.join(DATA, "VLyb_WN18", f"{sp}.csv"))) for sp in ("train", "valid", "test")}
    prep_wn("WN18", rows_by)

if __name__ == "__main__":
    prep_fb15k(); prep_yago(); prep_wn18rr(); prep_wn18()
