"""V2.2 专项验收。临时项目使用合成课件和学习记录，走真实 MCP 标准输入输出。"""
from pathlib import Path
from datetime import date, timedelta
import asyncio
import json
import shutil
import sys
from tempfile import TemporaryDirectory
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import fixtures


async def exercise(folder):
    root=Path(__file__).resolve().parent
    for name in ("server.py","core.py","library.py","study.py","quiz.py","render.py"):
        shutil.copyfile(root/name,folder/name)
    env={"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"}
    params=StdioServerParameters(command=sys.executable,args=[str(folder/"server.py")],env=env,cwd=folder)
    directory=folder/"练习"
    fixtures.build(directory)
    course="期末材料"
    (directory/"考试要求.md").write_text("""# 操作系统期末范围
一、描述阻塞进程等待的事件完成后，何时才能实际运行。
二、解释阻塞态的含义，并画出完整的三态转换图。
三、用银行家算法判定安全序列，展示运算步骤。
四、复述《英文术语》PDF 第 3 页的英文定义。""",encoding="utf-8")
    (directory/"补充答案.md").write_text("# 其他课程\n银行家算法判定安全序列的运算步骤参见补充资料。", encoding="utf-8")
    results=[]
    with (folder/"test.log").open("w",encoding="utf8") as err:
        async with stdio_client(params,errlog=err) as (rx,tx), ClientSession(rx,tx) as client:
            hello=await client.initialize()
            assert "StudyMind V2.2" in hello.instructions
            tools={t.name:t for t in (await client.list_tools()).tools}
            assert len(tools)==35
            for name in ("pending_questions","review_queue","get_study_plan","due_flashcards"):
                assert tools[name].annotations.readOnlyHint
                assert "doc_ids" in tools[name].inputSchema["properties"]
            results.append("四个复习查询均支持只读文件范围")
            async def call(name,error=False,**args):
                response=await client.call_tool(name,args)
                assert bool(response.isError)==error,(name,response.content)
                if not error:
                    assert response.structuredContent == json.loads(response.content[0].text)
                    return response.structuredContent
            r=await call("import_materials",course=course,path=str(directory))
            ids={x["file"]:x["doc_id"] for x in r["documents"]}
            assert len(ids)==5 and len(r["failed"])==1
            scope=[ids["进程.pptx"],ids["英文术语.pdf"]]
            ppt,pdf=scope
            await call("compare_documents",error=True,course=course,doc_ids=[ppt])
            assert (await call("compare_documents",course=course,doc_ids=scope))["chapters"]
            assert (await call("get_knowledge_tree",course=course,doc_ids=[ppt]))["total"]==2
            results.append("单文件走目录，两文件可对比")
            async def search(query,docs):
                return (await call("search_notes",course=course,query=query,doc_ids=docs))["hits"]
            assert (await search("银行家算法",list(ids.values())))
            assert not (await search("银行家算法",scope))
            results.append("排除考纲本身和未选择的文件")
            mix=folder/"合订本.md"
            mix.write_text("# 要求\n实现银行家算法。\n# 正文\n就绪态等待处理器调度。",encoding="utf8")
            mixed=(await call("import_materials",course=course,path=str(mix)))["doc_ids"]
            mixed_scope=dict(course=course,doc_ids=mixed)
            req=(await call("read_pages",doc_id=mixed[0],start=1))["parts"][0]["source_id"]
            assert (await search("银行家算法",mixed))[0]["source_id"]==req
            assert not (await call("search_notes",**mixed_scope,query="银行家算法",exclude_source_ids=[req]))["hits"]
            assert (await call("search_notes",**mixed_scope,query="就绪态",exclude_source_ids=[req]))["hits"]
            await call("search_notes",error=True,query="就绪态",course=course,doc_ids=[ppt],exclude_source_ids=[req])
            results.append("考纲与讲义同文件时先排除指定考纲片段，再进行检索")
            hit=(await search("阻塞解除",[ppt]))[0]
            quote="等待的事件完成后，进程从阻塞态转为就绪态。"
            sid=hit["source_id"]
            assert quote in hit["body"] and hit["page"]==2
            assert (await call("get_source",source_id=sid))["body"]==hit["body"]
            gap=await call("read_pages",doc_id=pdf,start=3)
            assert gap["parts"]==[] and any("第3页" in w for w in gap["warnings"])
            results.append("PPT 原页可定位，PDF 无文字层有警告")
            first=(await call("get_knowledge_tree",course=course,doc_ids=scope,limit=2))["next_offset"]
            second=await call("get_knowledge_tree",course=course,doc_ids=scope,offset=first,limit=2)
            assert first==2 and second["total"]==4 and second["next_offset"] is None
            results.append("限定文档后按 next_offset 访问后续片段")
            opts=["运行态","就绪态","阻塞态","已终止"]
            q=dict(source_id=sid,topic="阻塞解除",stem="事件完成后、未分得处理器的进程处于哪一态？",choices=opts,
                   correct="B",quote=quote,explanation="还没有获得处理器调度，故选 B。")
            essay=dict(q,stem="从事件完成到进程开始运行有哪些条件？",kind="简答",choices=[],correct="就绪后需获得调度。",explanation="按材料先后区分两个条件。")
            variant=dict(q,stem="磁盘读完，处理器仍被另一进程占用。等待磁盘的进程现在处于哪一态？",
                         choices=["阻塞态","已终止","运行态","就绪态"],correct="D",explanation="事件完成但尚未得到处理器，故选 D。")
            async def review(q):
                assert (await call("validate_question",question=q))["structure_valid"]
                draft=await call("save_question_draft",question=q,course=course)
                checked=await call("review_question_draft",draft_id=draft["draft_id"],independent_answer=q["correct"],reason="示例用测试夹具，验证工具协议")
                assert checked["can_publish"]
                return draft["draft_id"]
            ex=await call("export_exam",course=course,doc_ids=[ppt],draft_ids=[await review(q),await review(essay)],expected_points=10)
            qid,essay_id=ex["question_ids"]
            await call("begin_question",question_id=qid)
            assert not (await call("submit_answer",question_id=qid,answer="A"))["is_correct"]
            await call("begin_question",question_id=essay_id)
            answer=await call("submit_answer",question_id=essay_id,answer="我还没想好第二个条件。")
            assert answer["requires_self_assessment"] and not answer["saved"]
            assert (await call("study_report",course=course,exam_id=ex["exam_id"]))["answered"]==1
            results.append("简答对照要点后等待自评，未提前计分")
            new=await call("create_question",draft_id=await review(variant),review_id=qid,**variant)
            doc2=(await call("read_pages",doc_id=pdf,start=1))["parts"][0]
            fronts=[dict(source_id=sid,front="回顾事件结束时的状态变化。",back="由阻塞态转为就绪态",quote=quote),
                    dict(source_id=doc2["source_id"],front="调度的英文术语是什么？",back="Scheduling",quote=doc2["body"])]
            cards=await call("export_flashcards",course=course,doc_ids=scope,cards=fronts)
            deadline=(date.today()+timedelta(days=2)).isoformat()
            plan=await call("create_review_plan",course=course,doc_ids=[ppt],exam_date=deadline,daily_minutes=30)
            marked=plan["first_day"]["tasks"][1]["task_id"]
            await call("update_task_status",plan_id=plan["plan_id"],task_id=marked)
            foreign=(await call("import_materials",course="另一科",path=str(mix)))["doc_ids"][0]
            db=folder/"study.sqlite3"
            snapshot=db.read_bytes()
            before=set((folder/"exports").iterdir())
            args=dict(course=course,exam_id=ex["exam_id"])
            original=(await call("pending_questions",**args,mode="new"))["pending"]
            todo=(await call("pending_questions",**args,mode="review"))["pending"]
            assert [x["question_id"] for x in original]==[essay_id]
            assert [x["question_id"] for x in todo]==[new["question_id"]]
            assert all(not {"answer","correct","explanation"}&x.keys() for x in original+todo)
            results.append("同一试卷续答和错题变式分开，题面不含答案")
            outstanding=await call("review_queue",**args,doc_ids=[ppt])
            assert {t["review_id"] for t in outstanding["items"]}=={t["review_id"] for t in todo}=={qid}
            entry=outstanding["items"][0]
            assert entry["exam_id"]==ex["exam_id"] and entry["pending_question_id"]==new["question_id"]
            assert not (await call("review_queue",course=course,exam_id="other"))["items"]
            assert not (await call("review_queue",**args,doc_ids=[pdf]))["items"]
            assert not (await call("pending_questions",**args,doc_ids=[pdf]))["pending"]
            results.append("待答题、变式和错题队列均按原卷与指定课件取交集")
            view=await call("get_study_plan",course=course,day=outstanding["today"],doc_ids=[ppt])
            tasks=view["days"][0]["tasks"]
            assert tasks[1]["done"] and tasks[1]["task_id"]==marked
            assert sid in tasks[0]["source_ids"] and outstanding["items"][0]["source_id"]==sid
            assert tasks[0]["review_ids"]==[qid] and tasks[0]["kind"]=="review"
            results.append("已完成项可排除，待答变式、原题和计划复测可按编号关联")
            other=await call("get_study_plan",course=course,day=outstanding["today"],doc_ids=[pdf])
            assert other["excluded_tasks"]==3 and not other["days"][0]["tasks"] and "omitted" not in other
            assert "进程.pptx" not in str(other)
            results.append("局部计划隐藏其他文件的任务和遗漏条目")
            due=await call("due_flashcards",course=course,shuffle=False,limit=1)
            assert len(due["cards"])==1 and due["total"]==2
            for idx,did in enumerate(scope):
                due=await call("due_flashcards",course=course,doc_ids=[did])
                assert due["total"]==len(due["cards"])==1
                front=due["cards"][0]
                assert not {"back","quote"}&front.keys()
                assert front["doc_id"]==did and front["source_id"]==fronts[idx]["source_id"]
                assert front["id"]==cards["card_ids"][idx]
            results.append("到期卡按文档过滤，返回准确总量和来源，不泄露背面")
            for tool in ("review_queue","pending_questions","get_study_plan","due_flashcards"):
                for bad in ([],[ppt,foreign],[ppt,"unknown"]):
                    await call(tool,error=True,course=course,doc_ids=bad)
            results.append("拒绝空范围、混入其他课程或无效文件的查询")
            assert db.read_bytes()==snapshot and before==set((folder/"exports").iterdir())
            results.append("盘点前后数据库和导出文件清单不变")
            assert not (await call("flip_flashcard",card_id=cards["card_ids"][0]))["updated"]
            assert db.read_bytes()==snapshot
            results.append("浏览背面不增加记忆次数")
            await call("exam_cram",error=True,course=course,minutes=5)
            assert before==set((folder/"exports").iterdir())
            results.append("五分钟低于冲刺工具下限，需给聊天建议")
            old=await call("get_study_plan",course=course,plan_id=plan["plan_id"])
            replan=dict(course=course,previous_plan_id=plan["plan_id"],exam_date=deadline,daily_minutes=15)
            updated=await call("create_review_plan",**replan)
            assert updated["plan_id"]!=plan["plan_id"] and updated["doc_ids"]==[ppt]
            assert updated["carried_topics"]==1 and updated["scheduled"]==1 and not updated["omitted"]
            assert updated["topics"]==updated["carried_topics"]+updated["scheduled"]+len(updated["omitted"])
            first=updated["first_day"]["tasks"]
            assert sid in first[0]["source_ids"] and sid not in first[1]["source_ids"]
            assert first[0]["review_ids"]==[qid] and first[1]["kind"]=="study"
            assert (await call("get_study_plan",course=course,plan_id=plan["plan_id"]))==old
            revised=await call("get_study_plan",course=course,plan_id=updated["plan_id"])
            assert revised["previous_plan_id"]==plan["plan_id"]
            assert all(sum(t["minutes"] for t in day["tasks"])==15 for day in revised["days"])
            assert all(not t["done"] for day in revised["days"] for t in day["tasks"])
            results.append("重排优先未读单元，保留应复测的已读错题、原计划和每日预算")
            await call("create_review_plan",error=True,**dict(replan,course="另一科"))
            await call("create_review_plan",error=True,**dict(replan,previous_plan_id="unknown"))
            again=await call("create_review_plan",**dict(replan,previous_plan_id=updated["plan_id"]))
            assert again["carried_topics"]==1 and again["doc_ids"]==[ppt]
            results.append("再次重排继承同范围进度并拒绝跨课程计划")
            mixed_plan=await call("create_review_plan",course=course,doc_ids=scope,exam_date=deadline,daily_minutes=120)
            restricted=await call("get_study_plan",course=course,doc_ids=[ppt],plan_id=mixed_plan["plan_id"])
            assert restricted["excluded_tasks"]>0 and "英文术语.pdf" not in str(restricted)
            results.append("混合多份材料的任务不冒充单份课件任务")
            answer=await call("submit_answer",question_id=new["question_id"],answer="D")
            assert answer["is_correct"] and answer["review"]["due"]>outstanding["today"]
            assert not (await call("review_queue",**args))["items"]
            assert (await call("review_queue",**args,include_future=True))["items"][0]["pending_question_id"] is None
            rush=await call("exam_cram",course=course,doc_ids=[ppt],minutes=30)
            assert all("到期错题" not in r["reason"] for r in rush["selected"])
            results.append("尚未到期的已答变式不会重复列入今日冲刺")
            (directory/"进程.pptx").write_bytes(b"")
            assert (await call("import_materials",course=course,path=str(directory/"进程.pptx")))["failed"]
            for tool in ("review_queue","pending_questions","get_study_plan","due_flashcards"):
                await call(tool,error=True,course=course,doc_ids=scope)
            assert (await call("due_flashcards",course=course))["total"]==1
            await call("create_review_plan",error=True,**replan)
            results.append("课件失效时不引用旧卡或把重排范围放大到全课程")
    return results


if __name__=="__main__":
    if not __debug__:
        sys.exit("请移除 -O 后执行验收")
    with TemporaryDirectory(prefix="sm-skill-check-") as directory:
        print(json.dumps(asyncio.run(exercise(Path(directory))),ensure_ascii=False,indent=2))
