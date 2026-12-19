"""基于原文的自测和试卷，保留首答、变式以及复习状态。"""
from datetime import timedelta,datetime,timezone
import json
import re
import unicodedata
from typing import Literal
from typing_extensions import NotRequired, TypedDict
from pydantic import RootModel, BaseModel, Field
import core
from core import mcp,store,current,uid,material
import library
import render as html

class QuestionCard(TypedDict):
    question_id: str
    stem: str
    choices: dict[str, str]
    kind: str
    points: int
    exam_id: str | None
    review_id: str | None


class Pending(TypedDict):
    pending: list[QuestionCard]


class GradeResultData(TypedDict):
    correct: str
    quote: str
    explanation: str
    file: str
    location: str
    saved: bool
    requires_self_assessment: NotRequired[bool]
    is_correct: NotRequired[bool]
    self_assessed: NotRequired[bool]
    already_recorded: NotRequired[bool]
    review: NotRequired[dict[str, object] | None]


class GradeResult(RootModel[GradeResultData]):
    pass


class ReviewItem(TypedDict):
    review_id: str
    due: str
    streak: int
    topic: str
    source_id: str
    doc_id: str | None
    stem: str
    exam_id: str | None
    pending_question_id: str | None


class ReviewQueue(TypedDict):
    today: str
    items: list[ReviewItem]


class StudyReport(TypedDict):
    course: str
    stats: list[dict[str, object]]
    archived: dict[str, int]
    self_assessed: int
    answered: int
    earned: int
    possible: int
    reviews: dict[str, int]


class WrongBook(TypedDict):
    count: int
    path: str | None


class Validation(TypedDict):
    structure_valid: bool
    duplicates: list[str]
    location: str
    needs_second_solution: bool


class QuestionDraft(TypedDict):
    draft_id: str
    stem: str
    choices: list[str]
    kind: str
    source_id: str
    evidence: str


class DraftReviewData(TypedDict):
    draft_id: str
    stem: NotRequired[str]
    kind: NotRequired[str]
    choices: NotRequired[list[str]]
    evidence: NotRequired[str]
    file: NotRequired[str]
    location: NotRequired[str]
    state: NotRequired[str]
    can_publish: NotRequired[bool]
    detail: NotRequired[str]


class DraftReview(RootModel[DraftReviewData]):
    pass


class QuestionHistory(TypedDict):
    history: list[dict[str, object]]


class Diagnosis(TypedDict):
    topic: str
    chosen: str
    expected: str
    hypothesis: str
    confirmed: str | None
    consecutive_errors: int
    source_id: str
    quote: str
    file: str
    location: str
    follow_up: str


class Question(BaseModel):
    source_id:str
    topic:str
    stem:str
    choices:list[str] = Field(default_factory=list)
    correct:str
    explanation:str
    quote:str
    kind:Literal["单选","判断","多选","填空","简答","综合"]="单选"
    points:int=Field(default=5,ge=1,le=1000)
    match_mode:Literal["strict","ignore_case"]="strict"


def literal(x,mode="strict"):
    """保留有意义的大小写、空格、上下标。只做规范等价统一。"""
    text=unicodedata.normalize("NFC",x.strip())
    return text.casefold() if mode=="ignore_case" else text


def choice_answer(text,kind,n):
    """拟定答案、独立复核与作答使用同一套选项规则，填空题仍严格匹配。"""
    letters=unicodedata.normalize("NFKC",text).upper()
    letters=re.sub(r"[\s、,]","",letters)
    if (not letters or not set(letters)<=set("ABCD"[:n]) or
        len(letters)!=len(set(letters)) or (kind!="多选" and len(letters)!=1)):
        raise ValueError("请提交有效且不重复的选项字母，单选或判断只填一个字母")
    return "".join(sorted(letters))


