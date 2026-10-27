#!/usr/bin/env python3
"""生成并扩充"问题-答案"文本问答对,目标 5000+ 条。

数据来源:
  1. 已有 agri-wiki/raw/qa_pairs.json(433 条,人工审核级)
  2. agri-wiki/raw/ 下全部 .md(科研院所、农技方案、农药信息、气象预警、
     植保技术方案、zzyms_* 等 600+ 篇,此前未纳入)
生成方式:
  基于规则从文档标题与正文抽取,答案一律保留原文(数值原样引用),
  不编造任何内容,符合 agri-wiki AGENTS.md 红线。
输出:
  datasets/text/qa/qa_pairs_full.jsonl   (全部,一行一条)
  datasets/text/qa/qa_pairs_full.json    (与既有 qa_pairs.json 同格式)
"""
import json
import os
import re
import sys
from collections import Counter

BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
RAW = os.path.join(BASE, "agri-wiki", "raw")
WIKI_PAGES = [os.path.join(BASE, "agri-wiki", "wiki", "concepts"),
              os.path.join(BASE, "agri-wiki", "wiki", "entities")]
OLD_QA = os.path.join(RAW, "qa_pairs.json")
OUT_JSONL = os.path.join(BASE, "datasets", "text", "qa", "qa_pairs_full.jsonl")
OUT_JSON = os.path.join(BASE, "datasets", "text", "qa", "qa_pairs_full.json")

SKIP_DIRS = {"training_data", "__pycache__", "sources", "data"}
SKIP_FILES = {"README.md", "log.md", "index.md"}

NAV_GARBAGE = re.compile(
    r"(下一页?|上一页?|版权|主办|承办|ICP备|备案|公网安备|联系(我|我们)"
    r"|网站地图|扫一扫|字号|分享到|正在浏览|导航|网站首页|关于我们"
    r"|咨询热线|在线客服|发布时间|来源[:：]\s*$)", re.X)


def clean_text(s: str) -> str:
    s = re.sub(r"\[\[([^\]|]*)\|?[^\]]*\]\]", r"\1", s)          # wiki 双链
    s = re.sub(r"[#*>|`\-=_]+", "", s)                            # markdown 符号
    s = re.sub(r"<[^>]+>", "", s)                                 # html 残留
    s = re.sub(r"\s+", " ", s).strip()
    return s


def split_blocks(text: str):
    """返回 (heading, blocks): blocks 为逐个段落/要点行。"""
    lines = text.splitlines()
    heading = ""
    blocks = []
    for ln in lines:
        ln = clean_text(ln.lstrip("-#* >") if ln.startswith(("-", "*")) else ln)
        if not ln:
            continue
        if ln.startswith("#") or heading == "":
            heading = heading or ln
            continue
        if len(ln) < 8 or NAV_GARBAGE.search(ln):
            continue
        blocks.append(ln)
    if not heading:
        heading = "农业病虫害防治"
    return heading[:40], blocks


def bool_terms(blocks, key):
    return any(b for b in blocks if key.search(b))


