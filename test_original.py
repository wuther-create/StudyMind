"""StudyMind v2 扩展验收。仅在临时副本中操作，JSON 结果输出到标准输出。

用项目虚拟环境的 Python 启动，可将 StudyMind-v2 目录作为第一个参数。
脚本与 StudyMind-v2 目录并排放置时无需参数。退出码 1 表示发现未通过的验收项。
"""
from pathlib import Path
import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("project",nargs="?",default=Path(__file__).resolve().parent/"StudyMind-v2")
args = parser.parse_args()
root = Path(args.project).resolve()
if not (root/"server.py").is_file() and (Path.cwd()/"server.py").is_file() and len(sys.argv)==1:
    root=Path.cwd()
if not (root/"server.py").is_file():
    sys.exit("请传入 StudyMind-v2 项目目录")
try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from pypdf import PdfReader,PdfWriter
except ImportError:
    sys.exit("请使用运行 StudyMind 的 Python 环境。可用 .codex/config.toml 中的 command 路径。")
sys.path.insert(0,str(root))
sys.dont_write_bytecode=True
import fixtures

report={"checks":[],"retrieval":[]}
def check(name,ok,observed):
    report["checks"].append(dict(name=name,passed=bool(ok),observed=observed))

tests=[
    ("进程被唤醒后去哪","阻塞解除",["阻塞解除","就绪态"]),
    ("读盘结束后能直接跑吗","阻塞解除",["I/O 完成","阻塞解除"]),
    ("分给我的 CPU 时间用完了会怎么样","时间片耗尽",["时间片","抢占"]),
    ("几个任务互相卡住需要满足什么要求","死锁的必要条件",["死锁","必要条件"]),
    ("如何避免大家拿着锁互相等","资源有序分配",["资源有序分配","循环等待"]),
    ("新来的和最近用过的，谁先被淘汰","页面置换",["FIFO","LRU"]),
    ("想读的那一页还没装进内存怎么办","缺页处理",["缺页异常","请求分页"]),
    ("逻辑地址转换时哪一部分保持原样","分页与页表",["地址变换","页内偏移"]),
    ("程序已经准备好了但还没抢到 CPU 属于哪种情况","三态模型",["就绪态","三态模型"]),
    ("同一个程序里的执行单元共用什么东西","进程与线程",["线程","共享地址空间"]),
]

