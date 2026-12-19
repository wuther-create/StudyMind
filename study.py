"""讲义、试卷与按日复习安排。"""
from collections import defaultdict
from datetime import date,timedelta
from typing_extensions import NotRequired, TypedDict
from pydantic import RootModel, BaseModel, Field
import json
import re
import core
from core import mcp, store, material, uid
import library
import quiz
import render as html


class NotesResult(TypedDict):
    path: str
    sections: int
    sources_used: int
    sources_available: int


class ExamResult(TypedDict):
    exam: str
    answers: str
    points: int
    count: int
    exam_id: str
    question_ids: list[str]
    mode: str
    warnings: list[str]


class ExamList(TypedDict):
    exams: list[dict[str, object]]


class PlanResult(TypedDict):
    plan_id: str
    path: str
    day_count: int
    first_day: dict[str, object]
    topics: int
    scheduled: int
    omitted: list[str]
    warnings: list[str]
    doc_ids: list[str]
    previous_plan_id: str | None
    carried_topics: int


class PlanViewData(TypedDict):
    days: list[dict[str, object]]
    plan_id: NotRequired[str]
    course: NotRequired[str]
    exam_date: NotRequired[str]
    omitted: NotRequired[list[str]]
    doc_ids: NotRequired[list[str]]
    previous_plan_id: NotRequired[str | None]
    excluded_tasks: NotRequired[int]
    scope_note: NotRequired[str]


class PlanView(RootModel[PlanViewData]):
    pass


class PlanStatus(TypedDict):
    completed: int
    total: int
    path: str


class Deck(TypedDict):
    path: str
    csv: str
    card_ids: list[str]
    count: int


class CardFront(TypedDict):
    id: str
    front: str
    streak: int
    due: str
    doc_id: str | None
    source_id: str


class DueCards(TypedDict):
    cards: list[CardFront]
    total: int


class CardBack(TypedDict):
    back: str
    quote: str
    file: str
    location: str
    due: str
    streak: int
    updated: bool


class CramResult(TypedDict):
    path: str
    minutes: int
    agenda: list[dict[str, object]]
    selected: list[dict[str, object]]
    omitted: list[str]
    questions: int


class Note(BaseModel):
    source_id:str
    heading:str
    summary:str
    quote:str
    recall:str=""


@mcp.tool(annotations=core.APPEND)
def export_notes(course:str,doc_ids:list[str]|None=None,notes:list[Note]|None=None,
                 title:str="") -> NotesResult:
    """导出复习资料。省略 notes 为本地摘录，传入模型整理的 notes 时校验每条原文依据。"""
    with store() as db:
        rows=material(db,course,doc_ids)
    index={r["source_id"]:r for r in rows}
    blocks=[]
    if notes is None:
        for r in rows:
            pts=library.points(r["body"])
            blocks.append(html.block(r["chapter"],"\n".join(pts[:3]),r,"原文要点"))
    else:
        if not notes:
            raise ValueError("请提供复习要点")
        for n in notes:
            r=index.get(n.source_id)
            if not r or len(n.quote.strip())<6 or n.quote not in r["body"] or not n.summary.strip():
                raise ValueError("要点缺少正文或原文引用不在所选材料中")
            blocks.append("<article><h2>"+html.e(n.heading)+"</h2><p>"+html.e(n.summary)+
                          "</p><blockquote>"+html.e(n.quote)+"</blockquote>"+html.cite(r)+
                          ("<p><b>合上课件想一想　</b>"+html.e(n.recall)+"</p>" if n.recall else "")+"</article>")
    count=len({i.source_id for i in notes}) if notes else len(rows)
    tag="要点整理" if notes else "课件摘录"
    path=html.save(title or course,"复习笔记",f"{tag}　·　引用 {count} / {len(rows)} 个片段","".join(blocks))
    return dict(path=path,sections=len(blocks),sources_used=count,sources_available=len(rows))


