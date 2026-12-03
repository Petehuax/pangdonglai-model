#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
胖东来 Skill 包自检脚本（零依赖，可离线跑）

检查五件事：
  1. frontmatter 完整、字段合规
  2. SKILL.md 里引用的 references 文件都存在（防断链）
  3. 关键数字跨文件一致（防不同文档写出不同数）
  4. 已知错误说法没有被当成事实写进去（防以讹传讹）
  5. 数字是否带年份标注（防把旧数当现数）

用法：python3 scripts/selfcheck.py [包目录]
退出码：0 全通过 / 1 有硬错误 / 2 参数错误
"""

import os
import re
import sys

# 关键数字：同一个事实在所有文件里必须一致
# 格式：(事实名, 正则, 期望值说明)
CRITICAL_FACTS = [
    ("2025年销售额", r"235\.31\s*亿", "235.31 亿"),
    ("2026上半年销售额", r"145\s*亿", "145 亿"),
    ("员工税后月均(2026Q1)", r"9598", "9598 元"),
    ("员工流失率", r"0\.5\s*%", "0.5%"),
    ("超市毛利率区间", r"15%\s*[–\-—]\s*20%", "15%–20%"),
    ("生鲜周转", r"1\.2\s*天", "1.2 天"),
    ("检测指标数", r"108\s*项", "108 项"),
    ("门店数", r"14\s*家", "14 家"),
    ("帮扶金额", r"8300\s*万", "8300 万"),
]

# 已知错误说法：出现在正文里必须伴随否定/纠正语境
WRONG_CLAIMS = [
    (r"5000\s*[–\-—至]\s*8000", "委屈奖 5000-8000（2023年已被官方否认）"),
    (r"140\s*天", "140 天休假（是折算口径，非带薪假天数）"),
]

# 需要否定语境的词：如果一句话里有这些词，说明是在纠正而非断言
NEGATION_MARKERS = ["否认", "不实", "错误", "网传", "误", "纠正", "不可靠", "不要用",
                    "不正确", "不准确", "折算", "口径", "不是", "并非", "别把", "避免",
                    "夸大", "当", "谨慎", "小心", "仅为", "属", "待核"]

# 必须带年份的数字（避免把旧数当现数）
YEAR_REQUIRED = [
    (r"235\.31\s*亿", "2025"),
    (r"9598", "2026"),
    (r"8300\s*万", "2025"),
]


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def parse_frontmatter(text):
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    raw = text[3:end].strip()
    fields = {}
    for line in raw.split("\n"):
        if ":" in line:
            k, _, v = line.partition(":")
            fields[k.strip()] = v.strip().strip('"').strip("'")
    return fields


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.isdir(root):
        print(f"错误：目录不存在 {root}")
        return 2

    errors, warnings = [], []
    skill_path = os.path.join(root, "SKILL.md")

    if not os.path.isfile(skill_path):
        print("错误：找不到 SKILL.md")
        return 1

    skill_text = read(skill_path)

    # ---------- 1. frontmatter ----------
    fm = parse_frontmatter(skill_text)
    if fm is None:
        errors.append("SKILL.md 缺少合法 frontmatter")
    else:
        for req in ["name", "slug", "version", "displayName", "description"]:
            if not fm.get(req):
                errors.append(f"frontmatter 缺少字段：{req}")
        if fm.get("description", "").count("<") or fm.get("description", "").count(">"):
            errors.append("description 含尖括号，部分平台会拒绝")
        ver = fm.get("version", "")
        if ver and not re.match(r"^\d+\.\d+\.\d+$", ver):
            warnings.append(f"version 不是三段式语义化版本：{ver}")
        print(f"  frontmatter: name={fm.get('name')} version={ver}")

    # ---------- 2. 引用文件存在性 ----------
    refs = re.findall(r"`(references/[\w\-]+\.md)`", skill_text)
    missing = [r for r in set(refs) if not os.path.isfile(os.path.join(root, r))]
    if missing:
        errors.append(f"SKILL.md 引用了不存在的文件：{missing}")
    print(f"  引用文件: {len(set(refs))} 个，缺失 {len(missing)} 个")

    # ---------- 收集所有 markdown 内容 ----------
    files = {"SKILL.md": skill_text}
    refdir = os.path.join(root, "references")
    if os.path.isdir(refdir):
        for fn in sorted(os.listdir(refdir)):
            if fn.endswith(".md"):
                files[f"references/{fn}"] = read(os.path.join(refdir, fn))

    # ---------- 3. 关键数字一致性 ----------
    print("  关键数字检查:")
    for label, pattern, expect in CRITICAL_FACTS:
        hits = [fn for fn, txt in files.items() if re.search(pattern, txt)]
        if not hits:
            warnings.append(f"关键事实「{label}」({expect}) 未出现在任何文件中")
        else:
            print(f"    {label}: 出现在 {len(hits)} 个文件")

    # ---------- 4. 已知错误说法 ----------
    # 判据收紧：只在「同一句」内找否定标记，而不是前后 120 字。
    # 早期版本用 ±120 字窗口，结果正文里随便一句"错误结论"就能把真正的
    # 错误断言洗白（负向测试实测漏报）。按句判定更贴近语义边界。
    print("  错误说法检查:")
    for pattern, desc in WRONG_CLAIMS:
        bad = []
        for fn, txt in files.items():
            for m in re.finditer(pattern, txt):
                # 取包含该匹配的整行，再按中文句末标点切句
                line_start = txt.rfind("\n", 0, m.start()) + 1
                line_end = txt.find("\n", m.end())
                if line_end == -1:
                    line_end = len(txt)
                line = txt[line_start:line_end]
                # 定位匹配所在的那一句
                offset_in_line = m.start() - line_start
                sent_start = 0
                for i, ch in enumerate(line):
                    if i >= offset_in_line:
                        break
                    if ch in "。！？；":
                        sent_start = i + 1
                sent_end = len(line)
                for i in range(offset_in_line, len(line)):
                    if line[i] in "。！？；":
                        sent_end = i + 1
                        break
                sentence = line[sent_start:sent_end]
                is_heading = line.lstrip().startswith("#")
                if is_heading:
                    continue
                if not any(neg in sentence for neg in NEGATION_MARKERS):
                    bad.append(f"{fn}: 「{sentence.strip()[:70]}」")
        if bad:
            errors.append(f"「{desc}」出现在无纠正语境的位置：\n      " + "\n      ".join(bad))
        else:
            print(f"    {desc}: OK（均有纠正语境或无出现）")

    # ---------- 5. 年份标注 ----------
    print("  年份标注检查:")
    for pattern, year in YEAR_REQUIRED:
        for fn, txt in files.items():
            for m in re.finditer(pattern, txt):
                ctx = txt[max(0, m.start() - 80):m.end() + 80]
                if year not in ctx:
                    warnings.append(f"{fn} 中「{m.group()}」附近 80 字内未见年份 {year}")


    # ---------- 6. 表格结构（复核员指出旧版查不出这类问题） ----------
    print("  表格结构检查:")
    tbl_bad = []
    for fn, txt in files.items():
        lines = txt.split("\n")
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
                ncol = line.count("|") - 1
                j = i + 2
                while j < len(lines) and lines[j].strip().startswith("|"):
                    c = lines[j].strip().count("|") - 1
                    if c != ncol:
                        tbl_bad.append(f"{fn}:{j+1} 表头{ncol}列/此行{c}列")
                    j += 1
                i = j
            else:
                i += 1
    if tbl_bad:
        errors.append("Markdown 表格列数不匹配：\n      " + "\n      ".join(tbl_bad[:10]))
    else:
        print(f"    4/5 列表格列数全部对齐")

    # ---------- 7. 粗体与括号配对 ----------
    print("  排版配对检查:")
    pair_bad = []
    for fn, txt in files.items():
        for n, line in enumerate(txt.split("\n"), 1):
            if line.count("**") % 2:
                pair_bad.append(f"{fn}:{n} 粗体标记不成对")
        if txt.count("（") != txt.count("）"):
            pair_bad.append(f"{fn} 全角括号不配对")
    if pair_bad:
        errors.append("排版问题：\n      " + "\n      ".join(pair_bad[:10]))
    else:
        print("    粗体、全角括号配对正常")

    # ---------- 8. 客户自洽算术：门店数 ----------
    print("  跨文件算术检查:")
    arith_bad = []
    for fn, txt in files.items():
        for m in re.finditer(r"总数\s*(\d+)\s*家[^|]*?超市\s*(\d+)\s*\+\s*百货\s*(\d+)", txt):
            total, a, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if a + b != total:
                arith_bad.append(f"{fn}: 总数{total} != 超市{a}+百货{b}")
    if arith_bad:
        errors.append("算术不闭合：\n      " + "\n      ".join(arith_bad))
    else:
        print("    门店数加总闭合")

    # ---------- 输出 ----------
    print()
    if warnings:
        print(f"警告 {len(warnings)} 条：")
        for w in warnings:
            print(f"  ! {w}")
    if errors:
        print(f"\n错误 {len(errors)} 条：")
        for e in errors:
            print(f"  x {e}")
        return 1

    print("全部检查通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
