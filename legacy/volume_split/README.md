# 分卷实验脚本（归档）

本目录存放**三卷冗余拆分 + 并发 LLM 审查**的旧版实验代码，**不是**当前 AI 清标产品线的默认入口。

- 主线能力见仓库根目录 `backend/`（整本 PDF → UDM → 抽取/HITL）。
- 从仓库根运行示例：
  - `python legacy/volume_split/pdf_splitter.py`
  - `python legacy/volume_split/test_bid_review.py`（需配置根目录 `.env` 中的 API 密钥）

输入 PDF 仍使用仓库根下的 `pdf/`，输出写入根目录 `output/`。