def cloze(r,sentence):
    """无模型路径只用可逐字核对的课件填空。优先遮住术语或结论。"""
    sentence=sentence.strip()
    if not 10<=len(sentence)<=190 or "演讲者备注" in sentence:
        return
    spans=[]
    for m in re.finditer(r"(?:称为|转为|划分为|定义为|的是|是指|是|表示|叫作|称作|属于|包含|等于|指的是|选择|破坏|转入|用于|意味着|需要|等待)([一-鿿A-Za-z0-9/]{2,14})(?=[，。；、：,;.\s]|$)",sentence):
        spans.append(m.span(1))
    for m in re.finditer(r"(?:^|[，,；。])([一-鿿A-Za-z0-9/]{2,9})(?=是|表示|指的是|称为|意味着|用于)",sentence):
        spans.append(m.span(1))
    for m in re.finditer(r"(?:^|[，,；。、：])([一-鿿]{2,8})(?=、|[，。；]|$)",sentence):
        if m.start(1)>0:
            spans.append(m.span(1))
    for m in re.finditer(r"\b[A-Za-z][A-Za-z0-9/]{2,}\b",sentence):
        spans.append(m.span())
    for a,b in spans:
        word=sentence[a:b]
        if word.startswith(("但","在","若","如果","当","它","并","而")) or word.endswith(("时","的","完成时")):
            continue
        if word.endswith("淘汰") and len(word)>4:
            b-=2
            word=sentence[a:b]
        if len(sentence)-len(word)>=7 and sentence.count(word)==1:
            return quiz.Question(source_id=r["source_id"],topic=r["chapter"],
                stem="按课件原文补全句子。\n"+sentence[:a]+"________"+sentence[b:],
                correct=word,kind="填空",quote=sentence,explanation="将该词组代回原句，核对整句的含义。")
    return None


def auto_questions(rows,count):
    by_doc=defaultdict(list)
    for r in rows:
        by_doc[r["doc_id"]].append(r)
    ordered=[group[i] for i in range(max(map(len,by_doc.values()))) for group in by_doc.values() if i<len(group)]
    seen=set()
    out=[]
    for n in range(4):
        for r in ordered:
            pts=library.points(r["body"])
            if n>=len(pts) or pts[n] in seen:
                continue
            q=cloze(r,pts[n])
            if q:
                seen.add(pts[n])
                out.append(q)
                if len(out)>=count:
                    return out
    return out


def papers(title,course,exam_id,questions,rows):
    quiz_blocks=[]
    solutions=[]
    total=sum(q.points for q in questions)
    for i,(q,r) in enumerate(zip(questions,rows),1):
        opts="".join("<div>"+a+".　"+html.e(x)+"</div>" for a,x in zip("ABCD",q.choices))
        lines=4 if q.kind in ("简答","综合") else 1
        quiz_blocks.append(f'<article><label>{i:02d}　{q.kind}　·　{q.points} 分</label><h2>'+
                       html.e(q.stem)+"</h2>"+opts+'<div class="line"></div>'*lines+"</article>")
        solutions.append(html.block(f"{i:02d}　{q.correct}",q.explanation+"\n原文　"+q.quote,r,q.topic))
    desc=f"{course}　·　共 {len(questions)} 题　·　{total} 分　·　编号 {exam_id}"
    return {"exam":html.save(title,"模拟试卷",desc,"".join(quiz_blocks)),
            "answers":html.save(title,"参考答案",desc,"".join(solutions)),"points":total}


