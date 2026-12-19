"""在临时副本启动两次 MCP。附加测试使用可控日期，不修改电脑时间和真实学习记录。"""
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import date, timedelta
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import tomllib

if __name__=="__main__":
    config=Path(__file__).resolve().parent/".codex/config.toml"
    if config.exists() and not os.environ.get("STUDYMIND_TEST_CHILD"):
        import subprocess
        configured=Path(tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"]["studymind"]["command"])
        if configured.is_file() and configured.absolute()!=Path(sys.executable).absolute():
            sys.exit(subprocess.call([str(configured),str(Path(__file__).resolve())],
                      env={**os.environ,"STUDYMIND_TEST_CHILD":"1"}))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import core, quiz, fixtures

HERE = Path(__file__).resolve().parent
COURSE = "操作系统"
ITEM = dict(topic="阻塞解除", stem="进程在等磁盘读取。读完后尚未获得调度，它处于什么状态？",
            choices=["运行态","就绪态","阻塞态","已终止"], correct="B",
            explanation="等待的事件已经完成，但它还没有得到处理器。",
            quote="I/O 完成后，等待该事件的进程从阻塞态转为就绪态。")
VARIANT = dict(ITEM, stem="甲进程占用处理器，乙等待的同步 I/O 刚完成。乙尚未获调度，应进入哪一状态？",
               choices=["阻塞态","已终止","运行态","就绪态"], correct="D")


@asynccontextmanager
async def client(folder):
    # 仅转发本地 Python 库路径，stdio_client 自行补充基本系统环境。
    env = {k: os.environ[k] for k in ("PYTHONPATH", "PATH") if k in os.environ}
    env["PYTHONUTF8"] = "1"
    params = StdioServerParameters(command=sys.executable, args=[str(folder/"server.py")],
                                   cwd=folder, env=env)
    async with stdio_client(params) as (rx, tx):
        async with ClientSession(rx, tx) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert len(tools.tools) == 35

            async def call(name, expect_error=False, **kwargs):
                res = await session.call_tool(name, arguments=kwargs)
                assert bool(res.isError) == expect_error, (name, res.content)
                if not expect_error:
                    return res.structuredContent or json.loads(res.content[0].text)
            yield call



async def verify_formats(folder,call):
    tmp=folder/"中文课件"
    fixtures.build(tmp)
    course="自定义测试组"
    assert (await call("scan_folder",path=str(tmp)))["count"]==4
    assert (await call("scan_folder",path=str(tmp),recursive=True))["count"]==5
    uploaded=await call("import_materials",path=str(tmp),course=course)
    docs={r["file"]:r for r in uploaded["documents"]}
    assert len(docs)==3 and len(uploaded["failed"])==1 and docs["英文术语.pdf"]["warnings"]
    assert len((await call("list_documents",course=course))["documents"])==3
    ppt=docs["进程.pptx"]["doc_id"]
    pdf=docs["英文术语.pdf"]["doc_id"]
    scope={"course":course,"doc_ids":[ppt,pdf]}
    sample=(await call("read_pages",doc_id=ppt,start=2))["parts"][0]
    assert "表格定位" in sample["body"] and "备注定位" not in sample["body"]
    assert "blocked" in (await call("read_pages",doc_id=pdf,start=2))["parts"][0]["body"]
    assert "表格测试词" in (await call("read_pages",doc_id=docs["调度.docx"]["doc_id"]))["parts"][0]["body"]
    assert (await call("import_materials",path=str(tmp/"进程.pptx"),course=course))["documents"][0]["status"]=="unchanged"
    await call("import_materials",path=str(tmp/"进程.pptx"),course=course,include_notes=True)
    sample=(await call("read_pages",doc_id=ppt,start=2))["parts"][0]
    assert "备注定位" in sample["body"]
    assert (await call("import_materials",path=str(tmp/"sub/补充.txt")))["course"]=="补充"
    assert (await call("get_knowledge_tree",**scope,limit=2))["next_offset"]==2
    assert {r["doc_id"] for r in (await call("search_notes",query="CPU",**scope))["hits"]}=={ppt,pdf}
    assert (await call("search_notes",query="读盘结束后能直接跑吗",keywords=["阻塞解除"],**scope))["hits"][0]["page"]==2
    sid=sample["source_id"]
    quote="等待的事件完成后，进程从阻塞态转为就绪态。"
    n=dict(source_id=sid,heading="区分就绪和运行",summary="获得调度前为就绪态。",quote=quote,recall="事件结束意味着什么？")
    notes=await call("export_notes",notes=[n],**scope)
    assert quote in Path(notes["path"]).read_text(encoding="utf-8")
    await call("export_notes",True,notes=[dict(n,quote="这不是一段真实的引文")],**scope)
    q=dict(ITEM,source_id=sid,quote=quote)
    questions=[q,dict(q,kind="判断",choices=[],stem="事件完成等于获得调度。",correct="B"),
        dict(q,kind="多选",stem="事件完成后，尚未获得处理器，哪些表述成立？",choices=["已经就绪","正在运行","尚未获得 CPU","已经终止"],correct="AC"),
        dict(q,kind="填空",choices=[],stem="阻塞解除后进入哪一态？",correct="就绪态"),
        dict(q,kind="简答",choices=[],stem="为何不能立即执行？",correct="仍需获得 CPU 调度"),
        dict(q,kind="综合",choices=[],stem="解释事件完成和处理器调度的区别。",correct="就绪和运行对应不同阶段。")]
    await call("export_exam",True,questions=questions,expected_points=99,**scope)
    exam=await call("export_exam",questions=questions,expected_points=30,**scope)
    assert exam["points"]==30 and quote not in Path(exam["exam"]).read_text(encoding="utf-8")
    assert quote in Path(exam["answers"]).read_text(encoding="utf-8")
    assert (await call("list_exams",course=course))["exams"][0]["total"]==6
    ids=exam["question_ids"]
    for i,a in enumerate(["A","B","CA","就绪态","仍需获得处理器调度","两次状态不同"]):
        r=await call("submit_answer",question_id=ids[i],answer=a)
        if i>3:
            assert not r["saved"] and r["requires_self_assessment"]
            await call("record_reflection",question_id=ids[i],answer=a,passed=True)
    report=await call("study_report",course=course,exam_id=exam["exam_id"])
    assert (report["earned"],report["self_assessed"])==(25,2)
    assert (await call("export_wrong_book",course=course))["count"]==1
    plan=await call("create_review_plan",**scope,exam_date=str(date.today()+timedelta(days=4)),daily_minutes=55)
    data=await call("get_study_plan",course=course)
    assert len(data["days"])==4 and all(sum(t["minutes"] for t in d["tasks"])==55 for d in data["days"])
    assert "阻塞解除" in data["days"][0]["tasks"][0]["task"]
    assert (await call("update_task_status",plan_id=plan["plan_id"],task_id=data["days"][0]["tasks"][0]["task_id"]))["completed"]==1
    print("导入、页码、备注、范围检索、引文、六种题型、单独导出、学习计划通过。")

async def verify(folder):
    async with client(folder) as call:
        assert not (await call("list_courses"))["courses"]
        assert set((await call("list_courses"))["available_samples"]) >= {COURSE, "数据库"}
        await verify_formats(folder,call)
        for c in [COURSE,"数据库",COURSE]:
            result = await call("sync_course", course=c)
            print(c, result)
        cases = [
            ("I/O 完成后，进程会直接运行吗", "阻塞解除"),
            ("进程和线程共享哪些内容", "进程与线程"),
            ("时间片耗尽", "时间片耗尽"),
            ("死锁有哪些必要条件", "死锁的必要条件"),
            ("资源有序分配", "资源有序分配"),
            ("互斥与同步", "互斥与同步"),
            ("缺页异常", "缺页处理"),
            ("页内偏移", "分页与页表"),
            ("LRU", "页面置换"),
            ("就绪态是什么意思", "三态模型"),
        ]
        hits = 0
        for query, expected in cases:
            rows = (await call("search_notes", course=COURSE, query=query))["hits"]
            hits += any(expected in r["location"] for r in rows)
            assert all(r["course"] == COURSE for r in rows)
        print(f"操作系统固定样例 Top-3 命中 {hits}/{len(cases)}")
        assert hits == len(cases)
        for c in ("数据库", COURSE):
            rows = (await call("search_notes", course=c, query="等待", limit=10))["hits"]
            assert rows and all(r["course"] == c for r in rows)
        assert not (await call("search_notes",course=COURSE,query="量子纠缠"))["hits"]
        sid = (await call("search_notes",course=COURSE,query="阻塞解除"))["hits"][0]["source_id"]
        assert ITEM["quote"] in (await call("get_source",source_id=sid))["body"]
        await call("create_question", True, source_id=sid, **dict(ITEM,quote="虚构一句不存在的讲义原文"))
        q = await call("create_question",source_id=sid, **ITEM)
        assert not {"correct","quote","explanation"} & set(q)
        qid = q["question_id"]
        assert (await call("pending_questions",course=COURSE))["pending"] == [q]
        wrong = await call("submit_answer", question_id=qid,answer="A")
        assert not wrong["is_correct"] and wrong["review"]["streak"] == 0
        assert (await call("submit_answer",question_id=qid,answer="A"))["already_recorded"]
        await call("submit_answer", True, question_id=qid,answer="B")
        print("进程 1 通过。课程隔离、无命中、引文校验、待答恢复、重复提交均通过。")
    async with client(folder) as call:
        assert (await call("get_study_plan",course="自定义测试组"))["days"][0]["tasks"][0]["done"]
        state = await call("review_queue", course=COURSE)
        assert [r["review_id"] for r in state["items"]] == [qid]
        q2 = await call("create_question",source_id=sid, review_id=qid, **VARIANT)
        result = await call("submit_answer",question_id=q2["question_id"],answer="D")
        assert result["review"]["streak"] == 1
        assert result["review"]["due"] == (date.today()+timedelta(days=1)).isoformat()
        assert not (await call("review_queue",course=COURSE))["items"]
        report = await call("study_report",course=COURSE)
        assert sum(r["answered"] for r in report["stats"]) == 2
        assert report["reviews"] == {"待到期":1}
        print("进程 2 通过。重启后找到错题，变式答对，复习推迟到次日。")
    return sid, qid


def verify_dates(folder, sid, qid):
    core.DB = folder/"study.sqlite3"
    core.library.ROOT = folder/"materials"
    core.today = lambda: date.today()+timedelta(days=1)
    new = dict(ITEM, stem="另一进程仍在运行，本进程等待读盘的条件已解除。它目前处于哪一态？")
    q3 = quiz.create_question(source_id=sid,review_id=qid,**new)
    quiz.submit_answer(q3["question_id"],"B")
    assert quiz.study_report(COURSE)["reviews"] == {"已完成":1}
    path = core.library.ROOT/COURSE/"01-进程管理.md"
    path.write_text("\n"+path.read_text(encoding="utf-8"),encoding="utf-8")
    core.sync_course(COURSE)
    assert core.get_source(sid)["location"] != "阻塞解除 第10–11行 · 片段1"
    path.write_text(path.read_text(encoding="utf-8").replace(ITEM["quote"],"已更换本节示例。"),encoding="utf-8")
    core.sync_course(COURSE)
    try:
        core.get_source(sid)
    except ValueError:
        pass
    else:
        raise AssertionError("旧来源未失效")
    assert quiz.study_report(COURSE)["reviews"] == {"旧来源":1}
    print("模拟次日通过。第二次答对后本轮完成，来源改动后旧题不再进入队列。")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请移除 -O 后运行，以启用测试断言")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        for name in ("server.py","core.py","library.py","quiz.py","study.py","render.py"):
            shutil.copyfile(HERE/name, folder/name)
        for course, names in {COURSE:["01-进程管理.md","02-同步与死锁.md","03-内存管理.md"],
                              "数据库":["01-事务.md"]}.items():
            target = folder/"materials"/course
            target.mkdir(parents=True)
            for f in names:
                shutil.copyfile(HERE/"materials"/course/f, target/f)
        sid, qid = asyncio.run(verify(folder))
        verify_dates(folder, sid, qid)
    print("全部完成。以上均为固定示例，不涉及真实学生或 AI 自动出题。")