async def audit(base):
    for name in ["core.py","server.py","study.py","quiz.py","library.py","render.py"]:
        shutil.copyfile(root/name,base/name)
    shutil.copytree(root/"materials"/"操作系统",base/"materials"/"操作系统")
    assets=base/"新课件"
    fixtures.build(assets)
    params=StdioServerParameters(command=sys.executable,args=[str(base/"server.py")],cwd=base,
        env={"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"})
    with (base/"stderr.log").open("w",encoding="utf8") as err:
        async with stdio_client(params,errlog=err) as (rx,tx), ClientSession(rx,tx) as client:
            await client.initialize()
            report["tools"]=len((await client.list_tools()).tools)
            async def call(fn,allow_error=False,**kwargs):
                r=await client.call_tool(fn,kwargs)
                if r.isError:
                    if allow_error:
                        return {"error":r.content[0].text}
                    raise RuntimeError((fn,r.content[0].text))
                return r.structuredContent or json.loads(r.content[0].text)

            course="操作系统"
            await call("sync_course",course=course)
            for query,wanted,keys in tests:
                row=dict(question=query,target=wanted,keywords=keys)
                for kind,extras in [("plain",[]),("expanded",keys)]:
                    top=(await call("search_notes",course=course,query=query,keywords=extras,limit=3))["hits"]
                    row[kind]=[x["chapter"] for x in top]
                    row[kind+"_hit"]=wanted in row[kind]
                report["retrieval"].append(row)
            report["top3"]={k:sum(r[k+"_hit"] for r in report["retrieval"]) for k in ("plain","expanded")}
            r=await call("search_notes",course=course,query="请用银行家算法验证死锁的安全序列")
            report["out_of_scope"]=[{"title":x["chapter"],"matches":x["matches"]} for x in r["hits"]]
            p=await call("import_materials",course="课堂",path=str(assets))
            check("损坏文件单独报告",len(p["documents"])==3 and len(p["failed"])==1,
                  [len(p["documents"]),len(p["failed"])])
            h=(await call("search_notes",course="课堂",query="CPU",limit=10))["hits"]
            kinds={Path(q["file"]).suffix for q in h}
            check("跨 PDF、PPTX、DOCX 检索",len(kinds)==3,sorted(kinds))
            ppt=next(d["doc_id"] for d in p["documents"] if d["file"].endswith("pptx"))
            n=await call("read_pages",doc_id=ppt,start=2)
            check("备注默认关闭且表格可读","表格定位" in n["parts"][0]["body"] and "备注定位" not in n["parts"][0]["body"],n["parts"][0]["location"])

            # 150 页格式和分页压力测试，重复两种模板，不能代表 150 个不同考点。
            original=PdfReader(assets/"英文术语.pdf")
            w=PdfWriter()
            for i in range(150):
                w.add_page(original.pages[i%2])
            f=base/"150页.pdf"
            w.write(f)
            start=time.perf_counter()
            p=await call("import_materials",path=str(f))
            report["pdf_import_seconds"]=round(time.perf_counter()-start,3)
            used=set()
            cursor=0
            while cursor is not None:
                data=await call("get_knowledge_tree",course=p["course"],offset=cursor)
                used.update(x["page"] for x in data["outline"])
                cursor=data["next_offset"]
            check("150 页 PDF 翻页取完",used==set(range(1,151)),len(used))
            last=await call("read_pages",doc_id=p["doc_ids"][0],start=150)
            check("第 150 页内容准确","blocked process" in last["parts"][0]["body"],last["parts"][0]["location"])

            # 更新失败与可见性。保留上版有价值，但结果需提示旧版本。
            f=base/"考试安排.md"
            f.write_text("# 地点\n本次考试地点为金桂楼，考试时间是周三。",encoding="utf-8")
            await call("import_materials",path=str(f))
            f.write_text("",encoding="utf-8")
            bad=await call("import_materials",path=str(f))
            old=await call("search_notes",course="考试安排",query="金桂楼",allow_error=True)
            old_hits=old.get("hits",[])
            check("重新导入失败后旧结果有版本警告或被隐藏",not old_hits or old.get("warnings") or old_hits[0].get("stale"),
                  {"failed":len(bad["failed"]),"old_hits":len(old_hits),"result_keys":list(old)})
            # 同一原文的更新和历史试题
            f=base/"单位.md"
            sentence="本节用 MB 表示兆字节，用 Mb 表示兆比特，请严格区分大小写。"
            other="本课规定有效数据使用蓝色标识，失效数据使用红色标识。"
            f.write_text("# 单位换算\n"+sentence+"\n"+other,encoding="utf-8")
            await call("import_materials",path=str(f))
            s=(await call("search_notes",course="单位",query="兆字节"))["hits"][0]
            q=dict(topic="单位",source_id=s["source_id"],quote=sentence,stem="按材料写出兆字节的符号。",kind="填空",
                correct="MB",explanation="大写 B 表示字节。",choices=[],points=10)
            ex=await call("export_exam",course="单位",questions=[q])
            res=await call("submit_answer",question_id=ex["question_ids"][0],answer="Mb")
            check("保留大小写语义的填空题",not res["is_correct"],{"key":"MB","submitted":"Mb","accepted":res["is_correct"]})
            case_q=await call("create_question",allow_error=True,source_id=s["source_id"],quote=sentence,topic="单位",stem="哪个符号是兆字节？",choices=["MB","Mb","KB","GB"],
                    correct="A",explanation="大写 B 表示字节，所以应当选择 MB。")
            check("允许区分大小写的有效选项","question_id" in case_q,case_q.get("error","accepted"))
            q0=dict(source_id=s["source_id"],quote=other,topic="标识",stem="哪种颜色标识有效数据？",choices=["蓝色","红色","灰色","橙色"],
                    correct="B",explanation="原文写明有效数据用蓝色，故选 A。")
            keytest=await call("create_question",allow_error=True,**q0)
            check("引文真实但标准答案矛盾时阻止发布或提示复核","error" in keytest or keytest.get("warnings"),
                  {"saved":bool(keytest.get("question_id"))})
            q0["correct"]="A"
            q0["stem"]="有效数据使用哪种颜色？"
            one=await call("create_question",**q0)
            await call("submit_answer",question_id=one["question_id"],answer="B")
            f.write_text("# 单位换算\n新版只讨论时间单位，请以本节为准。",encoding="utf-8")
            await call("import_materials",path=str(f))
            queued=await call("review_queue",course="单位")
            check("失效来源不再参与复习",not queued["items"],len(queued["items"]))
            stats=await call("study_report",course="单位")
            report["retired_stats"]=stats
            check("当前成绩与已失效题目的历史得分分离",stats["possible"]==0 or "active_stats" in stats,
                  {"possible":stats["possible"],"earned":stats["earned"],"answered":stats["answered"]})

            # 100 个章节、仅 10 分钟，测试排程能否真正取舍。
            deck=base/"百章.md"
            deck.write_text("\n".join(f"## 专题{i:03d}\n学习目标是理解编号{i:03d}对应的基本性质。" for i in range(100)),encoding="utf-8")
            await call("import_materials",path=str(deck))
            plan=await call("create_review_plan",course="百章",daily_minutes=10,exam_date=str(date.today()+timedelta(days=1)),focus=["专题099"])
            tasks=plan["first_day"]["tasks"]
            check("每日用时与重点排序",sum(t["minutes"] for t in tasks)==10 and "专题099" in tasks[0]["task"],[t["minutes"] for t in tasks])
            check("时间不足时优先分配可完成的小批任务",len(tasks[1]["source_ids"])<100,
                {"minutes":tasks[1]["minutes"],"chapters":len(tasks[1]["source_ids"]),"warning":plan["warnings"]})
            # 导出只有一条符合挖空条件的材料，确保能在不重复的前提下降低题量。
            f=base/"定义.txt"
            f.write_text("同步约束的是多个执行活动的先后顺序。",encoding="utf-8")
            await call("import_materials",path=str(f))
            auto=await call("export_exam",course="定义",count=10)
            check("材料不足时减少题数并提示",auto["count"]==1 and auto["warnings"],auto["count"])
            key=Path(auto["answers"]).read_text(encoding="utf-8")
            exam=Path(auto["exam"]).read_text(encoding="utf-8")
            check("试卷和答案独立导出","多个执行活动的先后顺序" in key and "多个执行活动的先后顺序" not in exam,auto["mode"])
            # 同名文件分处两个子目录，检验学生能否从导出文件定位原件。
            for section,meaning in [("甲","优先任务需要提前安排。"),("乙","普通任务需要按序等待。")]:
                d=base/"资料"/section
                d.mkdir(parents=True)
                (d/"第一章.md").write_text("# 调度\n"+meaning,encoding="utf8")
            m=await call("import_materials",path=str(base/"资料"),recursive=True)
            notes=await call("export_notes",course="资料")
            text=Path(notes["path"]).read_text(encoding="utf-8")
            check("同名文件可从导出引用中区分",("甲" in text and "乙" in text) or all(doc in text for doc in m["doc_ids"]),
               {"doc_ids":len(m["doc_ids"]),"identical_labels":text.count("第一章.md　/　调度")})

with tempfile.TemporaryDirectory(prefix="sm-audit-") as d:
    asyncio.run(audit(Path(d)))
report["total"]=len(report["checks"])
report["passed"]=sum(item["passed"] for item in report["checks"])
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(report,ensure_ascii=False,indent=2))
sys.exit(int(report["total"]!=report["passed"]))