def verify_key(q):
    if q.kind=="填空":
        m=re.search(r"_{2,}",q.stem)
        if m:
            left=q.stem[:m.start()].splitlines()[-1].strip() if q.stem[:m.start()].strip() else ""
            right=q.stem[m.end():].strip()
            if left and right and left in q.quote and right in q.quote:
                a=q.quote.index(left)+len(left)
                b=q.quote.find(right,a)
                if b>a and len(q.quote[a:b])<=50 and literal(q.quote[a:b],q.match_mode)!=literal(q.correct,q.match_mode):
                    raise ValueError("填入答案不能还原原句，请复核")
        return
    if q.kind not in ("单选","判断","多选"):
        return
    # 仅对明确的答案陈述做强校验，避免误把排除项当结论。
    labels=re.findall(r"(?:故选|应选|正确选项(?:是|为)?|正确答案(?:是|为)?|答案为|所以选择)\s*[：:]?\s*([A-D](?:[、,， ]?[A-D])*)(?![a-zA-Z])",
                      unicodedata.normalize("NFKC",q.explanation),re.I)
    for item in labels:
        if "".join(sorted(re.findall("[A-D]",item.upper())))!=q.correct:
            raise ValueError("答案与解析中的选项结论冲突，请独立复核")
    if q.kind=="单选":
        matched=[idx for idx,x in enumerate(q.choices) if x in q.quote]
        if len(matched)==1 and "ABCD"[matched[0]]!=q.correct and q.choices[matched[0]] in q.explanation \
                and q.choices["ABCD".index(q.correct)] not in q.explanation \
                and not re.search("不|错误|除外|相反|未提及",q.stem):
            raise ValueError("引文和解析只出现另一个选项，需人工复核")
        marked=[i for i,x in enumerate(q.choices) if re.search(
            r"(?:应当选择|应选择|正确答案是|应选|故选)\s*"+re.escape(x)+r"(?=[。，、；！\s]|$)",q.explanation)]
        if marked and any("ABCD"[i]!=q.correct for i in marked):
            raise ValueError("解析选择的内容与答案不一致")
    if q.kind=="判断" and q.choices==["正确","错误"] and q.correct=="B":
        if q.stem.strip("。？！? ") in q.quote and len(q.stem)>6:
            raise ValueError("判断题与原文相同但标记为错误，请复核")


def validate(db,q,course=None):
    r=current(db,q.source_id)
    if course and r["course"]!=course:
        raise ValueError("题目来源与课程不一致")
    if not all(s.strip() for s in [q.stem,q.topic,q.correct,q.explanation]):
        raise ValueError("题干、知识点、答案与解析不能为空")
    q.quote=q.quote.strip()
    if len(q.quote)<6 or q.quote not in r["body"]:
        raise ValueError("引文需为来源中至少六个字符的连续原文")
    q.choices=[x.strip() for x in q.choices]
    q.correct=q.correct.strip()
    if q.kind=="判断" and not q.choices:
        q.choices=["正确","错误"]
    n={"单选":4,"多选":4,"判断":2}.get(q.kind,0)
    if len(q.choices)!=n or len(set(map(literal,q.choices)))!=n or not all(q.choices):
        raise ValueError("单选、多选用四个不同选项，判断用两个，其他题型留空")
    if n:
        q.correct=choice_answer(q.correct,q.kind,n)
        if q.kind=="多选" and len(q.correct)<2:
            raise ValueError("多选题的标准答案应至少包含两个不同选项")
    verify_key(q)
    return r


def insert(db,q,exam_id=None,review_id=""):
    qid=uid()
    db.execute("INSERT INTO questions VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL)",
        (qid,review_id or qid,q.source_id,q.topic,q.stem.strip(),json.dumps(q.choices,ensure_ascii=False),
         q.correct,q.explanation,q.quote))
    db.execute("INSERT INTO items VALUES(?,?,?,?)",(qid,exam_id,q.kind,q.points))
    db.execute("INSERT INTO matching(question_id,mode) VALUES(?,?)",(qid,q.match_mode))
    return qid


def card(q):
    return {"question_id":q["question_id"],"stem":q["stem"],
            "choices":dict(zip("ABCD",json.loads(q["choices"]))),
            "kind":q["kind"] or "单选","points":q["points"] or 5,"exam_id":q["exam_id"],
            "review_id":q["root_id"] if q["root_id"]!=q["question_id"] else None}


QUERY="""SELECT q.*,i.kind,i.points,i.exam_id,s.course,s.file,s.location,s.active,
         coalesce(m.mode,'strict') AS match_mode,m.started,m.elapsed,m.diagnosis
         FROM questions q LEFT JOIN items i USING(question_id) JOIN sources s USING(source_id)
         LEFT JOIN matching m ON m.question_id=q.question_id """


