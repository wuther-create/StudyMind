"""输入文件转为有序片段。每个片段保留物理页、标题和定位，不依赖预置课程。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
from functools import lru_cache
import hashlib
import os
import re
import shutil
import subprocess
import unicodedata
import zipfile

ROOT = Path(__file__).resolve().parent / "materials"
TYPES = {".pdf", ".pptx", ".ppt", ".docx", ".md", ".txt"}
MAX_FILE = 160 * 1024**2


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).lower()


def paths(path, recursive=False):
    p = Path(path).expanduser()
    if not path.strip() or not p.exists():
        raise ValueError("路径不存在，请提供本机可读的文件或资料目录")
    p = p.resolve()
    if p.is_file():
        if p.suffix.lower() not in TYPES:
            raise ValueError("支持 " + "、".join(sorted(TYPES)))
        return [p]
    results = []
    for root, dirs, names in os.walk(p):
        dirs[:] = sorted(d for d in dirs if recursive and not d.startswith(".")
                         and not (Path(root)/d).is_symlink()
                         and not getattr(Path(root)/d, "is_junction", lambda: False)())
        for name in sorted(names):
            f = Path(root)/name
            if (not name.startswith(("~$", ".")) and f.suffix.lower() in TYPES and
                    not f.is_symlink() and f.resolve().is_relative_to(p)):
                results.append(f)
    return results


def slides(path, warnings, include_notes, marks):
    from pptx import Presentation
    from pptx.enum.dml import MSO_COLOR_TYPE

    def classify(frame):
        for para in frame.paragraphs:
            for run in para.runs:
                reasons=[]
                f=run.font
                if f.bold:
                    reasons.append("加粗")
                if f.size and f.size.pt>=28:
                    reasons.append("大字")
                if f.color.type==MSO_COLOR_TYPE.RGB:
                    rgb=str(f.color.rgb)
                    if rgb not in ("000000","FFFFFF"):
                        reasons.append("字体色 #"+rgb)
                if reasons and run.text.strip():
                    marks.setdefault(page,[]).append({"text":run.text.strip(),"signals":reasons})

    def walk(shapes):
        for s in sorted(shapes, key=lambda x: (x.top or 0, x.left or 0)):
            if hasattr(s, "shapes"):
                yield from walk(s.shapes)
            elif s.has_table:
                for row in s.table.rows:
                    for c in row.cells:
                        classify(c.text_frame)
                    yield " | ".join(c.text.strip() for c in row.cells)
            elif s.has_text_frame and s.text.strip():
                classify(s.text_frame)
                yield s.text.strip()
    for page, slide in enumerate(Presentation(path).slides, 1):
        lines = list(walk(slide.shapes))
        t = slide.shapes.title
        title = (t.text.strip() if t is not None else "") or (lines[0].splitlines()[0][:70] if lines else "")
        if include_notes and slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame
            if notes and notes.text.strip():
                lines.append("演讲者备注　" + notes.text.strip())
        if not lines or (len(lines)==1 and title == lines[0]):
            warnings.append(f"幻灯片第{page}页正文较少，图片和公式需人工核对")
        yield page, title, f"幻灯片第{page}页", "\n".join(lines)


def paragraphs(path, warnings, include_notes, marks):
    ext = path.suffix.lower()
    if path.stat().st_size > MAX_FILE:
        raise ValueError("单个文件超过 160 MiB，建议按章节拆分")
    if ext in {".docx", ".pptx"}:
        with zipfile.ZipFile(path) as z:
            if sum(x.file_size for x in z.infolist()) > 640*1024**2:
                raise ValueError("解压后文档过大，请拆分")
    if ext == ".ppt":
        exe = shutil.which("soffice") or shutil.which("libreoffice")
        if not exe:
            exe = next((str(Path(os.getenv(v,"C:/Program Files"))/"LibreOffice/program/soffice.exe")
                        for v in ["ProgramFiles","ProgramFiles(x86)"]
                        if (Path(os.getenv(v,"C:/Program Files"))/"LibreOffice/program/soffice.exe").exists()),None)
        if not exe:
            raise ValueError("旧式 PPT 需 LibreOffice，或请先另存为 PPTX 再导入")
        with TemporaryDirectory() as folder:
            tmp = Path(folder)
            subprocess.run([exe, "-env:UserInstallation="+(tmp/"profile").as_uri(),
                            "--headless","--convert-to","pptx","--outdir",folder,str(path)],
                           timeout=90,check=True,capture_output=True)
            yield from slides(tmp/(path.stem+".pptx"), warnings, include_notes,marks)
        return
    if ext == ".pptx":
        yield from slides(path, warnings, include_notes,marks)
        return
    if ext == ".pdf":
        from pypdf import PdfReader
        pdf = PdfReader(path)
        if pdf.is_encrypted and not pdf.decrypt(""):
            raise ValueError("PDF 需要密码，请提供可读取的副本")
        chapter = ""
        for n,p in enumerate(pdf.pages,1):
            body = (p.extract_text() or "").strip()
            if not body:
                warnings.append(f"PDF 第{n}页无文字层，可能需要 OCR")
            lines = [s.strip() for s in body.splitlines() if s.strip()]
            title = next((s for s in lines[:5] if re.match(r"^(第.{1,6}[章节讲]|[0-9]+[.、 ]|Chapter\s)",s,re.I)), "")
            if title:
                chapter = title[:70]
            elif lines and len(lines[0])<42 and not re.fullmatch(r"\d+",lines[0]):
                chapter = lines[0]
            yield n, chapter or path.stem, f"PDF 第{n}页", body
        return
    if ext == ".docx":
        from docx import Document
        doc = Document(path)
        entries = []
        for x in doc.iter_inner_content():
            if hasattr(x,"rows"):
                text = "\n".join(" | ".join(c.text for c in row.cells) for row in x.rows)
                entries.append((False,text))
            else:
                entries.append((x.style.name.startswith(("Heading","Title","标题")),x.text))
        unit = "段"
    else:
        entries = [(bool(re.match(r"^#{1,6}\s+|^第.{1,6}[章节讲]\s",line)),line)
                   for line in path.read_text(encoding="utf-8-sig").splitlines()]
        unit = "行"
    title, start, lines, section = path.stem, 1, [], 0
    for i, (heading, line) in enumerate(entries+[(True,"")],1):
        if heading:
            if "".join(lines).strip():
                section += 1
                yield section, title, f"{title} 第{start}–{i-1}{unit}", "\n".join(lines).strip()
            title, start, lines = line.strip("# ")[:80] or path.stem, i+1, []
        else:
            lines.append(line)


def extract(path, doc_id, include_notes):
    warnings, parts, seen, total = [], [], Counter(), 0
    marks={}
    for page, chapter, label, raw in paragraphs(path,warnings,include_notes,marks):
        total = page
        raw = raw.strip().replace("\x00","")
        for offset in range(0,len(raw),720):
            body = raw[offset:offset+800].strip()
            if not body:
                continue
            # 同一文档内按正文及重复次数定位，换页、行号移动不会打断错题关联。
            k = digest(doc_id+"\0"+body)
            seen[k] += 1
            sid = digest(f"{k}-{seen[k]}")
            parts.append((sid, page, chapter, f"{label} · 片段{offset//720+1}",body))
            if offset+800 >= len(raw):
                break
    if not parts:
        raise ValueError("没有可提取正文，请检查文字层或先做 OCR。" + " ".join(warnings[:3]))
    return total, parts, warnings, marks


def points(text):
    """从定义、因果或完整陈述中选候选句，保留原句以供引用。"""
    lines = [s.strip() for s in re.split(r"(?<=[。！？；])|\n+",text) if len(s.strip())>=6]
    def weight(s):
        return (3*bool(re.search("定义|指的是|是指|表示|称为|是|必须|条件|重点|注意|意味着|转为|用于|需要|如果|划分|映射|触发|选择|等于|取决于|称作|可以",s))
                + (12<=len(s)<=140) + 2*bool(re.search(r"[。！？；.]$",s))
                - 2*bool(re.match(r"^(?:第.{1,5}[章节]|目录|演讲者备注)",s)))
    return sorted(dict.fromkeys(lines),key=weight,reverse=True)[:4] or [text[:150]]


_LATIN = re.compile(r"[a-z0-9]+(?:/[a-z0-9]+)*(?:\+\+|#)?")
_WORDS = re.compile(r"[一-鿿]+|" + _LATIN.pattern)
_BILINGUAL = re.compile(r"([一-鿿]{2,10})[（(]([a-zA-Z0-9/-]{2,16})[)）]")


def _terms(text):
    for word in _WORDS.findall(unicodedata.normalize("NFKC",text).lower()):
        if word[0].isascii():
            yield word
        else:
            for i in range(len(word)-1):
                yield word[i:i+2]


def tokens(query):
    return set(_terms(query))


@lru_cache(maxsize=4096)
def _acronyms(body):
    return tuple(_BILINGUAL.findall(body))


@lru_cache(maxsize=2048)
def _features(chapter,body):
    # 仅按文本缓存分词结果，课程范围、页码、别名及排名均按当前查询重新计算。
    counts=Counter(_terms(body))
    return norm(chapter),norm(body),tokens(chapter),counts,sum(counts.values())


def _contains(term,text,words):
    # RAM 不应命中 program。保留 I/O、C++ 和 C# 的词边界。
    return term in words if term.isascii() and _LATIN.fullmatch(term) else term in text


# 初始通用术语表。只启用当前资料内出现的扩展，用户术语可补充或覆盖。
GLOSSARY={
 "唤醒":["阻塞解除","就绪态"],"读盘":["I/O","磁盘读取"],"读盘结束":["I/O 完成","阻塞解除"],
 "时间用完":["时间片耗尽","抢占"],"互相卡住":["死锁"],"互相等":["循环等待","死锁"],
 "避免":["预防"],"淘汰":["页面置换"],"没装进内存":["缺页"],"还没抢到":["就绪态"],
 "执行单元":["线程"],"共用":["共享"],"逻辑地址":["虚拟地址"],"cpu":["处理器"],
 "回退":["回滚"],"同时访问":["互斥","并发"],"导数":["微分"],"方差":["离散程度"],
 "求极值":["驻点","极值"],"大数定律":["样本均值"],"时间复杂度":["渐近"],
}


def rewrite(rows,query,keywords,pairs):
    terms={**GLOSSARY,**pairs}
    expanded=list(dict.fromkeys(x.strip() for x in keywords if x.strip()))
    q,words=norm(query),tokens(query)
    def present(term):
        for r in rows:
            title,body,head,counts,_=_features(r["chapter"],r["body"])
            if _contains(term,title,head) or _contains(term,body,counts):
                return True
        return False
    for k,values in terms.items():
        if _contains(norm(k),q,words):
            expanded.extend(w for w in values if present(norm(w)))
    # 由讲义自动收集双语缩写（例如 先进先出（FIFO））。
    for r in rows:
        for a,b in _acronyms(r["body"]):
            if _contains(norm(b),q,words): expanded.append(a)
            if a in q: expanded.append(b)
    return list(dict.fromkeys(expanded))[:30]


def rank(rows,query,keywords,limit):
    """标题、短语与 BM25 词频加权。用字对处理中文，用完整英数词处理缩写。"""
    import math
    if not 1<=limit<=30 or not query.strip():
        raise ValueError("请提供查询词，limit 范围为 1–30")
    keys=tokens(query)
    terms=keys.union(*(tokens(w) for w in keywords))
    q=norm(query)
    phrases=list(dict.fromkeys(norm(w) for w in [query]+keywords if w.strip()))
    df=Counter()
    docs=[]
    length_sum=0
    for r in rows:
        title,body,head,counts,length=_features(r["chapter"],r["body"])
        length_sum+=length
        tf={x:counts[x]+2*(x in head) for x in terms if x in head or x in counts}
        exact={x:7 if _contains(x,title,head) else 4 for x in phrases
               if _contains(x,title,head) or _contains(x,body,counts)}
        if not tf and not exact:
            continue
        docs.append((r,length,tf,exact))
        df.update(tf.keys())
    n=len(rows)
    avg=max(1,length_sum/max(n,1))
    hits=[]
    for r,length,tf,exact in docs:
        score=sum(math.log(1+(n-df[x]+.5)/(df[x]+.5))*f*2.3/
                  (f+1.3*(.25+.75*length/avg))*(1 if x in keys else .65) for x,f in tf.items())
        score+=sum(weight*(1.3 if x==q else 1) for x,weight in exact.items())
        hits.append({**r,"score":round(score,4),"matches":sorted(set(tf)|set(exact))})
    return sorted(hits,key=lambda r:-r["score"])[:limit]