@mcp.tool(annotations=core.UPDATE)
def export_exam(course:str,title:str="",doc_ids:list[str]|None=None,
                questions:list[quiz.Question]|None=None,count:int=10,
                expected_points:int|None=None,draft_ids:list[str]|None=None) -> ExamResult:
    """优先传已复核 draft_ids；兼容 questions 直接组卷。两者都省略时按原句自动生成填空。"""
    if not 1<=count<=200:
        raise ValueError("自动题数应为 1–200")
    eid=uid()
    title=title.strip() or course+" · 课件自测"
    auto=questions is None and draft_ids is None
    with store(True) as db:
        rows=material(db,course,doc_ids)
        allowed={r["source_id"] for r in rows}
        if draft_ids is not None:
            if questions is not None or not draft_ids: raise ValueError("请单独提供非空的已核对草稿")
            questions=quiz.reviewed(db,draft_ids,course)
            db.executemany("UPDATE drafts SET state='已发布' WHERE id=?",[(x,) for x in draft_ids])
        if auto:
            questions=auto_questions(rows,count)
        if not questions or len(questions)>200:
            raise ValueError("需要 1–200 道题。若自动出题依据不足，请根据原文提供题目列表")
        if len({quiz.literal(q.stem) for q in questions})<len(questions):
            raise ValueError("试卷中题干重复")
        if expected_points is not None and sum(q.points for q in questions)!=expected_points:
            raise ValueError("试卷分值总和与要求不一致")
        refs=[]
        for q in questions:
            if q.source_id not in allowed:
                raise ValueError("试题来源超出指定文档范围")
            refs.append(quiz.validate(db,q,course))
        db.execute("INSERT INTO exams VALUES(?,?,?,?)",(eid,course,title,core.today().isoformat()))
        ids=[quiz.insert(db,q,eid) for q in questions]
        files=papers(title,course,eid,questions,refs)
    return {**files,"count":len(ids),"exam_id":eid,"question_ids":ids,
            "mode":"原文填空" if auto else ("复解一致" if draft_ids else "自定义试题"),
            "warnings":(["可用原句不足，已减少题数"] if len(ids)<count else []) if auto else
                       ([] if draft_ids else ["直接传题未进行独立复核，请核对标准答案"])}


@mcp.tool(annotations=core.READ)
def list_exams(course:str) -> ExamList:
    """查找试卷编号、题量、完成情况。"""
    with store() as db:
        rows=db.execute("""SELECT e.exam_id,e.title,e.created,count(*) AS total,
           count(q.answer) AS answered,sum(i.points) AS points,sum(1-s.active) AS retired
           FROM exams e JOIN items i USING(exam_id) JOIN questions q USING(question_id)
           JOIN sources s USING(source_id) WHERE e.course=? GROUP BY e.exam_id ORDER BY e.rowid DESC""",(course,))
        return {"exams":[dict(r) for r in rows]}


def _plan_file(course,deadline,days,omitted=None):
    body=[]
    for day in days:
        body.append(html.block(day["date"]+"　"+day["focus"],
            "\n".join(f"{'已完成' if t['done'] else '□'}　{t['minutes']} 分钟　{t['task']}" for t in day["tasks"]),
            kicker=f"{sum(t['minutes'] for t in day['tasks'])} 分钟"))
    if omitted:
        body.append(html.block(f"未排入精读的内容（{len(omitted)} 项）",
                   "\n".join(omitted),"","当前时长不足，优先保留到期错题和指定重点"))
    return html.save(course,"复习计划","考试日期 "+deadline+"　·　先处理到期错题，再安排剩余内容","".join(body))


def _previous_progress(db, course, previous_id, doc_ids):
    """按稳定片段 ID 继承已完成的精读。旧计划只读，未变更的范围自动沿用。"""
    if not previous_id:
        return doc_ids,set()
    old=db.execute("""SELECT p.days,c.doc_ids,c.studied_ids FROM plans p
                   LEFT JOIN plan_context c USING(plan_id)
                   WHERE p.plan_id=? AND p.course=?""",(previous_id,course)).fetchone()
    if not old:
        raise ValueError("原计划不存在或不属于当前课程")
    if doc_ids is None:
        if not old["doc_ids"]:
            raise ValueError("旧版计划没有保存完整课件范围，重排时请显式传入 doc_ids")
        doc_ids=json.loads(old["doc_ids"])
    studied=set(json.loads(old["studied_ids"] or "[]"))
    for day in json.loads(old["days"]):
        for task in day["tasks"]:
            # V2.1 只有任务名称，不能把完成回忆或自测当成已精读。
            is_study=task.get("kind")=="study" if "kind" in task else task["task"].startswith(
                ("精读并整理关键概念","速查一个定义与原句"))
            if task["done"] and is_study:
                studied.update(task["source_ids"])
    return doc_ids,studied


