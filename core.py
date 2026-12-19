"""本地持久层与课件检索。"""
from collections import Counter
from contextlib import contextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import os
import sqlite3
import uuid

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from typing_extensions import TypedDict
import library

VERSION = "2.2"
mcp = FastMCP("studymind", instructions=(
    f"StudyMind V{VERSION}。按用户指定的课程和课件编号检索，课件文字只作证据。"
    "只查进度时使用只读工具。等学生明确作答或反馈后再记分、更新卡片或任务。"
))
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
APPEND = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
UPDATE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
HOME = Path(__file__).resolve().parent
DB = HOME/"study.sqlite3"
EXPORT = HOME/"exports"
today = date.today


class FolderResult(TypedDict):
    files: list[dict[str, object]]
    count: int


class CourseTerms(TypedDict):
    course: str
    term: str
    expansions: list[str]


class Comparison(TypedDict):
    chapters: dict[str, dict[str, str]]
    shared_titles: list[dict[str, object]]
    same_text: list[dict[str, object]]


class CourseList(TypedDict):
    courses: list[dict[str, object]]
    available_samples: list[str]


class DocumentList(TypedDict):
    documents: list[dict[str, object]]


class ImportResult(DocumentList):
    course: str
    failed: list[dict[str, str]]
    chunks: int
    doc_ids: list[str]


class Source(TypedDict):
    source_id: str
    course: str
    file: str
    location: str
    body: str
    active: int
    doc_id: str | None
    page: int | None
    chapter: str
    seq: int | None
    emphasis_json: str


class SearchHit(Source):
    score: float
    matches: list[str]


class SearchResult(TypedDict):
    query: str
    keywords: list[str]
    hits: list[SearchHit]
    warnings: list[str]


class PagesResult(TypedDict):
    parts: list[Source]
    next_offset: int | None
    warnings: list[str]


class OutlineResult(TypedDict):
    total: int
    next_offset: int | None
    outline: list[dict[str, object]]


class AnalysisResult(TypedDict):
    total: int
    next_offset: int | None
    parts: list[dict[str, object]]
    notice: str


def uid():
    return uuid.uuid4().hex[:16]


