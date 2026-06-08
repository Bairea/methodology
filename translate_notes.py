#!/usr/bin/env python3
"""Two-pass batch translation: notes/ → notes-zh/ with wiki link preservation."""

import json
import os
import re
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

NOTES_DIR = Path("notes")
OUTPUT_DIR = Path("notes-zh")
PROGRESS_FILE = Path("progress.json")
TITLE_MAP_FILE = Path("title_map.json")
GLOSSARY_FILE = Path("notes-zh/认知科学术语表.md")

LINK_RE = re.compile(r"\[\[([^\]|#]+)(#[^\]|]*)?(?:\|([^\]]*))?\]\]")


def load_json(path, default):
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path, data):
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def extract_title(content: str) -> str | None:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            return stripped[2:].strip()
    return None


def _translate_title(eng_title: str) -> str:
    """Fallback: translate just the title."""
    from main2 import client, MODEL

    resp = client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "user",
                "content": f"将以下英文标题翻译为中文，只输出翻译结果：\n\n{eng_title}",
            }
        ],
        temperature=0.3,
        max_tokens=256,
    )
    return resp.choices[0].message.content.strip()


def _translate_one(src_path: Path) -> tuple[str, str, str, str | None]:
    """Worker: translate a single note. Returns (eng_title, cn_title, filename, error)."""
    name = src_path.name
    eng_title = src_path.stem
    try:
        from main2 import translate_note

        content = src_path.read_text(encoding="utf-8")
        translated = translate_note(content)

        cn_title = extract_title(translated)
        if cn_title is None:
            cn_title = _translate_title(eng_title)
            translated = f"# {cn_title}\n\n{translated}"

        out_path = OUTPUT_DIR / name
        out_path.write_text(translated, encoding="utf-8")

        return eng_title, cn_title, name, None
    except Exception as e:
        return eng_title, eng_title, name, str(e)


def pass1(workers: int = 1, max_notes: int = 0, retry: bool = False):
    """Translate all notes in parallel and build title_map.json."""
    print("=" * 60)
    print(f"PASS 1: Translate notes (workers={workers})")
    print("=" * 60)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    progress = load_json(PROGRESS_FILE, {"completed": [], "failed": [], "title_map": {}})
    title_map = progress.get("title_map", {})
    completed = set(progress.get("completed", []))
    failed = set(progress.get("failed", []))

    note_files = sorted(NOTES_DIR.glob("*.md"))
    if retry:
        pending = [f for f in note_files if f.name in failed]
    else:
        pending = [f for f in note_files if f.name not in completed and f.name not in failed]

    if max_notes > 0:
        pending = pending[:max_notes]

    total = len(pending)
    print(f"Total notes: {len(note_files)}, Completed: {len(completed)}, "
          f"Failed: {len(failed)}, Pending: {total}")

    if not pending:
        print("All notes already processed.")
        save_json(TITLE_MAP_FILE, title_map)
        return

    lock = threading.Lock()
    done_count = 0
    fail_count = 0
    t_start = time.time()

    def save_progress():
        progress["completed"] = sorted(completed)
        progress["failed"] = sorted(failed)
        progress["title_map"] = title_map
        save_json(PROGRESS_FILE, progress)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_translate_one, p): p for p in pending}

        for future in as_completed(futures):
            eng_title, cn_title, name, error = future.result()

            with lock:
                if error:
                    fail_count += 1
                    failed.add(name)
                    print(f"[{done_count + fail_count}/{total}] ✗ {eng_title}: {error}")
                else:
                    done_count += 1
                    failed.discard(name)
                    title_map[eng_title] = cn_title
                    completed.add(name)
                    elapsed = time.time() - t_start
                    rate = (done_count + fail_count) / elapsed * 60 if elapsed > 0 else 0
                    print(f"[{done_count + fail_count}/{total}] {eng_title} → {cn_title} "
                          f"({rate:.1f} notes/min)")

                save_progress()

    elapsed = time.time() - t_start
    print(f"\nPass 1 done. {done_count} ok, {fail_count} failed in {elapsed:.0f}s.")
    save_json(TITLE_MAP_FILE, title_map)
    print(f"Title map saved: {len(title_map)} entries")


