"""通过真实 stdio 会话检查 MCP 输出、课件隔离、判分和复习。仅在临时项目中写入。"""
import asyncio
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(client, root):
    passed = []
    tools = {t.name:t for t in (await client.list_tools()).tools}
    assert len(tools) == 35
    assert all(t.outputSchema and t.outputSchema["type"] == "object" and
               t.outputSchema["properties"] and t.annotations for t in tools.values())
    readonly = {name for name,t in tools.items() if t.annotations.readOnlyHint}
    assert readonly == set("""scan_folder list_courses list_documents read_pages get_knowledge_tree search_notes
        get_source analyze_materials compare_documents pending_questions review_queue study_report validate_question
        get_question_history list_exams get_study_plan due_flashcards""".split())
    assert {"hits","warnings"} <= set(tools["search_notes"].outputSchema["required"])
    passed.append("工具结构及读写提示")

    async def call(name, *, error=False, **args):
        result = await client.call_tool(name,args)
        assert bool(result.isError) == error, (name,result.content)
        if error:
            return
        # 新客户端使用 structuredContent，旧客户端仍然可以读取同样的 JSON。
        assert isinstance(result.structuredContent,dict), name
        assert result.structuredContent == json.loads(result.content[0].text), name
        return result.structuredContent

    course = "课堂"
    db = root/"study.sqlite3"
    assert not (await call("list_courses"))["courses"]
    empty = await call("search_notes",course=course,query="内存")
    assert await call("get_study_plan",course=course)=={"days":[]}
    assert not empty["hits"] and empty["warnings"] and not db.exists()
    passed.append("空库只读不落盘")

    a,b = root/"课堂.md",root/"补充材料.md"
    quote = "内存由代码区和数据区组成。"
    a.write_text("## Program diagram\n"+quote+"源码采用 C++ 和 C# 编写。\n",encoding="utf8")
    b.write_text("## RAM\n随机存取存储器（RAM）用于临时保存数据。\n"
                 "## 进 程\n第一个进程会等待 I/O。\n## 进程\n第二个进程正处于就绪态。\n",encoding="utf8")
    first = (await call("import_materials",course=course,path=str(a)))["doc_ids"][0]
    second = (await call("import_materials",course=course,path=str(b)))["doc_ids"][0]
    foreign = (await call("import_materials",course="另一课程",path=str(b)))["doc_ids"][0]
    scope = dict(course=course,doc_ids=[first])
    stamp = db.stat().st_mtime_ns
    for query in ("RAM","C"):
        assert not (await call("search_notes",**scope,query=query))["hits"]
    for query in ("Ｃ＋＋","c#"):
        assert (await call("search_notes",**scope,query=query))["hits"]
    hits = (await call("search_notes",course=course,query="RAM"))["hits"]
    assert len(hits)==1 and hits[0]["doc_id"]==second
    assert (await call("search_notes",course=course,query="I/O"))["hits"][0]["page"]==2
    passed.append("英文缩写、全角字符及符号")

    for tool in ("search_notes","analyze_materials","get_knowledge_tree"):
        extra = {"query":"内存"} if tool=="search_notes" else {}
        for ids in ([],[second,foreign],[first,"unknown"]):
            await call(tool,error=True,course=course,doc_ids=ids,**extra)
    assert db.stat().st_mtime_ns==stamp
    passed.append("范围校验和只读保护")

    for tool,key in [("get_knowledge_tree","outline"),("analyze_materials","parts")]:
        all_rows = await call(tool,course=course)
        assert all_rows["total"]==4
        parts = []
        for offset in (0,2,4):
            page = await call(tool,course=course,offset=offset,limit=2)
            assert page["next_offset"]==(2 if offset==0 else None) and page["total"]==4
            parts.extend(page[key])
        assert parts==all_rows[key]
        if key=="parts":
            assert {p["chapter_occurrences"] for p in parts if p["page"] in (2,3)}=={2}
        part = await call(tool,**scope,offset=0,limit=1)
        assert part["total"]==1 and part[key][0]["doc_id"]==first
        await call(tool,error=True,course=course,limit=0)
    passed.append("分页、章节计数及来源")

    await call("set_course_terms",course=course,term="临时昵称",expansions=["代码区"])
    result = await call("search_notes",**scope,query="临时昵称")
    sid = result["hits"][0]["source_id"]
    assert result["keywords"]==["代码区"]
    await call("set_course_terms",course=course,term="临时昵称",expansions=[])
    assert not (await call("search_notes",**scope,query="临时昵称"))["hits"]
    passed.append("自定义术语增删即时生效")

    q = dict(source_id=sid,topic="内存",stem="选择原句提到的区域。",kind="多选",
             choices=["代码区","保留区","数据区","共享区"],correct="Ｃ、a",quote=quote,explanation="故选 A、C。")
    draft = await call("save_question_draft",course=course,question=q)
    args = dict(draft_id=draft["draft_id"],reason="原句提到了这两项")
    await call("review_question_draft",**args,independent_answer="AA",error=True)
    assert (await call("review_question_draft",**args,independent_answer="c，A"))["can_publish"]
    exam = await call("export_exam",**scope,draft_ids=[draft["draft_id"]])
    qid = exam["question_ids"][0]
    for wrong in ("ACDＤ","AZ","、"):
        await call("submit_answer",question_id=qid,answer=wrong,error=True)
    assert (await call("submit_answer",question_id=qid,answer="A、C"))["is_correct"]
    assert (await call("submit_answer",question_id=qid,answer="Ｃ a"))["already_recorded"]
    assert (await call("study_report",course=course,exam_id=exam["exam_id"]))["answered"]==1
    passed.append("多选题复核与重复判分")

    q["stem"]="再次选出内存区域。"
    origin = await call("export_exam",**scope,questions=[q])
    review_id = origin["question_ids"][0]
    assert not (await call("submit_answer",question_id=review_id,answer="A"))["is_correct"]
    variant = await call("create_question",source_id=sid,topic="内存",stem="哪一项是原文明确提及的区域？",
                         choices=q["choices"][:2]+["新区","旧区"],correct="A",quote=quote,
                         explanation="依据材料，应选 A。",review_id=review_id)
    for eid,expected in [(origin["exam_id"],[variant["question_id"]]),(exam["exam_id"],[])]:
        pending = (await call("pending_questions",course=course,exam_id=eid,mode="review"))["pending"]
        assert [p["question_id"] for p in pending]==expected and all("correct" not in p for p in pending)
    assert not (await call("pending_questions",course=course,mode="new"))["pending"]
    passed.append("按原试卷恢复错题变式")

    a.write_text("## 新版\n页表保存地址映射信息。\n",encoding="utf8")
    await call("import_materials",course=course,path=str(a))
    assert not (await call("search_notes",**scope,query="代码区"))["hits"]
    await call("get_source",source_id=sid,error=True)
    assert (await call("search_notes",**scope,query="页表"))["hits"]
    passed.append("更新后旧索引不可见")

    for file in (a,b):
        file.write_text("",encoding="utf8")
        assert (await call("import_materials",course=course,path=str(file)))["failed"]
        if file==a:
            r=await call("search_notes",course=course,query="RAM",doc_ids=[second])
            assert r["hits"] and not r["warnings"]
    failed = await call("search_notes",course=course,query="页表")
    assert not failed["hits"] and all(f.name in str(failed["warnings"]) for f in (a,b))
    await call("search_notes",**scope,query="页表",error=True)
    assert (await call("search_notes",course="另一课程",query="RAM"))["hits"]
    passed.append("全部失效时提示文件名并隔离课程")
    print(f"通过 {len(passed)} 组 MCP 专项测试，35 个工具均声明输出结构，其中 {len(readonly)} 个只读。")


async def main():
    with TemporaryDirectory(prefix="studymind-mcp-") as folder:
        root = Path(folder)
        for name in ("server.py","core.py","library.py","quiz.py","study.py","render.py"):
            shutil.copyfile(Path(__file__).resolve().parent/name,root/name)
        params = StdioServerParameters(command=sys.executable,args=[str(root/"server.py")],cwd=root,
                                       env={"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"})
        with (root/"stderr.log").open("w",encoding="utf8") as err:
            async with stdio_client(params,errlog=err) as (rx,tx), ClientSession(rx,tx) as client:
                await client.initialize()
                await exercise(client,root)


if __name__=="__main__":
    asyncio.run(main())