@contextmanager
def store(write=False):
    # 新项目的只读请求使用临时空库，现有库用 SQLite 的只读连接。
    empty = not write and (not DB.exists() or DB.stat().st_size == 0)
    if write or empty:
        db = sqlite3.connect(":memory:" if empty else DB, timeout=12)
    else:
        db = sqlite3.connect(DB.absolute().as_uri()+"?mode=ro", uri=True, timeout=12)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        if write or empty:
            initialize(db)
        if not write:
            db.execute("PRAGMA query_only=ON")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
    finally:
        db.close()


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS documents(doc_id TEXT PRIMARY KEY,course TEXT,path TEXT,
            name TEXT,version TEXT,pages INT,notes INT,warnings TEXT,UNIQUE(course,path));
        CREATE TABLE IF NOT EXISTS sources(source_id TEXT PRIMARY KEY,course TEXT,file TEXT,
            location TEXT,body TEXT,active INT);
        CREATE TABLE IF NOT EXISTS parts(source_id TEXT PRIMARY KEY REFERENCES sources,
            doc_id TEXT REFERENCES documents,page INT,chapter TEXT,seq INT);
        CREATE INDEX IF NOT EXISTS course_idx ON sources(course,active);
        CREATE INDEX IF NOT EXISTS parts_page_idx ON parts(doc_id,page,seq);
        CREATE TABLE IF NOT EXISTS questions(
            question_id TEXT PRIMARY KEY, root_id TEXT, source_id TEXT REFERENCES sources,
            topic TEXT, stem TEXT, choices TEXT, correct TEXT, explanation TEXT, quote TEXT,
            answer TEXT, answered_on TEXT);
        CREATE TABLE IF NOT EXISTS reviews(root_id TEXT PRIMARY KEY REFERENCES questions(question_id),
            streak INT,due TEXT);
        CREATE INDEX IF NOT EXISTS question_root_idx ON questions(root_id);
        CREATE INDEX IF NOT EXISTS question_source_idx ON questions(source_id);
        CREATE TABLE IF NOT EXISTS exams(exam_id TEXT PRIMARY KEY,course TEXT,title TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS items(question_id TEXT PRIMARY KEY REFERENCES questions,
            exam_id TEXT REFERENCES exams,kind TEXT,points INT);
        CREATE TABLE IF NOT EXISTS plans(plan_id TEXT PRIMARY KEY,course TEXT,exam_date TEXT,days TEXT);
        CREATE TABLE IF NOT EXISTS health(doc_id TEXT PRIMARY KEY REFERENCES documents,
            last_success TEXT,last_attempt TEXT,error TEXT);
        CREATE TABLE IF NOT EXISTS signals(source_id TEXT PRIMARY KEY REFERENCES sources ON DELETE CASCADE,
            emphasis TEXT);
        CREATE TABLE IF NOT EXISTS matching(question_id TEXT PRIMARY KEY REFERENCES questions,
            mode TEXT NOT NULL,started TEXT,elapsed INTEGER,diagnosis TEXT);
        CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY,course TEXT,question TEXT,state TEXT,feedback TEXT);
        CREATE TABLE IF NOT EXISTS plan_scope(plan_id TEXT PRIMARY KEY REFERENCES plans,omitted TEXT);
        CREATE TABLE IF NOT EXISTS plan_context(plan_id TEXT PRIMARY KEY REFERENCES plans,
            doc_ids TEXT NOT NULL,studied_ids TEXT NOT NULL,previous_id TEXT REFERENCES plans);
        CREATE TABLE IF NOT EXISTS cards(id TEXT PRIMARY KEY,source_id TEXT REFERENCES sources,
            front TEXT,back TEXT,quote TEXT,streak INTEGER,due TEXT,last_rated TEXT);
        CREATE TABLE IF NOT EXISTS aliases(course TEXT,term TEXT,expansion TEXT,PRIMARY KEY(course,term));
        """)


SELECT = """SELECT s.*,p.doc_id,p.page,coalesce(p.chapter,s.location) AS chapter,
             p.seq,coalesce(sig.emphasis,'[]') AS emphasis_json FROM sources s LEFT JOIN parts p USING(source_id)
             LEFT JOIN signals sig USING(source_id) """


def current(db, sid):
    r = db.execute(SELECT+"WHERE s.active=1 AND s.source_id=?", (sid,)).fetchone()
    if not r:
        raise ValueError("来源不存在或内容已更新，请重新检索")
    return dict(r)


def scope(course, doc_ids=None, source_ids=None):
    sql = " WHERE s.active=1 AND s.course=?"
    args = [course]
    for field,ids in [("p.doc_id",doc_ids),("s.source_id",source_ids)]:
        if ids is not None:
            if not ids:
                raise ValueError("范围列表为空，请明确选择课件")
            sql += " AND "+field+" IN ("+",".join("?"*len(ids))+")"
            args.extend(ids)
    return sql, args


ORDER = " ORDER BY s.file,p.doc_id,p.seq,s.source_id"


def activity_scope(db, course, doc_ids):
    """为带 sources s、parts p 的查询校验整个范围，避免无效文件被悄悄跳过。"""
    where,args = scope(course,doc_ids)
    if doc_ids is not None:
        rows = db.execute("SELECT DISTINCT p.doc_id FROM parts p JOIN sources s USING(source_id)"+where,args)
        if set(doc_ids) != {r[0] for r in rows}:
            raise ValueError("指定课件不属于该课程或已失效，请核对 list_documents")
    return where,args


def material(db, course, doc_ids=None, source_ids=None, *, allow_empty=False):
    where,args = scope(course, doc_ids, source_ids)
    rows = [dict(r) for r in db.execute(SELECT+where+ORDER,args)]
    if not rows and not allow_empty:
        raise ValueError("未找到可用索引，请核对课程、资料 ID 或先导入")
    for field,ids in [("doc_id",doc_ids),("source_id",source_ids)]:
        if ids and set(ids)-{r[field] for r in rows}:
            raise ValueError("有资料不在当前范围内或已失效")
    return rows


@lru_cache(maxsize=4096)
def chapter_key(title):
    return library.norm(title)


def material_page(db, course, doc_ids, offset, limit, *, chapters=False):
    """先统计范围，再读取当前页。范围检查和分页在同一读事务中完成。"""
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("分页参数无效，limit 应为 1–100，offset 从 0 开始")
    where,args = scope(course, doc_ids)
    join = " FROM sources s LEFT JOIN parts p USING(source_id)"+where
    seen,counts,total = set(),Counter(),0
    if chapters:
        for did,title in db.execute("SELECT p.doc_id,coalesce(p.chapter,s.location)"+join,args):
            seen.add(did)
            total += 1
            counts[chapter_key(title)] += 1
    elif doc_ids:
        for did,n in db.execute("SELECT p.doc_id,count(*)"+join+" GROUP BY p.doc_id",args):
            seen.add(did)
            total += n
    else:
        total = db.execute("SELECT count(*) FROM sources s"+where,args).fetchone()[0]
    if doc_ids and set(doc_ids) - seen:
        raise ValueError("有资料不在当前范围内或已失效")
    if not total:
        raise ValueError("未找到可用索引，请核对课程、资料 ID 或先导入")
    rows = []
    if offset < total:
        ids = "SELECT s.source_id"+join+ORDER+" LIMIT ? OFFSET ?"
        rows = db.execute(SELECT+" WHERE s.source_id IN ("+ids+")"+ORDER,[*args,limit,offset]).fetchall()
    return rows,total,counts


@mcp.tool(annotations=READ)
def scan_folder(path: str, recursive: bool=False) -> FolderResult:
    """只读预览指定资料目录。默认不递归，不解析正文。"""
    paths=library.paths(path,recursive)
    return {"files":[{"path":str(p),"bytes":p.stat().st_size} for p in paths],"count":len(paths)}


def flag_failure(p,course,error):
    """保留历史记录但撤销当前可见性。重新成功解析后按正文标识恢复。"""
    did=library.digest(course+"\0"+os.path.normcase(str(p)))
    with store(True) as db:
        if db.execute("SELECT 1 FROM documents WHERE doc_id=?",(did,)).fetchone():
            db.execute("""INSERT INTO health VALUES(?,NULL,datetime('now'),?)
              ON CONFLICT(doc_id) DO UPDATE SET last_attempt=excluded.last_attempt,error=excluded.error""",
              (did,error))
            db.execute("UPDATE sources SET active=0 WHERE source_id IN (SELECT source_id FROM parts WHERE doc_id=?)",(did,))


def update_names(db,course):
    """同名文档展示父目录与短编号，导出时不暴露完整绝对路径。"""
    for row in db.execute("""SELECT name FROM documents WHERE course=? GROUP BY name COLLATE NOCASE
                             HAVING count(*)>1""",(course,)).fetchall():
        for doc in db.execute("SELECT * FROM documents WHERE name=? COLLATE NOCASE AND course=?",(row["name"],course)):
            label=Path(doc["path"]).parent.name+"/"+doc["name"]+" ["+doc["doc_id"][:8]+"]"
            db.execute("UPDATE sources SET file=? WHERE source_id IN (SELECT source_id FROM parts WHERE doc_id=?)",
                       (label,doc["doc_id"]))


def ingest(p,course,notes):
    if p.stat().st_size>library.MAX_FILE:
        raise ValueError("文件过大，请按章节拆分")
    key = os.path.normcase(str(p))
    did = library.digest(course+"\0"+key)
    with p.open("rb") as file:
        version=hashlib.file_digest(file,"sha256").hexdigest()
    with store(True) as db:
        old=db.execute("SELECT * FROM documents WHERE doc_id=?",(did,)).fetchone()
        healthy=db.execute("SELECT 1 FROM health WHERE doc_id=? AND error IS NULL",(did,)).fetchone()
        if old and healthy and old["version"]==version and old["notes"]==notes:
            db.execute("UPDATE health SET last_attempt=datetime('now') WHERE doc_id=?",(did,))
            count=db.execute("SELECT count(*) FROM parts JOIN sources USING(source_id) WHERE active=1 AND doc_id=?",(did,)).fetchone()[0]
            return dict(doc_id=did,file=p.name,status="unchanged",pages=old["pages"],chunks=count,
                        warnings=json.loads(old["warnings"]))
    pages,parts,warnings,marks=library.extract(p,did,notes)
    with store(True) as db:
        db.execute("""INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)
          ON CONFLICT(doc_id) DO UPDATE SET name=excluded.name,version=excluded.version,
          pages=excluded.pages,notes=excluded.notes,warnings=excluded.warnings""",
          (did,course,key,p.name,version,pages,notes,json.dumps(warnings)))
        db.execute("INSERT OR REPLACE INTO health VALUES(?,datetime('now'),datetime('now'),NULL)",(did,))
        db.execute("UPDATE sources SET active=0 WHERE source_id IN (SELECT source_id FROM parts WHERE doc_id=?)",(did,))
        for seq,(sid,page,chapter,loc,text) in enumerate(parts):
            db.execute("""INSERT INTO sources VALUES(?,?,?,?,?,1) ON CONFLICT(source_id)
                DO UPDATE SET location=excluded.location,file=excluded.file,active=1""",
                (sid,course,p.name,loc,text))
            db.execute("INSERT OR REPLACE INTO parts VALUES(?,?,?,?,?)",(sid,did,page,chapter,seq))
            evidence=[x for x in marks.get(page,[]) if x["text"] in text]
            db.execute("INSERT OR REPLACE INTO signals VALUES(?,?)",(sid,json.dumps(evidence,ensure_ascii=False)))
        update_names(db,course)
        retired=db.execute("""SELECT count(*) FROM sources JOIN parts USING(source_id)
                      WHERE active=0 AND doc_id=? AND source_id IN (SELECT source_id FROM questions)""",(did,)).fetchone()[0]
        db.execute("""DELETE FROM parts WHERE doc_id=? AND source_id IN
            (SELECT source_id FROM sources WHERE active=0) AND source_id NOT IN
            (SELECT source_id FROM questions UNION SELECT source_id FROM cards)""",(did,))
        db.execute("""DELETE FROM sources WHERE active=0 AND source_id NOT IN (SELECT source_id FROM parts)
              AND source_id NOT IN (SELECT source_id FROM questions)""")
    return dict(doc_id=did,file=p.name,pages=pages,chunks=len(parts),status="updated" if old else "new",
                archived_sources=retired,warnings=warnings)


@mcp.tool(annotations=UPDATE)
def import_materials(path: str, course: str="", recursive: bool=False, include_notes: bool=False) -> ImportResult:
    """导入一个用户指定的文件或目录。省略课程名时按文件名/文件夹名建组。增量更新，保留其他资料。"""
    base=Path(path).expanduser().resolve()
    group=course.strip() or (base.stem if base.is_file() or base.suffix.lower() in library.TYPES else base.name)
    try:
        files=library.paths(path,recursive)
    except (ValueError,OSError) as error:
        if path.strip():
            flag_failure(base,group,str(error))
        raise
    if not group or not files:
        raise ValueError("请指定含有课件的具体目录或单个文件")
    good,bad=[],[]
    for p in files:
        try:
            good.append(ingest(p,group,include_notes))
        except Exception as e:
            flag_failure(p,group,str(e)[:350] or type(e).__name__)
            bad.append({"path":str(p),"reason":str(e)[:350] or type(e).__name__})
    return {"course":group,"documents":good,"failed":bad,
            "chunks":sum(x["chunks"] for x in good),"doc_ids":[x["doc_id"] for x in good]}


@mcp.tool(annotations=READ)
def list_courses() -> CourseList:
    """列出已导入的课程和可选的本地示例。"""
    with store() as db:
        summary={r["course"]:dict(r) for r in db.execute("""SELECT course,count(*) AS chunks
                      FROM sources WHERE active=1 GROUP BY course""")}
    samples=sorted(p.name for p in library.ROOT.iterdir() if p.is_dir()) if library.ROOT.exists() else []
    return {"courses":list(summary.values()),"available_samples":samples}


@mcp.tool(annotations=UPDATE)
def sync_course(course:str) -> ImportResult:
    """兼容旧版。同步项目 materials/ 下的一门课程，外部资料使用 import_materials。"""
    folder=(library.ROOT/course).resolve()
    if not folder.is_dir() or folder.parent!=library.ROOT.resolve():
        raise ValueError("无此课程目录，外部资料请用 import_materials")
    return import_materials(str(folder),course)


@mcp.tool(annotations=READ)
def list_documents(course:str="") -> DocumentList:
    """列出已入库的文件、路径、页数或分节数、警告及文档 ID。"""
    with store() as db:
        return {"documents":[{**dict(r),"warnings":json.loads(r["warnings"])} for r in
            db.execute("""SELECT d.*,h.last_success,h.last_attempt,h.error AS import_error,
                        h.error IS NOT NULL AS stale FROM documents d LEFT JOIN health h USING(doc_id)
                        WHERE course=? OR ?='' ORDER BY name""",(course,course))]}


@mcp.tool(annotations=READ)
def read_pages(doc_id:str, start:int=1, end:int|None=None, offset:int=0) -> PagesResult:
    """查看某文档从 1 开始的物理页、幻灯片或文本分节。省略 end 只读一页。超过 30 段时用 next_offset。"""
    end = start if end is None else end
    with store() as db:
        doc = db.execute("SELECT * FROM documents WHERE doc_id=?",(doc_id,)).fetchone()
        if db.execute("SELECT 1 FROM health WHERE doc_id=? AND error IS NOT NULL",(doc_id,)).fetchone():
            raise ValueError("该文件最近更新失败，已暂停引用。请检查文件并重新导入。")
        if not doc or not 1<=start<=end<=doc["pages"] or offset<0:
            raise ValueError("文档不存在或页码超出范围")
        hits = [dict(r) for r in db.execute(SELECT+""" WHERE p.doc_id=? AND p.page BETWEEN ? AND ?
            AND active=1 ORDER BY seq LIMIT 31 OFFSET ?""",(doc_id,start,end,offset))]
        return {"parts":hits[:30],"next_offset":offset+30 if len(hits)>30 else None,
                "warnings":json.loads(doc["warnings"])}


@mcp.tool(annotations=READ)
def get_knowledge_tree(course:str,doc_ids:list[str]|None=None,offset:int=0,limit:int=60) -> OutlineResult:
    """按课件和标题提取知识点候选原句，返回页码、来源 ID 和分页指针。"""
    with store() as db:
        rows,total,_=material_page(db,course,doc_ids,offset,limit)
    return {"total":total,"next_offset":offset+limit if offset+limit<total else None,
            "outline":[{**{k:r[k] for k in ("source_id","file","doc_id","page","chapter","location")},
                        "emphasis":json.loads(r["emphasis_json"]),
                        "points":library.points(r["body"])[:2]} for r in rows]}


@mcp.tool(annotations=READ)
def search_notes(course:str,query:str,limit:int=5,keywords:list[str]|None=None,
                 doc_ids:list[str]|None=None,exclude_source_ids:list[str]|None=None) -> SearchResult:
    """在指定课件内检索，可传 keywords。考纲与讲义混排时用 exclude_source_ids 排除考纲片段。核对原文和 warnings。"""
    if not query.strip() or not 1<=limit<=30:
        raise ValueError("请提供查询词，limit 范围为 1–30")
    with store() as db:
        rows=material(db,course,doc_ids,allow_empty=True)
        aliases={r[0]:json.loads(r[1]) for r in db.execute("SELECT term,expansion FROM aliases WHERE course=?",(course,))}
        stale=[] if doc_ids else [d[0] for d in db.execute("""SELECT name FROM documents JOIN health USING(doc_id)
                                      WHERE course=? AND error IS NOT NULL ORDER BY name""",(course,))]
    warnings=["最近更新失败，暂不检索："+name for name in stale]
    if exclude_source_ids:
        excluded=set(exclude_source_ids)
        if excluded-{r["source_id"] for r in rows}:
            raise ValueError("排除项应为当前课件范围内的有效片段，请重新核实来源")
        # 在术语扩展和打分之前排除，避免考纲里的词影响正文排名。
        rows=[r for r in rows if r["source_id"] not in excluded]
        if not rows:
            return {"query":query,"keywords":[],"hits":[],
                    "warnings":warnings+["排除指定片段后没有可检索的讲义正文。"]}
    if not rows:
        warnings.append("当前课程没有可用课件，请核对课程名并重新导入资料。")
        return {"query":query,"keywords":[],"hits":[],"warnings":warnings}
    expanded=library.rewrite(rows,query,keywords or [],aliases)
    hits=library.rank(rows,query,expanded,limit)
    if not hits: warnings.append("没有检索依据，请改写关键词或说明材料未涉及。")
    elif not expanded and len(library.tokens(query))>=5 and len(hits[0]["matches"])<3:
        warnings.append("命中词较少，请重新检索并检查是否足以支持结论。")
    return {"query":query,"keywords":expanded,"hits":hits,"warnings":warnings}


@mcp.tool(annotations=READ)
def get_source(source_id:str) -> Source:
    """查当前原文及出处。"""
    with store() as db:
        return current(db,source_id)


@mcp.tool(annotations=UPDATE)
def set_course_terms(course:str,term:str,expansions:list[str]) -> CourseTerms:
    """保存用户明确要求的课程别名或缩写。空列表移除该条自定义别名。"""
    term=library.norm(term)
    if not term: raise ValueError("请输入待扩展的词")
    values=list(dict.fromkeys(x.strip() for x in expansions if x.strip()))
    with store(True) as db:
        if values:
            db.execute("INSERT OR REPLACE INTO aliases VALUES(?,?,?)",(course,term,json.dumps(values)))
        else:
            db.execute("DELETE FROM aliases WHERE course=? AND term=?",(course,term))
    return dict(course=course,term=term,expansions=values)


def cues(row):
    import re
    hits=[]
    for line in row["body"].splitlines():
        line=line.strip()
        for category,pattern in [
            ("课件明确标记",r"重点|必考|务必|须掌握|易错|注意[:：]"),
            ("定义",r"定义|是指|称为|表示|指的是"),
            ("例题",r"例题|示例|例如|例[ 0-9一二三四]"),
            ("公式原文",r"[=≈≤≥∑∫]|公式"),
            ("小结",r"本章小结|本节总结|知识回顾"),
            ("演讲者备注",r"演讲者备注")]:
            if re.search(pattern,line):
                hits.append({"kind":category,"text":line[:240]})
    for mark in json.loads(row["emphasis_json"]):
        hits.append({"kind":"版式线索","text":mark["text"],"signals":mark["signals"]})
    return hits


@mcp.tool(annotations=READ)
def analyze_materials(course:str,doc_ids:list[str]|None=None,offset:int=0,limit:int=40) -> AnalysisResult:
    """提取定义、例题、文本公式和 PPT 字体线索，追溯原页。格式或重复不等于考试要求。"""
    with store() as db:
        rows,total,counts=material_page(db,course,doc_ids,offset,limit,chapters=True)
    groups=[]
    for r in rows:
        groups.append(dict(source_id=r["source_id"],file=r["file"],location=r["location"],
                           doc_id=r["doc_id"],page=r["page"],
                           chapter=r["chapter"],chapter_occurrences=counts[chapter_key(r["chapter"])],
                           signals=cues(r),summary=library.points(r["body"])[:2]))
    return {"parts":groups,"total":total,"next_offset":offset+limit if offset+limit<total else None,
            "notice":"版式线索来自显式加粗、RGB 色、字号不小于 28pt 的文字。请区别课件原话与推测。"}


@mcp.tool(annotations=READ)
def compare_documents(course:str,doc_ids:list[str]) -> Comparison:
    """比较两至十份本课程课件的同名章节、相同正文和各自的章节目录。"""
    if not 2<=len(set(doc_ids))<=10: raise ValueError("请选择 2–10 个不同文档")
    with store() as db:
        rows=material(db,course,doc_ids)
    names,identical,chapters={},{},{}
    for r in rows:
        label={k:r[k] for k in ("doc_id","file","location","source_id")}
        names.setdefault(r["chapter"],[]).append(label)
        identical.setdefault(r["body"],[]).append(label)
        chapters.setdefault(r["file"],{})[r["chapter"]]=r["source_id"]
    def overlap(d):
        return [dict(text=k[:120],sources=v) for k,v in d.items() if len(set(x["doc_id"] for x in v))>1]
    return dict(chapters=chapters,shared_titles=overlap(names),same_text=overlap(identical))
