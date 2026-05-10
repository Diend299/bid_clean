#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
【归档 / 非默认入口】AI清标测试脚本 v2.0 — 并发三卷拆分审查。

路径约定：从仓库根读取 pdf/、.env，写入 output/。
运行：在仓库根执行  python legacy/volume_split/test_bid_review.py
"""

import os, json, time, re, sys
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import fitz  # PyMuPDF
import tiktoken
from openai import OpenAI
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(REPO_ROOT / ".env")

API_KEY = os.getenv("BID_ASSEMBLER_DEEPSEEK_API_KEY", "")
BASE_URL = os.getenv("BID_ASSEMBLER_DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL = os.getenv("BID_ASSEMBLER_DEEPSEEK_MODEL", "deepseek-v4-pro")

PRICE_INPUT_PER_1M = float(os.getenv("PRICE_INPUT_PER_1M", "2"))
PRICE_OUTPUT_PER_1M = float(os.getenv("PRICE_OUTPUT_PER_1M", "8"))

BASE_DIR = REPO_ROOT
PDF_DIR = BASE_DIR / "pdf"
OUTPUT_DIR = BASE_DIR / "output"
REPORT_DIR = OUTPUT_DIR / "reports"
OUTPUT_DIR.mkdir(exist_ok=True)
REPORT_DIR.mkdir(exist_ok=True)

COMMON_HEADER_PAGES = (7, 16)

VOLUMES = [
    {
        "id": "A",
        "name": "1-商务与风险卷",
        "display": "卷A（商务与风险）",
        "pages": [(7, 16), (29, 35), (35, 38)],
        "focus": "资质资格/合同履约/风险责任",
        "system_prompt": """你是一名招投标清标审计专家，负责审查【商务与风险卷】。

你的聚焦领域：
1. 投标人资格要求（资质证书、项目负责人资格、社保证明等）
2. 投标保证金条款（金额、方式、退还条件）
3. 投标报价规则（上限、费率、风险因素）
4. 合同条款（履约担保、人员变更、转包分包限制、违约责任）
5. 开标/评标/定标工作细则（程序性要求）

规则：
- 只提取含有"必须""应""不得""须""要求""须提供"等字眼的实质性要求
- 对每一项，判断其是否符合"商务合规"或"风险控制"属性
- 输出严格JSON格式，不得添加任何其他文字""",

        "user_prompt_template": """请从以下【商务与风险卷】招标文件中，提取所有实质性响应条款，生成审查点清单。

特别注意以下商务/风险相关的条款：
- 投标资格（资质、人员、社保证明、联合体要求）
- 投标保证金（金额、提交方式、退还/没收条件）
- 投标报价（上限、下限、风险费用、计价方式）
- 合同履约（履约担保、人员变更管理、违约责任）
- 工作程序（开标、资格审查、评标、定标的程序性要求）

招标文件全文：
{tender_text}

请严格按照以下JSON格式输出：
[
  {{
    "审查点ID": 1,
    "招标条款编号": "章节编号",
    "条款原文": "包含必须/应/不得/须等字眼的原文",
    "是否为实质性条款": true,
    "所在章节": "章节名称",
    "审查属性": "商务合规/风险控制"
  }}
]""",
    },
    {
        "id": "B",
        "name": "2-评标打分卷",
        "display": "卷B（评标打分）",
        "pages": [(7, 16), (16, 27)],
        "focus": "评标要素/打分标准/入围规则",
        "system_prompt": """你是一名招投标清标审计专家，负责审查【评标打分卷】。

你的聚焦领域：
1. 资格审查要素表（逐项审查标准与证明材料要求）
2. 经济标评标要素表（报价评审标准）
3. 技术标评标要素表（技术方案评审标准）
4. 业绩信誉要素表（业绩、奖项、财务状况要求）
5. 各种评标方法规则（较低价法、合理低价法、票决法等）
6. 入围评标环节规则（择优推荐、价格竞争等）

规则：
- 只提取含有"必须""应""不得""须""要求"等字眼的实质性要求
- 对每一项，判断其属于"资格审查""经济标评审""技术标评审""业绩信誉""入围规则"中的哪一类
- 输出严格JSON格式，不得添加任何其他文字""",

        "user_prompt_template": """请从以下【评标打分卷】招标文件中，提取所有实质性响应条款，生成审查点清单。