def pass2():
    """Replace wiki links deterministically and rename files."""
    print("\n" + "=" * 60)
    print("PASS 2: Fix wiki links & rename files")
    print("=" * 60)

    if not TITLE_MAP_FILE.exists():
        print("ERROR: title_map.json not found. Run pass1 first.")
        sys.exit(1)

    title_map = load_json(TITLE_MAP_FILE, {})
    eng_to_chn = title_map
    chn_to_eng = {v: k for k, v in title_map.items()}

    files = sorted(OUTPUT_DIR.glob("*.md"))
    print(f"Processing {len(files)} translated notes...")

    replacements_total = 0

    for i, file_path in enumerate(files):
        content = file_path.read_text(encoding="utf-8")
        replaced = 0

        def fix_link(m):
            nonlocal replaced
            target = m.group(1)
            section = m.group(2) or ""
            alias = m.group(3) or ""

            new_target = target
            if target in eng_to_chn:
                new_target = eng_to_chn[target]
                replaced += 1
            elif target in chn_to_eng:
                eng = chn_to_eng[target]
                if eng in eng_to_chn and eng_to_chn[eng] != target:
                    new_target = eng_to_chn[eng]
                    replaced += 1

            if alias:
                return f"[[{new_target}{section}|{alias}]]"
            return f"[[{new_target}{section}]]"

        new_content = LINK_RE.sub(fix_link, content)
        replacements_total += replaced

        if replaced:
            file_path.write_text(new_content, encoding="utf-8")
            print(f"[{i+1}/{len(files)}] {file_path.stem}: {replaced} links fixed")

    print(f"\nTotal link replacements: {replacements_total}")

    print("\nRenaming files to Chinese titles...")
    renamed = 0
    for file_path in sorted(OUTPUT_DIR.glob("*.md"), reverse=True):
        eng_stem = file_path.stem
        if eng_stem in eng_to_chn:
            cn_name = eng_to_chn[eng_stem]
            safe_name = cn_name.replace("/", "／").replace("\\", "＼")
            new_path = OUTPUT_DIR / f"{safe_name}.md"
            if new_path != file_path:
                if new_path.exists():
                    print(f"  ⚠ collision: {safe_name}.md exists, appending suffix")
                    safe_name = f"{safe_name}_{eng_stem}"
                    new_path = OUTPUT_DIR / f"{safe_name}.md"
                file_path.rename(new_path)
                renamed += 1

    print(f"Renamed: {renamed} files")
    print("Pass 2 done.")