@mcp.tool(annotations=core.UPDATE)
def create_question(source_id:str,topic:str,stem:str,choices:list[str],correct:str,
                    explanation:str,quote:str,review_id:str="",draft_id:str="") -> QuestionCard:
    """创建单道四选一自测。quote 为连续原文，复习时带上已到期的 review_id。"""
    q=Question(source_id=source_id,topic=topic,stem=stem,choices=choices,correct=correct,
               explanation=explanation,quote=quote)
    with store(True) as db:
        src=validate(db,q)
        if draft_id:
            checked=reviewed(db,[draft_id],src["course"])[0]
            if q.model_dump(exclude={"points","match_mode"})!=checked.model_dump(exclude={"points","match_mode"}):
                raise ValueError("发布内容与复核草稿不一致")
            db.execute("UPDATE drafts SET state='已发布' WHERE id=?",(draft_id,))
            q=checked
        if review_id:
            parent=db.execute("""SELECT q.* FROM questions q JOIN reviews r ON q.question_id=r.root_id
                    WHERE r.root_id=? AND r.due<=?""",(review_id,core.today().isoformat())).fetchone()
            if not parent or parent["source_id"]!=source_id:
                raise ValueError("只能使用已到期的同来源错题")
            q.topic=parent["topic"]
            if db.execute("SELECT 1 FROM questions WHERE root_id=? AND (answer IS NULL OR stem=?)",
                          (review_id,q.stem.strip())).fetchone():
                raise ValueError("已有待答变式或题干重复，请恢复待答题或换个情境")
        qid=insert(db,q,review_id=review_id)
        return card(db.execute(QUERY+"WHERE q.question_id=?",(qid,)).fetchone())


@mcp.tool(annotations=core.READ)
def pending_questions(course:str,exam_id:str="",mode:Literal["all","new","review"]="all",
                      doc_ids:list[str]|None=None) -> Pending:
    """恢复未答题，不含答案。mode=new 取原题，review 取变式，可同时限定原卷和课件。"""
    with store() as db:
        where,args=core.activity_scope(db,course,doc_ids)
        rows=db.execute(QUERY+"""LEFT JOIN items original ON original.question_id=q.root_id
             LEFT JOIN parts p ON p.source_id=q.source_id"""+where+""" AND q.answer IS NULL
             AND (?='' OR coalesce(i.exam_id,original.exam_id)=?)
             AND (?='all' OR (q.root_id<>q.question_id)=(?='review')) ORDER BY q.rowid""",
             (*args,exam_id,exam_id,mode,mode))
        return {"pending":[card(q) for q in rows]}


@mcp.tool(annotations=core.UPDATE)
def submit_answer(question_id:str,answer:str) -> GradeResult:
    """学生明确作答后判客观题并记错题。简答/综合只给参考要点，需用 record_reflection 记录自评。"""
    return grade(question_id,answer,None)


@mcp.tool(annotations=core.UPDATE)
def record_reflection(question_id:str,answer:str,passed:bool) -> GradeResult:
    """仅用于简答/综合题，学生核对参考答案并明确自评后写入，不冒充自动判分。"""
    return grade(question_id,answer,passed)


