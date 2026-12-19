# StudyMind V2.2 —— 基于 MCP 与 Agent Skills 的课件解析与个性化智能复习助手

直接导入 PDF、PPTX 或课件文件夹，用自己的课件提问、做题和复习。35 个 MCP 工具负责解析文件、查证原文和保存学习记录，11 个 Skills 负责组织交互。新项目从空库开始，原地升级沿用已有记录。可打开[开始使用](开始使用.html)查看示例和[验收报告](验收报告.html)。

## V2.2 快速体验

在含 `server.py` 的项目里开启新会话。已经完成 V2.1 本机配置的目录可直接使用，文件夹名称可以保持不变。首次正常写入会补建保存计划范围与已读进度的 `plan_context` 表。只读查询兼容尚未建这张表的旧库。

1. `$course-organizer 把我的两份讲义和老师的考试要求导入同一课程，分别列出文件名和未读取的页。`
2. `$syllabus-audit 以老师给的考试要求为清单，只在两份讲义中找证据。逐条列出有依据、部分覆盖、未检出和待核对的内容，先告诉我最该补什么。`
3. `$study-tutor 我来复述第一个概念。找出我漏掉的条件，先别把答案告诉我。`
4. `$daily-review 今天只有 12 分钟，只复习第一份讲义。合并错题、卡片和未完成的任务，不开始计时，也不打卡。`
5. `$review-planner 我已经完成了昨天的精读。先核对记录，再沿用原课件范围，把剩下三天按每天 30 分钟重新安排。`

### 两个新增 Skill

| Skill | 依据和操作 | 关键边界 |
|---|---|---|
| [考纲查漏](.agents/skills/syllabus-audit/SKILL.md) | 核对考纲的每项要求，在指定讲义中搜证据，给原句、页码和补习建议 | 独立考纲不进入讲义范围。混排时排除纯考纲片段，同一段中要求和正文逐句区分。无法读取的页标为待核对 |
| [今日复习](.agents/skills/daily-review/SKILL.md) | 按今天的到期原题、待答变式、记忆卡和未完成的计划分配时间 | 只问安排时只读。按原题编号合并同一个复测，已完成的精读不重复安排。时间不足时说明暂缓项 |

### 原有九个 Skill 的使用区别

| 想做的事 | Skill | V2.2 行为 |
|---|---|---|
| 预览、导入或更新文件 | [课件导入与整理](.agents/skills/course-organizer/SKILL.md) | 预览不入库。更新保留课程名，只向后传本轮成功的文件 |
| 直接查某页或比较不同讲义 | [课件问答](.agents/skills/course-qa/SKILL.md) | 分别核对来源和条件，标出证据不足的部分 |
| 自己先讲，等提示 | [引导学习](.agents/skills/study-tutor/SKILL.md) | 复述、追问、修正、换情境验证，口头练习不自动记分 |
| 要章节提纲或可打印的笔记 | [复习笔记](.agents/skills/exam-preparation/SKILL.md) | 单文件直接整理，导出注明出处与遗漏 |
| 正式出卷、继续原卷 | [模拟考试](.agents/skills/mock-exam/SKILL.md) | 按题号续答，查看进度不启动计时，主观题自评后才入账 |
| 诊断或复测原来的错题 | [错题训练](.agents/skills/error-training/SKILL.md) | 先查同卷、同材料的待答变式，学生确认后才记错因 |
| 制卡、翻面或反馈 | [记忆卡片](.agents/skills/flashcard-generator/SKILL.md) | 支持限定课件抽卡，查看答案不触发下次复习日期更新 |
| 查计划、打卡或按进度重排 | [复习计划](.agents/skills/review-planner/SKILL.md) | 按原计划中已完成的阅读任务优先安排未读单元，保留旧计划与应复测错题 |
| 临考只剩一段连续时间 | [考前冲刺](.agents/skills/exam-cram/SKILL.md) | 按实际时间取舍，仅已到期的错题优先。少于 10 分钟在对话中给安排 |

### MCP 接口变更