GLOSSARY_TERMS = {
    "cognitive-science": {
        "zh": "认知科学",
        "terms": {
            "attention residue": "注意力残留",
            "prospective memory": "前瞻记忆",
            "working memory": "工作记忆",
            "context switching": "上下文切换",
            "generation effect": "生成效应",
            "Zeigarnik effect": "蔡格尼克效应",
            "cognitive offloading": "认知卸载",
            "cognitive outsourcing": "认知外包",
            "closure ritual": "闭合仪式",
            "coherence": "一致性",
            "meta-cognition": "元认知",
            "attentional blink": "注意瞬脱",
            "cognitive load": "认知负荷",
            "elaboration": "精细加工",
            "encoding specificity": "编码特异性",
            "retrieval cue": "提取线索",
            "schema": "图式",
            "mental model": "心智模型",
            "spreading activation": "扩散激活",
            "chunking": "组块化",
            "priming": "启动效应",
            "inhibition": "抑制",
            "task switching": "任务切换",
            "dual coding": "双重编码",
            "levels of processing": "加工水平",
            "transfer-appropriate processing": "迁移适当加工",
        },
    },
    "methodology": {
        "zh": "方法论",
        "terms": {
            "Zettelkasten": "Zettelkasten",
            "PARA": "PARA",
            "GTD": "GTD",
            "MOC": "MOC",
            "Ars Contexta": "Ars Contexta",
            "IBIS": "IBIS",
            "ThreadMode": "ThreadMode",
            "DocumentMode": "DocumentMode",
            "WIP": "WIP",
            "DAG": "DAG",
            "PKM": "PKM",
            "evergreen note": "常青笔记",
            "atomic note": "原子笔记",
            "slip box": "卡片盒",
            "map of content": "内容地图",
            "digital garden": "数字花园",
            "second brain": "第二大脑",
            "spaced repetition": "间隔重复",
            "active recall": "主动回忆",
            "progressive summarization": "渐进总结",
            "knowledge graph": "知识图谱",
            "small-world network": "小世界网络",
            "heterarchy": "异质层级",
        },
    },
    "technical": {
        "zh": "技术术语",
        "terms": {
            "YAML": "YAML",
            "wiki link": "wiki link",
            "frontmatter": "frontmatter",
            "ripgrep": "ripgrep",
            "Markdown": "Markdown",
            "MCP": "MCP",
            "hook": "hook",
            "backlink": "反向链接",
            "template": "模板",
            "schema": "schema",
            "derivation engine": "推导引擎",
            "CLI": "CLI",
            "API": "API",
            "AST": "AST",
            "DAG": "DAG",
            "UUID": "UUID",
            "Git": "Git",
        },
    },
}


def generate_glossary():
    """Generate cognitive science glossary note."""
    print("\n" + "=" * 60)
    print("Generating cognitive science glossary")
    print("=" * 60)

    title_map = load_json(TITLE_MAP_FILE, {}) if TITLE_MAP_FILE.exists() else {}
    eng_to_chn = title_map

    lines = [
        "---",
        "description: 认知科学、方法论和技术术语的中英文对照表，含 wiki 链接",
        "type: glossary",
        "---",
        "",
        "# 认知科学术语表",
        "",
        "研究方法论时涉及的认知科学术语、方法论名称和技术术语中英文对照。",
        "",
    ]

    for _cat_key, cat_data in GLOSSARY_TERMS.items():
        lines.append(f"## {cat_data['zh']}")
        lines.append("")
        lines.append("| 中文 | English | 相关笔记 |")
        lines.append("|------|---------|----------|")
        for en, zh in cat_data["terms"].items():
            wiki = ""
            if en in eng_to_chn:
                wiki = f"[[{eng_to_chn[en]}]]"
            elif en in title_map:
                wiki = f"[[{eng_to_chn.get(en, en)}]]"
            lines.append(f"| {zh} | {en} | {wiki} |")
        lines.append("")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    GLOSSARY_FILE.write_text("\n".join(lines), encoding="utf-8")
    print(f"Glossary saved: {GLOSSARY_FILE}")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Batch translate notes/ to notes-zh/")
    parser.add_argument("--pass1", action="store_true", help="Run Pass 1 only")
    parser.add_argument("--pass2", action="store_true", help="Run Pass 2 only")
    parser.add_argument("--glossary", action="store_true", help="Generate glossary only")
    parser.add_argument("--all", action="store_true", help="Run all phases (default)")
    parser.add_argument("--workers", type=int, default=1, help="Concurrent workers (default: 1)")
    parser.add_argument("--max-notes", type=int, default=0, help="Limit notes for test run (0=all)")
    parser.add_argument("--retry", action="store_true", help="Retry previously failed notes")
    args = parser.parse_args()

    run_all = not (args.pass1 or args.pass2 or args.glossary) or args.all

    if run_all or args.pass1:
        pass1(workers=args.workers, max_notes=args.max_notes, retry=args.retry)
    if run_all or args.pass2:
        pass2()
    if run_all or args.glossary:
        generate_glossary()


if __name__ == "__main__":
    main()
