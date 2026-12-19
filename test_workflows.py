"""十一种 Skill 场景的 MCP 合同测试。只在临时副本操作，不调用在线模型。"""
import asyncio
import csv
from datetime import date,timedelta
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from check_demo import client,HERE,ITEM,VARIANT
import fixtures
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt

async def exercise(tmp):
    result={}
    touched=set()
    def scenario(name):
        nonlocal skill
        skill=name
        result.setdefault(skill,[])
        content=(HERE/".agents"/"skills"/name/"SKILL.md").read_text(encoding="utf8")
        assert f"name: {name}\n" in content and "description:" in content
    async def call(tool,fail=False,**args):
        touched.add(tool)
        if tool not in result[skill]:
            result[skill].append(tool)
        return await invoke(tool,fail,**args)
    skill=""
    scenario("course-organizer")
    fixtures.build(tmp/"材料")
    ppt=tmp/"材料"/"进程.pptx"
    doc=Presentation(ppt)
    run=doc.slides[1].placeholders[1].text_frame.paragraphs[0].runs[0]
    run.font.size=Pt(30)
    run.font.bold=True
    run.font.color.rgb=RGBColor(220,35,17)
    doc.save(ppt)
    folder=tmp/"其他学科"
    folder.mkdir()
    for name,body in [
        ("会计","应收账款是赊销后尚未收回的货款。"),
        ("生态学","蒸腾作用指水分以水蒸气形式从植物体内散失。"),
        ("经济学","边际成本是每增加一个单位产量带来的成本增量。"),
        ("统计学","中位数是排序后位于中央位置的数值。"),
        ("信号处理","脉冲编码调制（PCM）需要对信号进行采样、量化和编码。")]:
        (folder/(name+".md")).write_text("## "+name+"\n"+body,encoding="utf-8")
    course="操作系统"
    async with client(tmp) as invoke:
        await call("scan_folder",path=str(ppt.parent))
        assert (await call("list_courses"))["courses"]==[]
        ref=await call("import_materials",course="跨学科",path=str(folder))
        r=await call("import_materials",course="备注测试",path=str(ppt.parent),include_notes=True)
        assert len(r["failed"])==1
        d=await call("list_documents",course="备注测试")
        assert len(d["documents"])==3
        analysis=await call("analyze_materials",course="备注测试")
        marks=[m for s in analysis["parts"] for m in s["signals"]]
        assert any("演讲者备注"==m["kind"] for m in marks)
        assert any(m["kind"]=="版式线索" and len(m["signals"])>=3 for m in marks)
        compare=await call("compare_documents",course="备注测试",doc_ids=r["doc_ids"])
        assert len(compare["chapters"])==3
        meta=await call("sync_course",course=course)
        assert len(meta["documents"])==3
        syllabus=tmp/"考纲.md"
        syllabus.write_text("# 考试要求\n一、解释阻塞解除。\n二、给出银行家算法的完整运算步骤。",encoding="utf8")
        outline_id=(await call("import_materials",course="备注测试",path=str(syllabus)))["doc_ids"][0]

        scenario("syllabus-audit")
        files={x["name"]:x for x in (await call("list_documents",course="备注测试"))["documents"]}
        chosen=[files["进程.pptx"]["doc_id"],files["英文术语.pdf"]["doc_id"]]
        assert outline_id not in chosen
        assert "银行家算法" in (await call("read_pages",doc_id=outline_id))["parts"][0]["body"]
        limited=dict(course="备注测试",doc_ids=chosen)
        assert not (await call("search_notes",query="银行家算法",**limited))["hits"]
        found=(await call("search_notes",query="阻塞解除",**limited))["hits"][0]
        source=await call("get_source",source_id=found["source_id"])
        assert source["doc_id"]==chosen[0] and source["page"]==2 and "等待的事件完成" in source["body"]
        gap=await call("read_pages",doc_id=chosen[1],start=3)
        assert not gap["parts"] and any("第3页" in w for w in gap["warnings"])

        scenario("course-qa")
        params=dict(course="跨学科")
        terms=[("赊销的货款","会计"),("植物水分散失","生态学"),("增加一个单位产量","经济学"),("排序中央位置","统计学"),("PCM","信号处理")]
        hits=[]
        for question,target in terms:
            answers=(await call("search_notes",query=question,**params))["hits"]
            hits.append(bool(answers and answers[0]["chapter"]==target))
        assert all(hits),hits
        await call("set_course_terms",term="一半线",expansions=["中位数"],**params)
        assert (await call("search_notes",query="一半线",**params))["hits"][0]["chapter"]=="统计学"
        assert not (await call("search_notes",query="一半线",course=course))["hits"]
        assert (await call("search_notes",course=course,query="量子纠缠"))["hits"]==[]
        answer=await call("search_notes",course=course,query="读盘结束后能直接跑吗")
        found=answer["hits"][0]
        sid=found["source_id"]
        assert found["chapter"]=="阻塞解除" and ITEM["quote"] in found["body"]

        scenario("exam-preparation")
        outline=await call("get_knowledge_tree",course=course)
        assert outline["total"]==10
        n=dict(source_id=sid,heading="进程状态",summary="事件结束不代表获得调度。",quote=ITEM["quote"])
        note=await call("export_notes",course=course,notes=[n])
        assert "进程管理" in Path(note["path"]).read_text(encoding="utf-8")
        await call("export_notes",True,course=course,notes=[dict(n,quote="引文不在课件之内")])

        scenario("mock-exam")
        q=dict(ITEM,source_id=sid)
        assert (await call("validate_question",question=q))["needs_second_solution"]
        draft=await call("save_question_draft",course=course,question=q)
        assert not {"correct","explanation","answer"}&draft.keys()
        blind=await call("review_question_draft",draft_id=draft["draft_id"])
        assert "correct" not in blind and "explanation" not in blind and blind["stem"]==ITEM["stem"]
        blocked=await call("review_question_draft",draft_id=draft["draft_id"],independent_answer="A",reason="误以为直接进入运行态")
        assert not blocked["can_publish"]
        await call("export_exam",True,course=course,draft_ids=[draft["draft_id"]])
        assert not (await call("list_exams",course=course))["exams"]
        d=await call("save_question_draft",course=course,question=q)
        ok=await call("review_question_draft",draft_id=d["draft_id"],independent_answer="B",reason="需等处理器调度")
        assert ok["can_publish"]
        exam=await call("export_exam",course=course,draft_ids=[d["draft_id"]],expected_points=5)
        await call("export_exam",True,course=course,draft_ids=[d["draft_id"]])
        qid=exam["question_ids"][0]
        assert "correct" not in (await call("begin_question",question_id=qid))
        await call("submit_answer",question_id=qid,answer="A")
        assert (await call("get_question_history",course=course))["history"][0]["elapsed"] is not None
        h=dict(q,kind="简答",stem="解释阻塞解除后的变化。",choices=[],correct="先进入就绪态")
        essay=await call("export_exam",course=course,questions=[h])
        eqid=essay["question_ids"][0]
        assert not (await call("submit_answer",question_id=eqid,answer="先进入就绪态"))["saved"]
        await call("record_reflection",question_id=eqid,answer="先进入就绪态",passed=True)

        scenario("error-training")
        err=await call("diagnose_error",question_id=qid)
        assert err["confirmed"] is None and err["consecutive_errors"]==1
        err=await call("diagnose_error",question_id=qid,confirmed_cause="把事件完成当成了调度")
        assert err["confirmed"]
        assert (await call("review_queue",course=course))["items"][0]["review_id"]==qid
        assert (await call("export_wrong_book",course=course))["count"]==1
        v=dict(VARIANT,source_id=sid)
        dr=(await call("save_question_draft",course=course,question=v))["draft_id"]
        await call("review_question_draft",draft_id=dr,independent_answer="D",reason="事件完成但没有获得处理器")
        new=await call("create_question",draft_id=dr,review_id=qid,**v)
        assert (await call("pending_questions",course=course,mode="review"))["pending"]==[new]
        assert (await call("study_report",course=course))["self_assessed"]==1

        scenario("review-planner")
        plan=await call("create_review_plan",course=course,exam_date=str(date.today()+timedelta(days=1)),daily_minutes=10)
        assert plan["scheduled"]==1 and len(plan["omitted"])==9
        tasks=plan["first_day"]["tasks"]
        assert sum(t["minutes"] for t in tasks)==10 and sid in tasks[0]["source_ids"]
        up=await call("update_task_status",plan_id=plan["plan_id"],task_id=tasks[0]["task_id"])
        assert "未排入" in Path(up["path"]).read_text(encoding="utf8")
        assert (await call("get_study_plan",course=course))["days"][0]["tasks"][0]["done"]

        scenario("study-tutor")
        page=await call("read_pages",doc_id=found["doc_id"],start=found["page"])
        assert page["parts"][0]["body"]==(await call("get_source",source_id=sid))["body"]
        assert (await call("get_question_history",course=course,topic="阻塞解除"))["history"]
        assert (await call("study_report",course=course))["answered"]==2

        scenario("flashcard-generator")
        cards=[dict(source_id=sid,front="等待的事件完成后进入哪一态？",back="就绪态",quote=ITEM["quote"])]
        deck=await call("export_flashcards",course=course,cards=cards)
        assert "<details>" in Path(deck["path"]).read_text(encoding="utf8")
        with open(deck["csv"],encoding="utf-8-sig",newline="") as f:
            assert list(csv.reader(f))[1][1]=="就绪态"
        cid=deck["card_ids"][0]
        assert "back" not in (await call("due_flashcards",course=course))["cards"][0]

        scenario("daily-review")
        stamp=(tmp/"study.sqlite3").read_bytes()
        selected=dict(course=course,doc_ids=[found["doc_id"]])
        queue=await call("review_queue",**selected)
        waiting=(await call("pending_questions",mode="review",**selected))["pending"]
        assert queue["items"][0]["pending_question_id"]==waiting[0]["question_id"]==new["question_id"]
        today=await call("get_study_plan",day=queue["today"],**selected)
        assert today["days"][0]["tasks"][0]["review_ids"]==[qid]
        assert today["days"][0]["tasks"][0]["done"]
        due=await call("due_flashcards",shuffle=False,**selected)
        assert due["total"]==1 and due["cards"][0]["id"]==cid
        assert (tmp/"study.sqlite3").read_bytes()==stamp

        scenario("flashcard-generator")
        assert not (await call("flip_flashcard",card_id=cid))["updated"]
        assert (await call("flip_flashcard",card_id=cid,remembered=False))["streak"]==0
        assert (await call("flip_flashcard",card_id=cid,remembered=True))["streak"]==1
        assert not (await call("flip_flashcard",card_id=cid,remembered=True))["updated"]
        assert not (await call("due_flashcards",course=course))["cards"]

        scenario("exam-cram")
        cram=await call("exam_cram",course=course,minutes=20)
        assert sum(x["minutes"] for x in cram["agenda"])==20 and cram["omitted"]
        assert cram["selected"][0]["source_id"]==sid and Path(cram["path"]).exists()
    async with client(tmp) as invoke:
        assert not (await invoke("due_flashcards",course=course))["cards"]
        assert (await invoke("diagnose_error",question_id=qid))["confirmed"]=="把事件完成当成了调度"
        assert (await invoke("get_study_plan",course=course))["days"][0]["tasks"][0]["done"]
        f=tmp/"materials"/course/"01-进程管理.md"
        backup=f.read_bytes()
        f.write_text("",encoding="utf-8")
        assert (await invoke("import_materials",path=str(f),course=course))["failed"]
        await invoke("flip_flashcard",True,card_id=cid)
        await invoke("get_source",True,source_id=sid)
        f.write_bytes(backup)
        await invoke("import_materials",path=str(f),course=course)
        assert (await invoke("flip_flashcard",card_id=cid))["streak"]==1
        assert len((await invoke("pending_questions",course=course,mode="review"))["pending"])==1
    assert len(touched)==35 and len(result)==11,(len(touched),len(result))
    return {"workflows":result,"tools_called":len(touched),"subject_top1":sum(hits),
            "tests":"11 个 Skill 的 MCP 合同与模拟交互，不包含生成模型的自动路由或内容质量评分。"}

if __name__=="__main__":
    if not __debug__: raise RuntimeError("请移除 -O 参数")
    with TemporaryDirectory(prefix="sm21-") as folder:
        base=Path(folder)
        for path in ("server.py","core.py","library.py","quiz.py","study.py","render.py"):
            shutil.copyfile(HERE/path,base/path)
        shutil.copytree(HERE/"materials",base/"materials")
        print(json.dumps(asyncio.run(exercise(base)),ensure_ascii=False,indent=2))