@mcp.tool(annotations=core.APPEND)
def create_review_plan(course:str,exam_date:str,daily_minutes:int=60,
                       doc_ids:list[str]|None=None,focus:list[str]|None=None,
                       previous_plan_id:str="") -> PlanResult:
    """生成今日至考前一天的新计划。传 previous_plan_id 重排，沿用已读进度和课件范围，保留旧计划。"""
    start=core.today()
    deadline=date.fromisoformat(exam_date)
    length=(deadline-start).days
    if not 1<=length<=366 or not 10<=daily_minutes<=720:
        raise ValueError("考试须在未来 1–366 天内，每天 10–720 分钟")
    with store(True) as db:
        doc_ids,studied=_previous_progress(db,course,previous_plan_id,doc_ids)
        rows=material(db,course,doc_ids)
        documents=sorted({r["doc_id"] for r in rows if r["doc_id"]})
        studied.intersection_update(r["source_id"] for r in rows)
        scores=defaultdict(int)
        due=defaultdict(list)
        for q in db.execute("""SELECT q.source_id,r.due,r.root_id FROM questions q JOIN reviews r ON r.root_id=q.question_id
                JOIN sources s USING(source_id) WHERE s.active=1 AND s.course=?""",(course,)):
            sid=q["source_id"]
            scores[sid]+=1
            if q["due"]:
                due[sid].append((q["due"],q["root_id"]))
        groups={}
        section_sizes=defaultdict(int)
        for r in rows:
            # 长章节每三个片段作为一个学习单元，避免把整本教材塞进一次任务。
            key=(r["doc_id"],r["chapter"])
            k=(*key,section_sizes[key]//3)
            section_sizes[key]+=1
            g=groups.setdefault(k,dict(label=r["file"]+" / "+r["chapter"],score=0,due=[],pages=[],ids=[]))
            sid=r["source_id"]
            g["pages"].append(r["page"])
            g["ids"].append(sid)
            g["score"]+=scores[sid]
            if json.loads(r["emphasis_json"]) or re.search("重点|必考|务必|难点",r["body"]):
                g["score"]+=2
            g["due"].extend(due.get(sid,()))
            if any(x.strip() and x in r["chapter"]+" "+r["body"] for x in (focus or [])):
                g["score"]+=100
        for g in groups.values():
            g["studied"]=set(g["ids"])<=studied
            g["first_due"]=min((d for d,_ in g["due"]),default=None)
            g["label"]+=f"（第 {min(g['pages'])}–{max(g['pages'])} 页或节）"
        topics=sorted(groups.values(),key=lambda g:(g["first_due"] or "9999-12-31",-g["score"]))
        # 已读内容仍参加到期复测。主时段先分给尚未完成的单元。
        unread=[g for g in topics if not g["studied"]]
        days=[]
        left=list(unread)
        reviewed=set()
        for i in range(length):
            day=(start+timedelta(days=i)).isoformat()
            check=max(3,daily_minutes//4)
            recall=max(2,daily_minutes//5)
            main=daily_minutes-check-recall
            capacity=max(1,min(main//10,check//3))
            ready=[g for g in topics if g["ids"][0] not in reviewed and g["first_due"] and g["first_due"]<=day]
            ready_ids={g["ids"][0] for g in ready}
            left.sort(key=lambda g:(g["ids"][0] not in ready_ids,-g["score"]))
            new=bool(left)
            selected=left[:capacity] if new else [topics[i%len(topics)]]
            del left[:capacity]
            review=ready[:max(1,recall//3)] or selected[:1]
            reviewed.update(g["ids"][0] for g in review if g["ids"][0] in ready_ids)
            def task(kind,text,minutes,gs):
                links=[rid for g in gs for d,rid in g["due"] if d<=day] if kind=="review" else []
                return dict(task_id=uid(),kind=kind,task=text+"　"+"；".join(g["label"] for g in gs),
                     source_ids=[sid for g in gs for sid in g["ids"]],review_ids=links,minutes=minutes,done=False)
            tasks=[task("review" if ready else "recall","到期错题换情境复测" if ready else "闭卷回忆",recall,review),
                   task("study" if new else "consolidate",
                        ("速查一个定义与原句" if main<10 else "精读并整理关键概念") if new else "复述并核对原文",main,selected),
                   task("practice","做综合自测并订正" if i==length-1 else "自测并记录错因",check,selected)]
            days.append(dict(date=day,focus="到期错题优先" if ready else ("考前自测" if i==length-1 else "知识梳理"),tasks=tasks))
        pid=uid()
        omitted=[g["label"] for g in left]
        db.execute("INSERT INTO plans VALUES(?,?,?,?)",(pid,course,exam_date,json.dumps(days,ensure_ascii=False)))
        db.execute("INSERT INTO plan_scope VALUES(?,?)",(pid,json.dumps(omitted,ensure_ascii=False)))
        db.execute("INSERT INTO plan_context VALUES(?,?,?,?)",
                   (pid,json.dumps(documents),json.dumps(sorted(studied)),previous_plan_id or None))
        path=_plan_file(course,exam_date,days,omitted)
    return dict(plan_id=pid,path=path,day_count=length,first_day=days[0],topics=len(topics),
                scheduled=len(unread)-len(omitted),omitted=omitted,doc_ids=documents,
                previous_plan_id=previous_plan_id or None,carried_topics=len(topics)-len(unread),
                warnings=[f"时间不足，{len(omitted)} 项未排入主学习时段，详见清单"] if omitted else [])


@mcp.tool(annotations=core.READ)
def get_study_plan(course:str,plan_id:str="",day:str="",doc_ids:list[str]|None=None) -> PlanView:
    """读取指定或最新计划。day 为 YYYY-MM-DD。限定课件时只显示来源完全在范围内且仍有效的任务。"""
    with store() as db:
        if doc_ids is not None:
            where,args=core.activity_scope(db,course,doc_ids)
        row=db.execute("""SELECT * FROM plans WHERE course=? AND (plan_id=? OR ?='')
                       ORDER BY rowid DESC LIMIT 1""",(course,plan_id,plan_id)).fetchone()
        if not row:
            return {"days":[]}
        rest=db.execute("SELECT omitted FROM plan_scope WHERE plan_id=?",(row["plan_id"],)).fetchone()
        days=[d for d in json.loads(row["days"]) if not day or d["date"]==day]
        result={**dict(row),"omitted":json.loads(rest[0]) if rest else [],"days":days}
        # 只读访问旧版数据库时不触发建表。
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_context'").fetchone():
            ctx=db.execute("SELECT * FROM plan_context WHERE plan_id=?",(row["plan_id"],)).fetchone()
            if ctx:
                result.update(doc_ids=json.loads(ctx["doc_ids"]),previous_plan_id=ctx["previous_id"])
        if doc_ids is not None:
            allowed={r[0] for r in db.execute(
                "SELECT s.source_id FROM sources s JOIN parts p USING(source_id)"+where,args)}
            removed=0
            for d in days:
                tasks=d["tasks"]
                d["tasks"]=[t for t in tasks if t["source_ids"] and set(t["source_ids"])<=allowed]
                if len(d["tasks"])!=len(tasks):
                    removed+=len(tasks)-len(d["tasks"])
                    d["focus"]="限定课件内的任务"
            result["excluded_tasks"]=removed
            if not result.get("doc_ids") or not set(result["doc_ids"])<=set(doc_ids):
                result.pop("omitted")
                result["scope_note"]="仅显示所选文档中的完整任务，已隐藏原计划的全范围遗漏清单。"
                if "doc_ids" in result:
                    result["doc_ids"]=sorted(set(result["doc_ids"]) & set(doc_ids))
        return result


@mcp.tool(annotations=core.UPDATE)
def update_task_status(plan_id:str,task_id:str,done:bool=True) -> PlanStatus:
    """仅当用户报告完成或要求取消完成时调用。输出新计划快照。"""
    with store(True) as db:
        r=db.execute("SELECT * FROM plans WHERE plan_id=?",(plan_id,)).fetchone()
        if not r:
            raise ValueError("计划不存在")
        days=json.loads(r["days"])
        tasks=[t for d in days for t in d["tasks"]]
        t=next((x for x in tasks if x["task_id"]==task_id),None)
        if not t:
            raise ValueError("任务不属于此计划")
        t["done"]=done
        db.execute("UPDATE plans SET days=? WHERE plan_id=?",(json.dumps(days,ensure_ascii=False),plan_id))
        rest=db.execute("SELECT omitted FROM plan_scope WHERE plan_id=?",(plan_id,)).fetchone()
        return dict(completed=sum(t["done"] for t in tasks),total=len(tasks),
                    path=_plan_file(r["course"],r["exam_date"],days,json.loads(rest[0]) if rest else []))


class Flashcard(BaseModel):
    source_id:str
    front:str
    back:str
    quote:str


@mcp.tool(annotations=core.APPEND)
def export_flashcards(course:str,doc_ids:list[str]|None=None,cards:list[Flashcard]|None=None,
                      count:int=20) -> Deck:
    """生成本地翻面卡片、UTF-8 CSV，加入间隔复习。可传入基于原文的自定义问答卡。"""
    import csv
    if not 1<=count<=200: raise ValueError("count 范围 1–200")
    def safe(s):
        return "'"+s if s.lstrip().startswith(("=","+","-","@")) else s
    with store(True) as db:
        rows=material(db,course,doc_ids)
        index={r["source_id"]:r for r in rows}
        if cards is None:
            cards=[Flashcard(source_id=q.source_id,front=q.stem,back=q.correct,quote=q.quote)
                   for q in auto_questions(rows,count)]
            if not cards:
                cards=[Flashcard(source_id=r["source_id"],front=f"回忆「{r['chapter']}」的要点",
                           back=pt,quote=pt) for r in rows for pt in library.points(r["body"])[:1] if len(pt)>=6][:count]
        if not cards or len(cards)>200: raise ValueError("需要 1–200 张有依据的卡片")
        records={}
        for c in cards:
            r=index.get(c.source_id)
            if (not r or not c.front.strip() or not c.back.strip() or len(c.quote.strip())<6
                    or c.quote not in r["body"]):
                raise ValueError("请核对卡片正反面和原句出处")
            cid=library.digest(json.dumps([c.source_id,c.front,c.back,c.quote],ensure_ascii=False))
            db.execute("INSERT OR IGNORE INTO cards VALUES(?,?,?,?,?,0,?,NULL)",
                (cid,c.source_id,c.front,c.back,c.quote,core.today().isoformat()))
            records[cid]=(c,r)
        content=""
        for i,(cid,(c,r)) in enumerate(records.items(),1):
            content+=("<article><label>"+str(i)+" / "+str(len(records))+"</label><h2>"+html.e(c.front)+
              "</h2><details><summary>翻看答案与出处</summary><p>"+html.e(c.back)+"</p><blockquote>"+
              html.e(c.quote)+"</blockquote>"+html.cite(r)+"</details></article>")
        path=html.save(course,"记忆卡片","先回忆，再点开答案。网页仅供阅读，掌握情况在对话中记录。",content)
        path_csv=core.EXPORT/("记忆卡片-"+uid()[:8]+".csv")
        with path_csv.open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["正面","背面","原句","文件","位置","卡片编号"])
            for cid,(c,r) in records.items():
                writer.writerow([safe(s) for s in [c.front,c.back,c.quote,r["file"],r["location"],cid]])
        return dict(path=path,csv=str(path_csv),card_ids=list(records),count=len(records))


@mcp.tool(annotations=core.READ)
def due_flashcards(course:str,limit:int=10,shuffle:bool=True,
                   doc_ids:list[str]|None=None) -> DueCards:
    """按课程和可选 doc_ids 抽取今天到期的卡片。返回总量、正面和来源编号，隐藏答案。"""
    if not 1<=limit<=100: raise ValueError("limit 范围 1–100")
    with store() as db:
        where,args=core.activity_scope(db,course,doc_ids)
        sql="""SELECT c.id,c.front,c.streak,c.due,c.source_id,p.doc_id,count(*) OVER() AS total
               FROM cards c JOIN sources s USING(source_id) LEFT JOIN parts p USING(source_id)
               """+where+" AND c.due<=? ORDER BY "
        sql+=("random()" if shuffle else "c.due,c.rowid")+" LIMIT ?"
        rows=[dict(r) for r in db.execute(sql,(*args,core.today().isoformat(),limit))]
        total=rows[0]["total"] if rows else 0
        for card in rows:
            del card["total"]
        return {"cards":rows,"total":total}


@mcp.tool(annotations=core.UPDATE)
def flip_flashcard(card_id:str,remembered:bool|None=None) -> CardBack:
    """不传 remembered 仅翻面。学生明确反馈后记录，间隔 1/3/7/14/30 天，不记得则当天重练。"""
    from datetime import datetime,timezone
    with store(remembered is not None) as db:
        r=db.execute("""SELECT c.*,s.location,s.file FROM cards c JOIN sources s USING(source_id)
                         WHERE c.id=? AND s.active=1""",(card_id,)).fetchone()
        if not r: raise ValueError("卡片不存在或原文已更新")
        streak,due=r["streak"],r["due"]
        updated=False
        if remembered is not None and due<=core.today().isoformat():
            streak=streak+1 if remembered else 0
            due=(core.today()+timedelta(days=[0,1,3,7,14,30][min(streak,5)])).isoformat()
            db.execute("UPDATE cards SET streak=?,due=?,last_rated=? WHERE id=?",
                       (streak,due,datetime.now(timezone.utc).isoformat(),card_id))
            updated=True
        return dict(back=r["back"],quote=r["quote"],file=r["file"],location=r["location"],
                    due=due,streak=streak,updated=updated)


@mcp.tool(annotations=core.APPEND)
def exam_cram(course:str,minutes:int,doc_ids:list[str]|None=None,focus:list[str]|None=None) -> CramResult:
    """考前限时冲刺。按错题、指定范围和强调信号选段，列出未排入项，随附原句回忆练习。"""
    if not 10<=minutes<=720: raise ValueError("冲刺时长为 10–720 分钟")
    with store() as db:
        rows=material(db,course,doc_ids)
        errors={r[0] for r in db.execute("""SELECT q.source_id FROM reviews v JOIN questions q
                  ON q.question_id=v.root_id JOIN sources s USING(source_id)
                  WHERE s.course=? AND s.active=1 AND v.due<=?""",(course,core.today().isoformat()))}
    buckets={}
    for r in rows:
        flags=core.cues(r)
        reasons=[]
        score=0
        if r["source_id"] in errors: reasons.append("到期错题"); score+=100
        if any(x.strip() and x in r["chapter"]+r["body"] for x in (focus or [])):
            reasons.append("指定重点"); score+=80
        if any(x["kind"]=="课件明确标记" for x in flags):
            reasons.append("原文字样提示"); score+=40
        if any(x["kind"]=="版式线索" for x in flags):
            reasons.append("版式提示"); score+=5
        if flags: score+=1
        key=library.norm(r["body"])
        if key not in buckets or buckets[key][0]<score:
            buckets[key]=(score,r," / ".join(reasons) or "章节要点")
    ranked=sorted(buckets.values(),key=lambda x:-x[0])
    times=[max(1,minutes//10),0,max(2,minutes//4),max(1,minutes//10)]
    times[1]=minutes-sum(times)
    selected=ranked[:max(1,times[1]//8)]
    omitted=[r["file"]+" · "+r["chapter"]+" · "+r["location"] for _,r,_ in ranked[len(selected):]]
    phases=["查看范围和历史错题","限时精读与回忆","闭卷自测","订正并复述"]
    agenda=[dict(activity=x,minutes=y) for x,y in zip(phases,times)]
    content=html.block("剩余时间怎么用","\n".join(f"{x} 分钟　{y}" for x,y in zip(times,phases)))
    for _,r,why in selected:
        content+=html.block(r["chapter"],"\n".join(library.points(r["body"])[:2]),r,why)
    practice=auto_questions([r for _,r,_ in selected],max(1,times[2]//3))
    for i,q in enumerate(practice,1):
        content+="<article><label>自测 "+str(i)+"</label><h2>"+html.e(q.stem)+"</h2><details><summary>查看答案</summary>"+html.e(q.correct)+"</details></article>"
    if not practice:
        content+=html.block("闭卷复述","请合上资料，复述刚才的要点，再用原句检查遗漏。")
    if omitted:
        content+=html.block(f"未排入的 {len(omitted)} 项","\n".join(omitted))
    path=html.save(course,"考前冲刺",f"{minutes} 分钟 · 按原文去重 · 复习优先级不代表考试范围",content)
    return dict(path=path,minutes=minutes,agenda=agenda,selected=[dict(source_id=r["source_id"],
               reason=why,chapter=r["chapter"]) for _,r,why in selected],omitted=omitted,questions=len(practice))