- `search_notes` 可在术语扩展和排序前用 `exclude_source_ids` 排除考纲片段。只传当前课件范围内的来源编号。
- `review_queue`、`pending_questions`、`due_flashcards`、`get_study_plan` 均可选传 `doc_ids`。空列表、跨课程、无效或失效编号会报错。计划仅保留全部来源均在范围内的任务，`excluded_tasks` 提示被过滤数量。局部查询可能隐藏全计划的遗漏清单。
- `review_queue` 可传 `exam_id`，返回原题编号、原卷编号和已有的变式编号。`due_flashcards` 返回筛选后的 `total`、卡片正面和来源编号，`limit` 只影响本次显示的张数。
- `create_review_plan` 传 `previous_plan_id` 时保存新快照。默认沿用 V2.2 原计划的课件范围。V2.1 计划没有保存完整范围，重排须传明确的 `doc_ids`。已完成的精读或速查按仍有效的片段继承，回忆、翻卡、自测不代替精读。单元总数等于继承的 `carried_topics` 加新安排的 `scheduled` 加未排入的 `omitted` 数量。用户确认后才更新任务状态。

## MCP 优化说明

- 35 个工具均提供字段级输出结构和读写提示。17 个只读工具在查询已有学习库时使用 SQLite 只读连接。新目录首次查询不会创建学习库。支持结构化结果的客户端可以直接取 `structuredContent`，原 JSON 文本同时保留。
- 检索按片段正文和标题缓存分词，查询时重新核对课程、文件和当前有效来源。单独查询 `RAM` 不会命中 `program`，`C`、`C++`、`C#` 分开处理。知识树和课件分析按页取正文，分析结果新增 `doc_id` 和 `page`。
- 课程没有有效课件时，`search_notes` 返回空的 `hits` 和可读的 `warnings`。如果显式传入空列表、跨课程或已失效的文档编号，调用会报错。先通过 `list_documents` 确认文件状态和课程名。
- 多选题的标准答案、独立复核和提交均接受 `AC`、`A、C`、`Ｃ，ａ` 等写法。重复或越界的字母会被拒绝。按试卷查找复习题时会追溯原题所属试卷，不将变式计入原卷分数。
- 已配置的 V2.1 目录更新源码后，重新启动项目中的 MCP 会话即可。原学习库可直接使用。下一次正常写入时，程序会补建按文档页码、题目来源和原题查询的索引。

## 启动方式

- 本机已配置目录可直接作为新项目打开。项目的 .codex/config.toml 指定本机隔离 Python 和 server.py。请保留配置指向的 Python 环境。这个配置只对该项目生效。
- ZIP 便携版解压后在含 server.py 的目录运行 `python setup_local.py`。要求 Python 3.11–3.14，首次安装要联网。脚本创建目录内 .venv，安装依赖，测试通过后写入项目的 .codex/config.toml。已有同名配置时不覆盖。移动已配置目录后请核对两个绝对路径。
- 用 Codex 打开含 .agents 和 .codex 的项目，在受信任环境下加载该项目的 MCP 设置，开启新会话。可先问“列出 studymind 可以使用的工具和已入库的文档”。程序用标准输入输出通信，单独双击 server.py 不会出现聊天窗口。
- 项目使用本地 SQLite、HTML、CSV 和项目配置。无需另外给 MCP 配模型密钥。AI 整理、问答和组卷由客户端模型完成，返回给客户端的课件文本可能会进入模型上下文，请仅导入允许在该环境处理的资料。

## 推荐使用流程