特别注意以下评标/打分相关的条款：
- 资格审查要素表中的各项审查标准和证明材料要求
- 经济标评标要素（投标报价、成本分析等）
- 技术标评标要素（设计方案、进度安排、人员配置等）
- 业绩信誉要素（类似工程业绩、奖项、财务状况）
- 入围评标规则（择优推荐、价格竞争排序等）
- 各种评标方法（较低价法、合理低价法、票决法等）

招标文件全文：
{tender_text}

请严格按照以下JSON格式输出：
[
  {{
    "审查点ID": 1,
    "招标条款编号": "章节编号",
    "条款原文": "包含必须/应/不得/须等字眼的原文",
    "是否为实质性条款": true,
    "所在章节": "章节名称",
    "审查属性": "资格审查/经济标评审/技术标评审/业绩信誉/入围规则"
  }}
]""",
    },
    {
        "id": "C",
        "name": "3-废标与格式卷",
        "display": "卷C（废标与格式）",
        "pages": [(7, 16), (27, 29), (38, 43)],
        "focus": "废标情形/格式要求/否决条款",
        "system_prompt": """你是一名招投标清标审计专家，负责审查【废标与格式卷】。

你的聚焦领域：
1. 否决性条款（取消投标资格的情形、开标不予受理的情形）
2. 拒绝投标的情形（贿赂记录、行政处罚、失信等）
3. 串通投标的情形（投标文件雷同、保证金来自同一账户等）
4. 无效投标文件的情形（未盖章、格式不符、关键内容缺失等）
5. 投标文件格式要求（封面格式、法定代表人证明、授权委托书、投标承诺书等）

规则：
- 所有否决性条款和格式要求必须100%提取，不可遗漏
- 对每一项，标记其"后果等级"：取消资格/不予受理/无效投标/格式瑕疵
- 输出严格JSON格式，不得添加任何其他文字""",

        "user_prompt_template": """请从以下【废标与格式卷】招标文件中，提取所有实质性响应条款，生成审查点清单。

特别注意以下废标/格式相关的条款：
- 取消投标资格的情形（拒绝服从议程、违反会议纪律等）
- 开标阶段不予受理的情形（逾期、保函不符、超限价等）
- 拒绝投标的情形（贿赂、行政处罚、失信被执行人、串通投标等）
- 无效投标文件的情形（未盖章、格式不符、内容缺失、无法读取等）
- 投标文件格式要求（封面、法定代表人证明、授权委托书、投标承诺书等）
- 细微偏差修正规则

招标文件全文：
{tender_text}