def grade(qid,answer,passed):
    day=core.today()
    with store(True) as db:
        q=db.execute(QUERY+" WHERE q.question_id=?",(qid,)).fetchone()
        if not q or not q["active"] or not answer.strip():
            raise ValueError("题目不存在、原文已更新或作答为空")
        root=q["root_id"]
        free=q["kind"] in ("简答","综合")
        answer=answer.strip()
        result={k:q[k] for k in ("correct","quote","explanation","file","location")}
        if free and passed is None:
            return {**result,"requires_self_assessment":True,"saved":False}
        if not free and passed is not None:
            raise ValueError("客观题不能自评")
        if free:
            answer=("✓ " if passed else "✗ ")+answer
            ok=passed
        elif q["kind"]=="填空":
            ok=literal(answer,q["match_mode"])==literal(q["correct"],q["match_mode"])
        else:
            answer=choice_answer(answer,q["kind"],len(json.loads(q["choices"])))
            ok=answer==q["correct"]
        if q["answer"] and q["answer"]!=answer:
            raise ValueError("该题已记录，不能覆盖历史")
        if not q["answer"]:
            if q["started"]:
                elapsed=max(0,int((datetime.now(timezone.utc)-datetime.fromisoformat(q["started"])).total_seconds()))
                db.execute("UPDATE matching SET elapsed=? WHERE question_id=?",(elapsed,qid))
            old=db.execute("SELECT * FROM reviews WHERE root_id=?",(root,)).fetchone()
            db.execute("UPDATE questions SET answer=?,answered_on=? WHERE question_id=?",(answer,day.isoformat(),qid))
            if not ok or old:
                streak=old["streak"]+1 if ok else 0
                due=(day+timedelta(days=streak)).isoformat() if streak<2 else None
                db.execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?)",(root,streak,due))
        state=db.execute("SELECT * FROM reviews WHERE root_id=?",(root,)).fetchone()
        return {**result,"saved":True,"is_correct":ok,"self_assessed":free,
                "already_recorded":bool(q["answer"]),"review":dict(state) if state else None}


def success(q):
    if q["kind"] in ("简答","综合"):
        return q["answer"].startswith("✓ ")
    if q["kind"]=="填空":
        return literal(q["answer"],q["match_mode"])==literal(q["correct"],q["match_mode"])
    return q["answer"]==q["correct"]


@mcp.tool(annotations=core.READ)
def review_queue(course:str,include_future:bool=False,exam_id:str="",
                 doc_ids:list[str]|None=None) -> ReviewQueue:
    """查询到期原题及待答变式编号。可按原卷和课件过滤。include_future 包含未到期项。"""
    today=core.today().isoformat()
    with store() as db:
        where,args=core.activity_scope(db,course,doc_ids)
        rows=db.execute("""SELECT r.root_id AS review_id,r.due,r.streak,q.topic,q.source_id,q.stem,
                 p.doc_id,i.exam_id,v.question_id AS pending_question_id
          FROM reviews r JOIN questions q ON q.question_id=r.root_id JOIN sources s USING(source_id)
          LEFT JOIN parts p ON p.source_id=s.source_id
          LEFT JOIN items i ON i.question_id=q.question_id
          LEFT JOIN questions v ON v.root_id=r.root_id AND v.question_id<>r.root_id AND v.answer IS NULL
          """+where+""" AND r.due IS NOT NULL AND (r.due<=? OR ?) AND (?='' OR i.exam_id=?)
          ORDER BY r.due,r.rowid""",(*args,today,int(include_future),exam_id,exam_id))
        return {"today":today,"items":[dict(r) for r in rows]}


@mcp.tool(annotations=core.READ)
def study_report(course:str,exam_id:str="") -> StudyReport:
    """首答与复习分开统计，标识旧来源和主观题自评。可限定试卷。"""
    with store() as db:
        stats={}
        history=dict(possible=0,answered=0,earned=0)
        earned=total=answered=self_count=0
        for q in db.execute(QUERY+" WHERE course=? AND (?='' OR i.exam_id=?)",(course,exam_id,exam_id)):
            if not q["active"]:
                history["possible"]+=q["points"] or 5
                if q["answer"]:
                    history["answered"]+=1
                    history["earned"]+=int(success(q))*(q["points"] or 5)
                continue
            total+=q["points"] or 5
            if not q["answer"]:
                continue
            ok=success(q)
            earned+=int(ok)*(q["points"] or 5)
            answered+=1
            kind="新题" if q["question_id"]==q["root_id"] else "复习"
            s=stats.setdefault((q["topic"],kind),dict(topic=q["topic"],kind=kind,answered=0,hits=0,outdated=0))
            s["answered"]+=1
            s["hits"]+=int(ok)
            s["outdated"]+=1-q["active"]
            self_count+=q["kind"] in ("简答","综合")
        states=db.execute("""SELECT CASE WHEN s.active=0 THEN '旧来源' WHEN due IS NULL THEN '已完成'
            WHEN due<=? THEN '今天可练' ELSE '待到期' END AS status,count(*) AS n
            FROM reviews r JOIN questions q ON q.question_id=r.root_id JOIN sources s USING(source_id)
            LEFT JOIN items i USING(question_id) WHERE s.course=? AND (?='' OR i.exam_id=?) GROUP BY status""",
            (core.today().isoformat(),course,exam_id,exam_id))
        return dict(course=course,stats=list(stats.values()),archived=history,self_assessed=self_count,answered=answered,
                    earned=earned,possible=total,reviews={r[0]:r[1] for r in states})