若项目服务未自动加载，可在本项目目录执行 `python start_codex.py --check`，查看显式加载时的服务器设置。然后执行 `python start_codex.py` 打开带本次服务参数的 Codex CLI。此入口已在本机 CLI 验证配置识别，使用当前版本仍支持的 -c 参数，不会注册全局服务。项目配置只在受信任项目中自动加载，详见 [Codex 配置文档](https://developers.openai.com/codex/config-basic/)。

1. `$course-organizer 把 D:/复习/专业课 目录中的课件导入为“专业课”，包含子目录。列出每个文件、未读出的页和知识点。`
2. `$course-qa 只根据刚才成功导入的文件，解释第一个文件第 5 页，引用原文。另一份课件是否提到同一概念？`
3. `$exam-preparation 把这批课件整理成一份考前笔记。按章节列出定义、易混点和自测问题，注明出处并导出。`
4. `$mock-exam 只按这批课件出一套 100 分模拟卷，附独立答案和解析。材料不足时说明，别编考点。先给我第一题，不公布答案。`
5. `$error-training 读取刚才的错题，定位原文，换一个情境考我。训练后导出错题集。`
6. `$review-planner 距考试还有 5 天，每天 45 分钟。按错题和课件安排复习，给我计划文件。`

路径仅为示例。单文件可以直接给路径，无须单独准备课程。若聊天附件无法被本机服务读取，请使用本地可读取的路径。使用 .pptx 而非 .ppt 可省去转换。文件更新后对原路径和同一课程再次导入。

## 不接入 AI 客户端时的快捷方式

在已配置的项目目录运行下列命令。使用原文摘录与自动填空，无须模型调用，也不会自动给主观题打分。

```powershell
python quickstart.py "materials/操作系统" --days 5 --minutes 45
python quickstart.py "D:/课程/第一讲.pptx" --notes --count 8
python quickstart.py "D:/复习资料" --recursive --course "期末复习" --days 7 --minutes 60
```

输出保存在 exports 下。HTML 文件可在浏览器中打印或另存为 PDF。每次生成新文件，原始资料不会修改。首次示例运行会在本项目实际入库并新增试卷。无合适原文时会减少题数或不生成填空，仍可由 Skill 用真实引文命题。

## 学习功能与边界

- $study-tutor 依据原页逐步辅导，$flashcard-generator 提供翻面 HTML、CSV 和到期抽查，$exam-cram 负责连续 10–720 分钟的限时冲刺。命令行可加 --cards --cram 30。
- analyze_materials 区分课件明确标记和版式信号，识别显式加粗、RGB 字色、28pt 及以上文字、正文公式与例题。母版继承样式和图片内公式不保证提取。compare_documents 比较同名标题与完全相同的正文。
- 关键词以 BM25 排序，再考虑标题和短语。自带一组初始词表，支持从括号内缩写和课程别名扩展。自定义别名只作用于当前课程。相关性评分不能证明结论成立。
- 出题前调用 validate_question、save_question_draft。将草稿编号交给另一会话，仅用 review_question_draft(draft_id) 获取题面与证据，不提供拟定答案。依据课件解题后带 independent_answer 与 reason 复核。分歧需新建草稿，不能覆盖或发布。复核通过的 draft_ids 可用于 export_exam，单题可向 create_question 提交 draft_id。简答和综合需要对应评分要点原句。旧版直接传题仍保留，属于未复核入口，自动规则只检查明确矛盾，不能代替人工审题。
- begin_question 从题目展示时计时，包含暂停，未启动则没有耗时。get_question_history 分开保存作答、时间、来源和学生确认的错因。diagnose_error 返回可能的原因，confirmed_cause 仅在学生明确说明后记录。当前统计默认排除失效题，archived 单列历史。
- 记忆卡片只有提交 remembered 后才记录，答对的间隔依次为 1、3、7、14、30 天，遗忘当天重练。未到期不会重复加分。HTML 是离线阅读副本，持久化通过对话工具写入。
- 日程限制每日精读数量，过长章节以三段为一组，剩余项写在 omitted。用户完成勾选后仍能查看遗漏内容。每日计划与单次冲刺按照不同时间预算执行。

## 系统结构与 35 个工具

| 组件 | 工具 |
|---|---|
| core.py 导入管理 | scan_folder、import_materials、list_courses、sync_course、list_documents |
| core.py 课件检索 | read_pages、get_knowledge_tree、search_notes、get_source、set_course_terms、analyze_materials、compare_documents |
| study.py 整理与组卷 | export_notes、export_exam、list_exams、export_flashcards、due_flashcards、flip_flashcard、exam_cram |
| quiz.py 答题与错题 | create_question、pending_questions、submit_answer、record_reflection、review_queue、study_report、export_wrong_book、validate_question、save_question_draft、review_question_draft、begin_question、get_question_history、diagnose_error |
| study.py 日程 | create_review_plan、get_study_plan、update_task_status |

library.py 负责文件解析、分块和关键词排序。render.py 导出不依赖外网的 HTML。server.py 是本地 MCP 入口。11 个 Skill 位于 .agents/skills 下，每个目录包含 SKILL.md 和中文界面描述 agents/openai.yaml。

### 资料范围和页码

- import_materials 合并单个文件和文件夹两种入口，可通过 course 自定义分组。默认仅当前目录，recursive=true 扫描子目录。只读指定路径，导入前可以用 scan_folder 预览。服务有本机进程的文件读取能力，请只在受信任的客户端中使用。
- 解析文字 PDF、PPTX 的文本框和表格、分组文本及按需开启的备注、DOCX 正文和表格、UTF-8 TXT/MD。PDF 以物理页、PPTX 以幻灯片从 1 开始计数。Word、Markdown 和文本文档按节或段落、行号引用，不虚构印刷页码。旧式 .ppt 依赖可执行的 LibreOffice，本次未实测转换。
- 不含 OCR、图片内容识别或公式识别。复杂排版、扫描件和图示需要对照原件检查。文件上限 160 MiB，压缩 Office 文档展开后总量上限 640 MiB。坏文件会单独列出，不阻止其他文件导入。
- 同一课程同路径按文件内容判断增量更新。未变的正文沿用原片段编号，行号变化更新引用。正文变化后旧题标记为旧来源，仍保留历史。批量导入为追加和更新，文件移走、改名不会自动同步删除。已知文件更新失败后旧片段立即停用，list_documents 会报告 stale 和导入错误。更新成功后按正文恢复关联。同名文件显示父目录和短编号。限定“本次文件”请传导入成功的 doc_ids。新目录独立建库，未迁移旧版个人历史。
- 提取标题和重点原句供 AI 整理，大段每 800 字符切分，最多重叠 80 字符。search_notes 按课程和文档集合进行关键词排序，可由 Skill 传入同义词。检索不是向量语义搜索，分数不是置信度。
- 答案依据必须为活动片段内的连续原句。系统校验引文存在、重复题干、选项数量和总分；答案是否正确和题意是否唯一仍需复核。试卷和解析文件分离，模型及调用参数可能展示答案，仅适合自测。多选需完全匹配，填空默认只忽略首尾空白，保留大小写和中间空格，明确需要时可传 match_mode=ignore_case，简答与综合为核对要点后的通过或未通过自评，不做自动部分分。
- 复习以原始错题为单位。答错当天可练，变式答对一次后次日再练，连续两次答对本轮完成。计划从本地今天到考前一天，按到期错题、错题历史和指定重点排序。每日分配回忆、精读与自测。计划及导出为快照，学习情况变更后可以重新生成。没有后台提醒。

## 复现验证

在完成本机配置的 Windows 项目目录运行以下命令。第一条完成五组验收，第二条独立测试检索和分页耗时。

```powershell
.\.venv\Scripts\python.exe verify.py
.\.venv\Scripts\python.exe mcp_bench.py
```

`verify.py` 依次运行课件与学习状态回归、原版 16 项扩展测试、11 组 Skill 工作流、10 组 MCP 专项测试和 `test_v22.py` 的 V2.2 专项检查。使用临时项目，通过标准输入输出调用真实服务，不联网调用模型。工作流测试使用预设的工具调用顺序。技能选择与回答质量需要另外试用。`mcp_bench.py` 使用 1,000 个模拟片段，分别记录首次调用和后续 10 次的中位耗时。可在命令末尾传入另一份项目的路径，用同一环境测试旧版。

已安装环境执行 `python check_demo.py`，便携版可用 `.venv/Scripts/python.exe check_demo.py`。本机项目可用配置中 command 指向的解释器。自动测试使用临时目录，两次启动 stdio 服务验证基础功能，不写正式数据库。fixtures.py 动态构造 PDF、PPTX、DOCX 与损坏文件，用来检验页码、备注、表格、跨文件检索和失败隔离。后续检查题型、计分、错题、重复提交、重启恢复、计划分钟总和、空行变化和来源更新。

examples 内是自编《操作系统》样例的静态产物，模拟首答错误一次，生成 4 天、每天 45 分钟的计划。不代表真实学生或在用户客户端中产生的记录。固定题目与问答控制流程已做协议测试，实际模型的隐式触发和生成质量需要在具体客户端中验证。

官方参考：[MCP 配置](https://developers.openai.com/codex/mcp/) · [项目内 Skills](https://developers.openai.com/codex/skills/) · [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