请严格按照以下JSON格式输出：
[
  {{
    "审查点ID": 1,
    "招标条款编号": "章节编号",
    "条款原文": "包含必须/应/不得/须等字眼的原文",
    "是否为实质性条款": true,
    "所在章节": "章节名称",
    "后果等级": "取消资格/不予受理/无效投标/格式瑕疵"
  }}
]""",
    },
]


def extract_text_from_pdf(pdf_path: str) -> str:
    doc = fitz.open(pdf_path)
    texts = [page.get_text() for page in doc]
    doc.close()
    return "\n".join(texts)


def extract_pages_text(doc, pages: list) -> str:
    texts = []
    for p_num in pages:
        page = doc[p_num - 1]
        texts.append(page.get_text())
    return "\n".join(texts)


def count_tokens(text: str) -> int:
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:
        return int(len(text) / 1.3)


def calculate_cost(input_tokens: int, output_tokens: int) -> dict:
    input_cost = (input_tokens / 1_000_000) * PRICE_INPUT_PER_1M
    output_cost = (output_tokens / 1_000_000) * PRICE_OUTPUT_PER_1M
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "input_cost_yuan": round(input_cost, 6),
        "output_cost_yuan": round(output_cost, 6),
        "total_cost_yuan": round(input_cost + output_cost, 6),
        "price_input_per_1M": PRICE_INPUT_PER_1M,
        "price_output_per_1M": PRICE_OUTPUT_PER_1M,
    }


def call_llm(system_prompt: str, user_prompt: str, temperature: float = 0.0) -> tuple:
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    start_time = time.time()
    response = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        temperature=temperature,
        max_tokens=32768,
    )
    elapsed = time.time() - start_time

    usage = response.usage
    output_text = response.choices[0].message.content.strip()

    if usage:
        actual_input = usage.prompt_tokens
        actual_output = usage.completion_tokens
    else:
        actual_input = count_tokens(system_prompt + user_prompt)
        actual_output = count_tokens(output_text)

    cost_info = calculate_cost(actual_input, actual_output)
    cost_info["elapsed_seconds"] = round(elapsed, 2)
    cost_info["model"] = MODEL
    cost_info["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    return output_text, cost_info, elapsed


def try_parse_json(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"(\[\s*\{.*)", text, re.DOTALL)
    if match:
        json_str = match.group(1)
        json_str = repair_truncated_json(json_str)
        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            pass
    return None


def repair_truncated_json(s: str) -> str:
    last_brace = s.rfind("}")
    if last_brace == -1:
        return s
    s = s[: last_brace + 1]
    s = s.strip()
    if not s.endswith("]"):
        s += "\n]"
    return s


def save_json(data, filepath: Path):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  ✅ 已保存: {filepath}")


def collect_pages(sections: list) -> list:
    page_set = set()
    for start, end in sections:
        for p in range(start, end + 1):
            page_set.add(p)
    return sorted(page_set)


def review_single_volume(doc, vol_config: dict) -> dict:
    vol_id = vol_config["id"]
    vol_name = vol_config["name"]
    vol_display = vol_config["display"]
    pages = collect_pages(vol_config["pages"])

    print(f"\n  🟡 [{vol_display}] 提取页面 {pages[0]}-{pages[-1]}（共{len(pages)}页）...")

    volume_text = extract_pages_text(doc, pages)

    system_prompt = vol_config["system_prompt"]
    user_prompt = vol_config["user_prompt_template"].format(tender_text=volume_text)

    print(f"  🟡 [{vol_display}] 调用API（聚焦: {vol_config['focus']}）...")
    result, cost_info, elapsed = call_llm(system_prompt, user_prompt)

    review_points = try_parse_json(result)
    if review_points is None or not isinstance(review_points, list):
        print(f"  ⚠️ [{vol_display}] JSON解析失败，保存原始响应")
        review_points = []

    count = len(review_points)
    print(f"  🟢 [{vol_display}] 完成! 提取 {count} 条审查点, 耗时 {cost_info['elapsed_seconds']:.1f}s, 费用 ¥{cost_info['total_cost_yuan']:.6f}")
    print(f"     输入 {cost_info['input_tokens']:,} tokens → 输出 {cost_info['output_tokens']:,} tokens")

    return {
        "vol_id": vol_id,
        "vol_name": vol_name,
        "vol_display": vol_display,
        "focus": vol_config["focus"],
        "pages_used": pages,
        "text_length_chars": len(volume_text),
        "review_points": review_points,
        "review_points_count": count,
        "cost_info": cost_info,
        "raw_response": result,
    }


def merge_results(results: list) -> tuple:
    all_points = []
    seen_texts = set()
    for r in results:
        for p in r["review_points"]:
            original = p.get("条款原文", "")
            if original and original not in seen_texts:
                seen_texts.add(original)
                p["来源卷"] = r["vol_display"]
                all_points.append(p)

    for i, p in enumerate(all_points, 1):
        p["审查点ID"] = i

    return all_points


def generate_master_markdown(all_points: list, total_cost: dict, volume_results: list) -> str:
    lines = []
    lines.append("# 📋 AI 清标审查 — 审查点清单（合并版）")
    lines.append("")
    lines.append(f"> **生成时间**: {total_cost['timestamp']}")
    lines.append(f"> **模型**: {total_cost['model']}")
    lines.append(f"> **3路并发总耗时**: {total_cost['total_elapsed']:.1f} 秒")
    lines.append(f"> **总 Token**: {total_cost['total_tokens']:,} (输入 {total_cost['total_input']:,} / 输出 {total_cost['total_output']:,})")
    lines.append(f"> **总费用**: ¥{total_cost['total_cost']:.6f}")
    lines.append("")
    lines.append(f"**共提取 {len(all_points)} 个审查点**（3卷合并去重）")
    lines.append("")

    lines.append("### 📊 分卷统计")
    lines.append("")
    lines.append("| 分卷 | 聚焦领域 | 审查点数 | 耗时(秒) | 输入Tokens | 输出Tokens | 费用(¥) |")
    lines.append("|------|----------|---------|---------|-----------|-----------|--------|")
    for r in volume_results:
        c = r["cost_info"]
        lines.append(f"| {r['vol_display']} | {r['focus']} | {r['review_points_count']} | {c['elapsed_seconds']:.1f} | {c['input_tokens']:,} | {c['output_tokens']:,} | ¥{c['total_cost_yuan']:.6f} |")
    lines.append("")

    lines.append("### ⚡ 性能对比 vs 串行全量审查")
    lines.append("")
    lines.append("| 方式 | 耗时(秒) | 费用(¥) | 速度提升 |")
    lines.append("|------|---------|--------|---------|")
    lines.append(f"| **串行全量**（历史数据） | 338.4 | ¥0.1565 | — |")
    lines.append(f"| **3路并发**（本结果） | {total_cost['total_elapsed']:.1f} | ¥{total_cost['total_cost']:.6f} | **{338.4/total_cost['total_elapsed']:.1f}x** |")
    lines.append("")

    lines.append("### 📋 审查点明细")
    lines.append("")
    lines.append("| 序号 | 来源卷 | 条款编号 | 条款原文 | 所在章节 | 审查属性/后果等级 |")
    lines.append("|------|--------|----------|----------|----------|-----------------|")
    for i, p in enumerate(all_points, 1):
        clause_id = p.get("招标条款编号", "")
        original = p.get("条款原文", "")
        section = p.get("所在章节", "")
        source = p.get("来源卷", "")
        extra = p.get("审查属性", p.get("后果等级", ""))
        lines.append(f"| {i} | {source} | {clause_id} | {original[:120]} | {section} | {extra} |")
    lines.append("")
    lines.append("---")
    lines.append("*报告由 AI 清标测试工具 v2.0 自动生成*")
    return "\n".join(lines)


def generate_volume_md(vol_result: dict) -> str:
    vol_display = vol_result["vol_display"]
    c = vol_result["cost_info"]
    points = vol_result["review_points"]

    lines = []
    lines.append(f"# 📋 {vol_display} — 审查点清单")
    lines.append("")
    lines.append(f"> **聚焦领域**: {vol_result['focus']}")
    lines.append(f"> **耗时**: {c['elapsed_seconds']:.2f} 秒")
    lines.append(f"> **费用**: ¥{c['total_cost_yuan']:.6f}")
    lines.append(f"> **Token**: 输入 {c['input_tokens']:,} / 输出 {c['output_tokens']:,}")
    lines.append("")
    lines.append(f"**共提取 {len(points)} 个审查点**")
    lines.append("")
    lines.append("| 序号 | 条款编号 | 条款原文 | 所在章节 | 属性 |")
    lines.append("|------|----------|----------|----------|------|")
    for i, p in enumerate(points, 1):
        clause_id = p.get("招标条款编号", "")
        original = p.get("条款原文", "")
        section = p.get("所在章节", "")
        extra = p.get("审查属性", p.get("后果等级", ""))
        lines.append(f"| {i} | {clause_id} | {original} | {section} | {extra} |")
    lines.append("")
    lines.append("---")
    lines.append("*报告由 AI 清标测试工具 v2.0 自动生成*")
    return "\n".join(lines)


def main():
    print("=" * 60)
    print("  🏗   AI 清标测试工具 v2.0 — 并发拆分审查（归档脚本）")
    print("=" * 60)
    print(f"  模型:          {MODEL}")
    print(f"  PDF 目录:      {PDF_DIR}")
    print(f"  输出目录:      {OUTPUT_DIR}")
    print("=" * 60)

    pdf_files = list(PDF_DIR.glob("*招标文件*.pdf"))
    if not pdf_files:
        print("❌ 未找到招标文件PDF")
        sys.exit(1)
    tender_pdf = pdf_files[0]
    print(f"\n📄 招标文件: {tender_pdf.name}")

    doc = fitz.open(str(tender_pdf))
    total_pages = len(doc)
    print(f"📄 总页数: {total_pages}")

    print("\n" + "█" * 60)
    print("  🚀 启动3路并发审查")
    print("█" * 60)

    volume_results = []
    start_total = time.time()

    with ThreadPoolExecutor(max_workers=3) as executor:
        future_map = {
            executor.submit(review_single_volume, doc, vol): vol
            for vol in VOLUMES
        }
        for future in as_completed(future_map):
            vol = future_map[future]
            try:
                result = future.result()
                volume_results.append(result)
            except Exception as e:
                print(f"\n  ❌ [{vol['display']}] 异常: {e}")
                volume_results.append({
                    "vol_id": vol["id"],
                    "vol_name": vol["name"],
                    "vol_display": vol["display"],
                    "focus": vol["focus"],
                    "review_points": [],
                    "review_points_count": 0,
                    "cost_info": {"elapsed_seconds": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "total_cost_yuan": 0},
                    "raw_response": str(e),
                })

    total_elapsed = time.time() - start_total
    doc.close()

    volume_results.sort(key=lambda r: r["vol_id"])

    all_points = merge_results(volume_results)

    total_input = sum(r["cost_info"]["input_tokens"] for r in volume_results)
    total_output = sum(r["cost_info"]["output_tokens"] for r in volume_results)
    total_cost_val = sum(r["cost_info"]["total_cost_yuan"] for r in volume_results)

    total_cost_info = {
        "model": MODEL,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_elapsed": round(total_elapsed, 2),
        "total_input": total_input,
        "total_output": total_output,
        "total_tokens": total_input + total_output,
        "total_cost": round(total_cost_val, 6),
    }

    for r in volume_results:
        save_json(r, OUTPUT_DIR / f"{r['vol_name']}_review.json")

        md = generate_volume_md(r)
        md_path = REPORT_DIR / f"{r['vol_name']}_审查点清单.md"
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md)
        print(f"  ✅ 单卷报告: {md_path}")

    merged_output = {
        "step": "并发拆分审查_合并结果",
        "model": MODEL,
        "timestamp": total_cost_info["timestamp"],
        "total_elapsed_seconds": total_elapsed,
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_cost_yuan": round(total_cost_val, 6),
        "total_review_points": len(all_points),
        "review_points": all_points,
        "volume_details": [
            {
                "vol": r["vol_display"],
                "focus": r["focus"],
                "count": r["review_points_count"],
                "cost": r["cost_info"],
            }
            for r in volume_results
        ],
    }
    save_json(merged_output, OUTPUT_DIR / "merged_review_all.json")

    master_md = generate_master_markdown(all_points, total_cost_info, volume_results)
    master_md_path = REPORT_DIR / "审查点清单_合并版.md"
    with open(master_md_path, "w", encoding="utf-8") as f:
        f.write(master_md)
    print(f"  ✅ 合并报告: {master_md_path}")

    print("\n" + "█" * 60)
    print("  📋  3路并发清标测试汇总")
    print("█" * 60)
    print(f"  {'分卷':<22} {'审查点':<8} {'耗时':<10} {'输入Tok':<12} {'输出Tok':<12} {'费用(¥)':<12}")
    print(f"  {'-'*76}")
    for r in volume_results:
        c = r["cost_info"]
        print(f"  {r['vol_display']:<22} {r['review_points_count']:<8} {c['elapsed_seconds']:<8.1f}s  {c['input_tokens']:<10,}  {c['output_tokens']:<10,}  ¥{c['total_cost_yuan']:<10.6f}")
    print(f"  {'-'*76}")
    print(f"  {'合并去重':<22} {len(all_points):<8} {total_elapsed:<8.1f}s  {total_input:<10,}  {total_output:<10,}  ¥{total_cost_val:<10.6f}")
    print("=" * 60)
    print(f"  ⚡ 对比：串行全量 338s → 3路并发 {total_elapsed:.1f}s (提升 {338.4/total_elapsed:.1f}x)")
    print(f"  💰 串行费用 ¥0.1565 → 并发总费用 ¥{total_cost_val:.6f}")
    print("=" * 60)

    print(f"\n  📁 输出文件:")
    for f in sorted(OUTPUT_DIR.glob("*_review.json")):
        print(f"    📄 {f.name}")
    print(f"    📄 merged_review_all.json")
    for f in sorted(REPORT_DIR.glob("*")):
        print(f"    📝 {f.name}")


if __name__ == "__main__":
    main()