@mcp.tool(annotations=core.APPEND)
def export_wrong_book(course:str,only_open:bool=True) -> WrongBook:
    """导出错题集，附错误选择、参考答案、解释和原文。默认只看仍需复习的原始错题。"""
    with store() as db:
        rows=db.execute(QUERY+"""JOIN reviews v ON q.question_id=v.root_id WHERE s.course=?
            AND (?=0 OR (v.due IS NOT NULL AND s.active=1)) ORDER BY v.due""",(course,int(only_open))).fetchall()
    content=[]
    for q in rows:
        opts="　".join(f"{a}. {b}" for a,b in card(q)["choices"].items())
        content.append(html.block(q["stem"],f"{opts}\n上次首答　{q['answer']}　参考答案　{q['correct']}\n"
                     +q["explanation"]+"\n依据　"+q["quote"],q,q["topic"]+(" · 旧来源" if not q["active"] else "")))
    return {"count":len(rows),"path":html.save(course,"错题集",f"{len(rows)} 道原始错题","".join(content)) if rows else None}


@mcp.tool(annotations=core.READ)
def validate_question(question:Question) -> Validation:
    """只校验原句、结构、显式答案矛盾并检查已有题干。通过不保证语义正确。"""
    with store() as db:
        src=validate(db,question)
        duplicates=[q[0] for q in db.execute("SELECT question_id FROM questions WHERE stem=? AND source_id=?",
                    (question.stem.strip(),question.source_id))]
    return {"structure_valid":True,"duplicates":duplicates,"location":src["location"],
            "needs_second_solution":True}


@mcp.tool(annotations=core.APPEND)
def save_question_draft(course:str,question:Question) -> QuestionDraft:
    """保存一题草稿，返回不含拟定答案的复核题面。草稿未发布，不写入成绩。"""
    with store(True) as db:
        source=validate(db,question,course)
        did=uid()
        db.execute("INSERT INTO drafts VALUES(?,?,?,?,?)",(did,course,question.model_dump_json(),"待复核",""))
        return {"draft_id":did,"stem":question.stem,"choices":question.choices,
                "kind":question.kind,"source_id":question.source_id,"evidence":source["body"]}


def get_draft(db,did):
    row=db.execute("SELECT * FROM drafts WHERE id=?",(did,)).fetchone()
    if not row: raise ValueError("不存在该草稿")
    return row,Question.model_validate_json(row["question"])


@mcp.tool(annotations=core.UPDATE)
def review_question_draft(draft_id:str,independent_answer:str="",reason:str="") -> DraftReview:
    """只传编号可在另一会话读取无答案的复核题面。提交复解只允许一次，分歧须另建草稿。"""
    with store(True) as db:
        row,q=get_draft(db,draft_id)
        if row["state"]!="待复核":
            raise ValueError("复核结果已固定；修正后另建草稿。")
        src=validate(db,q,row["course"])
        if not independent_answer and not reason:
            return dict(draft_id=draft_id,stem=q.stem,kind=q.kind,choices=q.choices,
                        evidence=src["body"],file=src["file"],location=src["location"])
        if not independent_answer.strip() or len(reason.strip())<4:
            raise ValueError("需提交独立答案与复核理由")
        guess=independent_answer.strip()
        if q.choices:
            guess=choice_answer(guess,q.kind,len(q.choices))
        ok=literal(guess,q.match_mode)==literal(q.correct,q.match_mode)
        state="已核对" if ok else "需修订"
        db.execute("UPDATE drafts SET state=?,feedback=? WHERE id=?",
                   (state,json.dumps([guess,reason],ensure_ascii=False),draft_id))
        return {"draft_id":draft_id,"state":state,"can_publish":ok,
                "detail":"复解结果相符" if ok else "结果不符，停止发布，检查题意、依据与评分要点"}