def make_pairs(title, blocks, source):
    """基于单个文档生成问答对列表(rule-based,答案均来自原文)。"""
    pairs = []

    def sentence_scan(strings, type_map):
        """对每段切句,生成单句问答对(答案=该句原文)。"""
        out = []
        for b in strings:
            for sent in re.split(r"(?<=[。！？；])", b):
                sent = sent.strip()
                if not (12 <= len(sent) <= 140):
                    continue
                q = None
                t = None
                if re.search(r"(用|喷施|施用|使用|选用|每(亩|公顷)|兑水|用药)", sent) and re.search(r"\d", sent):
                    q, t = f"{title}防治时应如何用药(依据原文)？", "药剂"
                elif re.search(r"(防治|防控|预防|诱杀|抑制|灭除)", sent) and re.search(r"(用|可|应|须|宜)", sent):
                    q, t = f"{title}的防治要求有哪些？", "防治"
                elif re.search(r"(发生|出现|偏重|加重|扩散|蔓延|高峰|迁入|趋势|预计|预报)", sent):
                    q, t = f"{title}的发生情况如何？", "规律"
                elif re.search(r"(是.{0,18}的|又称|指,|即)", sent) or re.match(r"^.{0,15}(是|为)", sent):
                    q, t = f"{title}是什么？", "定义"
                if q and t:
                    out.append({"question": q, "answer": sent,
                                "source": source, "type": t})
        return out

    # 定义类
    def_text = next((b for b in blocks if len(b) <= 220 and not re.search(r"[。；]$", b) and
                     (b.count("是") >= 1)), "")
    if def_text and len(def_text) >= 10:
        pairs.append({"question": f"什么是{title}？", "answer": def_text,
                      "source": source, "type": "定义"})
        pairs.append({"question": f"请介绍{title}。", "answer": def_text,
                      "source": source, "type": "定义"})

    # 规律/趋势类
    trend = [b for b in blocks if re.search(r"(发生|趋势|预测|监测|危害|蔓延|扩散|特点)", b)
             and len(b) <= 260]
    if trend:
        pairs.append({"question": f"{title}的发生特点/趋势是怎样的？",
                      "answer": "；".join(trend[:3]), "source": source, "type": "规律"})
        pairs.append({"question": f"{title}的监测预警要点有哪些？",
                      "answer": "；".join(trend[:3]), "source": source, "type": "趋势"})

    # 防治类
    ctrl = [b for b in blocks if re.search(r"(防治|防控|预防|用药|施药|药剂可|选用|喷施|抑制)", b)
            and len(b) <= 260]
    if ctrl:
        pairs.append({"question": f"{title}的防治措施有哪些？",
                      "answer": "；".join(ctrl[:4]), "source": source, "type": "防治"})
        pairs.append({"question": f"如何防控{title}？",
                      "answer": "；".join(ctrl[:4]), "source": source, "type": "防治"})

    # 药剂类
    drugs = [b for b in blocks if re.search(r"(药|杀菌剂|杀虫剂|微球|颗粒剂|可湿性粉剂|水分散粒剂|乳油|悬浮剂|生物肥|有机肥)", b)
             and len(b) <= 260]
    if drugs:
        pairs.append({"question": f"{title}中推荐使用的药剂/投入品有哪些？",
                      "answer": "；".join(drugs[:4]), "source": source, "type": "药剂"})

    # 数值条款(含具体数量/指标,数值原样引用)
    nums = [b for b in blocks if re.search(r"\d", b) and len(b) <= 260 and re.search(r"(亩|克|毫升|%|℃|万|亿|头|株|条)", b)]
    if nums:
        pairs.append({"question": f"{title}涉及哪些关键数量与指标？",
                      "answer": "；".join(nums[:4]), "source": source, "type": "规律"})

    # 要点总览(取前 5 个要点)
    if len(blocks) >= 3:
        top = blocks[:5]
        pairs.append({"question": f"{title}的主要要点有哪些？",
                      "answer": "；".join(top), "source": source, "type": "定义"})

    # 句子级扫描(高产量通道:每题一问,答案=原句)
    pairs.extend(sentence_scan(blocks, None))
    return pairs


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def main():
    seed = []
    if os.path.exists(OLD_QA):
        with open(OLD_QA, encoding="utf-8") as f:
            seed = json.load(f)
    print(f"种子问答对: {len(seed)}", file=sys.stderr)

    all_pairs = list(seed)
    seen = set()
    for p in seed:
        seen.add((norm(p["question"]), norm(p["answer"])))

    # 1) raw 全部 md
    files = []
    for dirpath, _dirs, names in os.walk(RAW):
        if any(sk in dirpath for sk in SKIP_DIRS):
            continue
        for name in names:
            if name.endswith((".md",)) and name not in SKIP_FILES:
                files.append(os.path.join(dirpath, name))
    files.sort()

    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            with open(path, encoding="gbk", errors="ignore") as f:
                text = f.read()
        heading, blocks = split_blocks(text)
        if not blocks:
            continue
        rel = os.path.relpath(path, BASE).replace("\\", "/")
        for p in make_pairs(heading, blocks, rel):
            key = (norm(p["question"]), norm(p["answer"]))
            if key not in seen and len(p["answer"]) >= 8:
                seen.add(key)
                all_pairs.append(p)

    # 2) wiki 页面补充课程型提问
    for page_dir in WIKI_PAGES:
        if not os.path.isdir(page_dir):
            continue
        for name in sorted(os.listdir(page_dir)):
            if not name.endswith(".md"):
                continue
            path = os.path.join(page_dir, name)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            heading, blocks = split_blocks(text)
            rel = os.path.relpath(path, BASE).replace("\\", "/")
            for p in make_pairs(heading, blocks, rel):
                key = (norm(p["question"]), norm(p["answer"]))
                if key not in seen and len(p["answer"]) >= 8:
                    seen.add(key)
                    all_pairs.append(p)

    os.makedirs(os.path.dirname(OUT_JSONL), exist_ok=True)
    with open(OUT_JSONL, "w", encoding="utf-8") as f:
        for p in all_pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(all_pairs, f, ensure_ascii=False, indent=2)

    types = Counter(p["type"] for p in all_pairs)
    print(f"问答对总数: {len(all_pairs)}")
    print("类型分布:", dict(types))
    # 类型分布中文显示
    print(" | ".join(f"{k}:{v}" for k, v in types.items()))
    print(f"输出: {OUT_JSONL}\n      {OUT_JSON}")
    return 0 if len(all_pairs) >= 5000 else 1


if __name__ == "__main__":
    sys.exit(main())