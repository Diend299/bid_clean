

### 🚀 M6 终极溯源计划：抛弃“启发式猜测”，建立 1:1 结构化渲染 (供 Cursor 执行)

**核心思想：放弃 `full.md` 方案，直接把后端的 `UDM` 数组（它本质就是清洗后的 `content_list.json`）渲染成一篇“看起来像连续文档”的 Markdown！**

请直接把以下指令喂给 Cursor：

#### 🛠️ Step 1: 后端清洗逻辑对齐 (Backend Alignment)
*Cursor 提示：检查 `backend/app/parsing/router.py` (或 `mineru_api.py`) 的 `parse_pdf_to_udm` 函数。*

必须确保后端读取的是 MinerU 返回的**有序块数组**（`content_list.json` 或 `middle.json` 中的按阅读顺序的 blocks）。
不要做任何字符串拼装！保证原汁原味地把它们转成 `DocumentChunk` 返回给前端。

```python
# 确保 UDM chunk_id 是绝对唯一且按阅读顺序生成的
chunk = DocumentChunk(
    chunk_id=f"page_{page_num}_block_{block_idx}", # 这是唯一的锚点！
    page_num=page_num,
    type=block_type, # 'text', 'heading', 'table', 'image'
    content=block_markdown_or_text, # 这一块自带的文本或 md
    bbox=udm_bbox
)
```

#### 🖥️ Step 2: 前端“斩断乱麻” (Frontend Refactor)
*Cursor 提示：彻底删除之前的“启发式猜测”代码。*

1.  **删除** `mineruMdTrace.ts` 和所有 `splitMineruMdBlocks` 相关的逻辑。
2.  **停用/删除** 读取 `full.md` 的接口和状态。
3.  **弃用** 原来的 `FullMineruMarkdown.tsx`。

#### ✨ Step 3: 创建完美的结构化 Markdown 视图 (Structured MD Viewer)
*Cursor 提示：新建 `frontend/src/components/StructuredMarkdownViewer.tsx`。*

我们要把 `DocumentChunk[]` 这个数组，在前端视觉上“伪装”成一篇连贯的文档。这样既有完美的外观，又自带 100% 准确的点击锚点。

```tsx
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

// 接收后端的 UDM 数组
export function StructuredMarkdownViewer({ chunks, activeChunkIds, onChunkClick }) {
  return (
    <div className="structured-md-container p-4 space-y-4">
      {chunks.map((chunk) => {
        const isActive = activeChunkIds.includes(chunk.chunk_id);
        
        return (
          <div 
            key={chunk.chunk_id}
            id={`chunk-${chunk.chunk_id}`}
            onClick={() => onChunkClick(chunk.chunk_id)}
            className={`
              relative p-2 rounded border border-transparent cursor-pointer transition-colors
              ${isActive ? 'bg-yellow-100 border-yellow-400 shadow-sm' : 'hover:bg-gray-50'}
            `}
          >
             {/* 如果是图片块，特殊渲染 */}
             {chunk.type === 'image' && (
               <div className="text-sm text-gray-400 italic">[图片块 - 点击查看左侧 PDF 原图]</div>
             )}

             {/* 文本和表格块，用 ReactMarkdown 渲染各自独立的 content */}
             {chunk.type !== 'image' && (
               <ReactMarkdown remarkPlugins={[remarkGfm]} className="prose prose-sm max-w-none">
                 {chunk.content}
               </ReactMarkdown>
             )}
          </div>
        );
      })}
    </div>
  );
}
```

#### 🧠 Step 4: 零容错 LLM 抽取逻辑闭环 (The 0-Error Prompt)
*Cursor 提示：这是最后一块拼图。修改喂给 LLM 的数据拼装方式。*

现在，前端中间栏展示的是按 Chunk 渲染的视图。大模型也必须“看”到同样的结构。
在 `backend/app/llm/extract.py` 中，拼装 LLM 的 `system_prompt` 或 `user_message`：

```python
# 拼装给大模型的文本流，强制注入隐藏的 chunk_id
llm_input_text = ""
for chunk in chunks:
    # 巧妙利用 HTML 注释，大模型能看懂，但不会当成正文
    llm_input_text += f"\n\n<!--[source_id: {chunk.chunk_id}] -->\n"
    llm_input_text += chunk.content
```

大模型的 Prompt 必须加上这句铁律（Ironclad Rule）：
> "你提取的每一个 value，都必须严格向上文寻找距离它最近的 `<!-- [source_id: xxx] -->` 标签，并将该 ID 填入 `source_chunk_ids`。**绝对不许伪造 ID！**"

---

**不要再对字符串做匹配了，那是一切混乱的根源。走向结构化渲染，才是工业级文档 AI 系统的正路！**