def reviewed(db,draft_ids,course):
    if len(draft_ids)!=len(set(draft_ids)): raise ValueError("草稿重复")
    result=[]
    for did in draft_ids:
        row,q=get_draft(db,did)
        if row["state"]!="已核对" or row["course"]!=course:
            raise ValueError("草稿尚未通过、已经发布或不属于该课程")
        validate(db,q,course)
        result.append(q)
    return result


@mcp.tool(annotations=core.UPDATE)
def begin_question(question_id:str) -> QuestionCard:
    """实际展示某一题时开始计时。重复调用保留开始时间，耗时包含中途暂停。"""
    with store(True) as db:
        q=db.execute(QUERY+" WHERE q.question_id=?",(question_id,)).fetchone()
        if not q or not q["active"] or q["answer"]:
            raise ValueError("该题不能继续作答")
        db.execute("UPDATE matching SET started=coalesce(started,?) WHERE question_id=?",
                   (datetime.now(timezone.utc).isoformat(),question_id))
        return card(q)


@mcp.tool(annotations=core.READ)
def get_question_history(course:str,topic:str="",limit:int=30,include_archived:bool=False) -> QuestionHistory:
    """返回已答题的作答、计时和来源。未答题不泄露答案，区分首答和复习。"""
    if not 1<=limit<=200: raise ValueError("limit 需在 1–200")
    with store() as db:
        rows=db.execute(QUERY+""" WHERE s.course=? AND q.answer IS NOT NULL AND (?='' OR q.topic=?)
             AND (? OR s.active=1) ORDER BY q.answered_on DESC,q.rowid DESC LIMIT ?""",
             (course,topic,topic,int(include_archived),limit))
        return {"history":[{**dict(q),"is_correct":success(q),"choices":json.loads(q["choices"]),
                "diagnosis":json.loads(q["diagnosis"]) if q["diagnosis"] else None} for q in rows]}


@mcp.tool(annotations=core.UPDATE)
def diagnose_error(question_id:str,confirmed_cause:str="") -> Diagnosis:
    """分析已答错题和复习链，给出待验证的错因提示。仅学生明确说明时填 confirmed_cause。"""
    with store(bool(confirmed_cause)) as db:
        q=db.execute(QUERY+" WHERE q.question_id=?",(question_id,)).fetchone()
        if not q or not q["active"] or not q["answer"] or success(q):
            raise ValueError("请选择有有效依据且已答错的题目")
        chain=list(db.execute(QUERY+" WHERE q.root_id=? AND q.answer IS NOT NULL ORDER BY q.rowid DESC",(q["root_id"],)))
        consecutive=0
        for r in chain:
            if success(r): break
            consecutive+=1
        opts=card(q)["choices"]
        def show(ans):
            return "、".join(opts[a] for a in ans if a in opts) if opts else ans
        selected,expected=show(q["answer"]),show(q["correct"])
        if selected.casefold()==expected.casefold() and selected!=expected:
            cause="单位或符号大小写混淆"
        elif q["kind"]=="多选" and set(q["answer"])<set(q["correct"]):
            cause="部分条件遗漏"
        elif q["kind"]=="多选":
            cause="适用条件范围过宽或理解偏差"
        elif q["kind"] in ("简答","综合"):
            cause="自评未通过，请对照要点逐条核实"
        else:
            cause="可能混淆概念或遗漏题干限制，需追问作答依据"
        if confirmed_cause.strip():
            db.execute("UPDATE matching SET diagnosis=? WHERE question_id=?",
                (json.dumps({"confirmed":confirmed_cause.strip()},ensure_ascii=False),question_id))
        prior=json.loads(q["diagnosis"]) if q["diagnosis"] else {}
        return dict(topic=q["topic"],chosen=selected,expected=expected,hypothesis=cause,
                    confirmed=confirmed_cause.strip() or prior.get("confirmed"),consecutive_errors=consecutive,
                    source_id=q["source_id"],quote=q["quote"],file=q["file"],location=q["location"],
                    follow_up="你当时依据哪一个条件作答？请在原文中找出能区分这两个答案的词。")
