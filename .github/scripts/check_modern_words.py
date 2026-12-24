#!/usr/bin/env python3
"""巡检古书正文中窜入的现代词（见 issue #45）。

用法：
    check_modern_words.py --diff BASE HEAD   只查两个提交之间新增的现代词（CI 用）
    check_modern_words.py 文件.md [...]      通查指定文件

只能抓一眼可辨的现代词，命中不等于窜入：现代前言、晚清民国作品中均有合法用例，须逐条核对。
因此默认只提示、不报错；加 --strict 则有命中时返回 1。
"""

import argparse
import os
import re
import subprocess
import sys
from collections import Counter

# 现代词黑名单（简、繁）。只收古书中基本不可能出现的词；「大学生」「委员会」之类
# 在「太学生」「委官会同」等处易误伤，不收。
MODERN_WORDS = """
写字台 寫字檯 寫字臺 图书馆 圖書館 公共汽车 公共汽車 自行车 自行車 摩托车 摩托車
出租车 出租車 电风扇 電風扇 电视机 電視機 电冰箱 電冰箱 洗衣机 洗衣機 收音机 收音機
录音机 錄音機 照相机 照相機 计算机 計算機 互联网 互聯網 高速公路 飞机场 飛機場
火车站 火車站 电影院 電影院 游泳池 幼儿园 幼兒園 驾驶员 駕駛員 售货员 售貨員
现代化 現代化 信用卡 身份证 身份證 塑料袋 深圳
""".split()

# 假阳性白名单：含黑名单词而实非现代词的上下文
ALLOWED_CONTEXTS = """
游泳池塘
知照相机 知照相機
南自行车门 南自行車門
""".split()

# 不巡检的目录
EXCLUDED_DIRS = ("现代作品/", ".sources/", ".github/")

WORD_PATTERN = re.compile("|".join(sorted(MODERN_WORDS, key=len, reverse=True)))
ALLOWED_PATTERN = re.compile("|".join(sorted(ALLOWED_CONTEXTS, key=len, reverse=True)))
HUNK_PATTERN = re.compile(r"^@@ -\S+ \+(\d+)(?:,\d+)? @@")
CONTEXT_CHARS = 12


def find_modern_words(line):
    """返回一行中的现代词 [(词, 上下文)]，已除去白名单。"""
    allowed = [m.span() for m in ALLOWED_PATTERN.finditer(line)]
    found = []
    for match in WORD_PATTERN.finditer(line):
        start, end = match.span()
        if any(a <= start and end <= b for a, b in allowed):
            continue
        found.append((match.group(), line[max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS].strip()))
    return found


def frontmatter_end(lines):
    """返回 YAML frontmatter 末行的行号（自 1 起），没有则为 0。校勘记写在其中，不查。"""
    if lines and lines[0].rstrip() == "---":
        for number, line in enumerate(lines[1:], start=2):
            if line.rstrip() == "---":
                return number
    return 0


def check_file(path):
    """通查一个文件，返回 [(路径, 行号, 词, 上下文)]。"""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    skip = frontmatter_end(lines)
    return [(path, number, word, context) for number, line in enumerate(lines, start=1) if number > skip for word, context in find_modern_words(line)]


def git(*args):
    """运行 git 命令，返回标准输出。"""
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], check=True, stdout=subprocess.PIPE).stdout.decode("utf-8", errors="replace")


def check_diff(base, head):
    """只查 base 到 head 新增的现代词，返回 [(路径, 行号, 词, 上下文)]。

    正文常整段一行，改一字即整行重出，故每处改动中只报比原文多出来的词。
    """
    findings, removed, added = [], Counter(), []
    path, skip, number, in_hunk = None, 0, 0, False

    def settle():
        """结算一个改动块：原文已有的词不报。"""
        for item in added:
            if removed[item[2]] > 0:
                removed[item[2]] -= 1
            else:
                findings.append(item)
        removed.clear()
        added.clear()

    # 所有文件合为一次 git diff，浅克隆缺少的正文可一次下载完
    diff = git("diff", "--no-renames", "--diff-filter=AM", "--unified=0", "--src-prefix=a/", "--dst-prefix=b/", base, head, "--", "*.md", *(f":(exclude){d}" for d in EXCLUDED_DIRS))
    for line in diff.split("\n"):
        hunk = HUNK_PATTERN.match(line)
        if line.startswith("diff --git "):
            settle()
            in_hunk = False
        elif hunk:
            settle()
            number, in_hunk = int(hunk.group(1)), True
        elif not in_hunk:
            if line.startswith("+++ b/"):
                path = line[len("+++ b/") :].rstrip("\t")
                skip = frontmatter_end(git("show", f"{head}:{path}").split("\n"))
        elif line.startswith("-"):
            removed.update(word for word, _ in find_modern_words(line[1:]))
        elif line.startswith("+"):
            if number > skip:
                added.extend((path, number, word, context) for word, context in find_modern_words(line[1:]))
            number += 1
    settle()
    return findings


def escape_annotation(text, is_property=False):
    """按 GitHub Actions 工作流命令的规则转义。"""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if is_property:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


def main():
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="巡检古书正文中窜入的现代词")
    parser.add_argument("files", nargs="*", help="要通查的 .md 文件")
    parser.add_argument("--diff", nargs=2, metavar=("BASE", "HEAD"), help="只查两个提交之间新增的现代词")
    parser.add_argument("--strict", action="store_true", help="有命中时返回 1")
    args = parser.parse_args()
    if bool(args.files) == bool(args.diff):
        parser.error("请指定文件，或用 --diff BASE HEAD")

    findings = check_diff(*args.diff) if args.diff else [item for path in args.files for item in check_file(path)]
    for path, number, word, context in findings:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning file={escape_annotation(path, True)},line={number},title=疑似现代词窜入::{escape_annotation(f'「{word}」：{context}')}")
        else:
            print(f"{path}:{number}: 「{word}」：{context}")
    print(f"疑似现代词 {len(findings)} 处" + ("，请核对底本；如系误报，可加入脚本中的白名单" if findings else ""))
    return 1 if findings and args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
