"""可离线阅读、打印的 HTML。严格转义来自课件和模型的内容。"""
from html import escape
from pathlib import Path
import re
import core

def e(s):
    return escape(str(s),quote=True).replace("\n","<br>")

def cite(r):
    return f'<small>{e(r["file"])}　/　{e(r["location"])}</small>'

def block(title,text,source=None,kicker=""):
    return ("<article>"+(f'<label>{e(kicker)}</label>' if kicker else "")+
            f'<h2>{e(title)}</h2><p>{e(text)}</p>'+(cite(source) if source else "")+"</article>")

def save(title,kind,desc,content,folder=None):
    folder=Path(folder) if folder else core.EXPORT
    folder.mkdir(exist_ok=True,parents=True)
    slug=re.sub(r'[^\w\u4e00-\u9fff-]','_',title)[:38]
    path=folder/(kind+'-'+slug+'-'+core.uid()[:6]+'.html')
    path.write_text("""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>"""+e(title)+" · "+e(kind)+"""</title>
<style>
*{box-sizing:border-box}body{background:#f6f6f0;color:#183034;font:16px/1.85 "Microsoft YaHei",sans-serif;margin:0}
main{width:min(850px,92%);margin:34px auto}header{padding:34px 40px 26px;background:#103e43;color:#fff;border-left:7px solid #eeb971}
header p{color:#deefeb;margin:8px 0}h1{margin:6px 0;font-size:clamp(24px,4vw,34px);line-height:1.45}h2{font-size:19px;margin:3px 0 5px}
article{background:white;border-bottom:1px solid #d1ded9;padding:21px 30px;overflow-wrap:anywhere}
article p{margin:6px 0}b,label{font-size:13px;letter-spacing:1px;color:#137267;font-weight:700}header b{color:#a7ebcf}
small,footer{color:#506864;font-size:13px}footer{padding:20px 0}
blockquote{margin:12px 0;background:#f1f6f2;border-left:3px solid #319080;padding:10px 16px}
.line{border-bottom:1px dashed #9faea7;height:2.3em}
@media(max-width:550px){article,header{padding:17px}}
@media print{@page{margin:17mm}body,header,header p,header b{background:white;color:#102933;font-size:11pt}main{margin:0;width:100%}header{padding:0 0 12px 16px}article{break-inside:avoid;padding:12px 0}h2{font-size:13pt}h1{font-size:21pt}}
</style></head><body><main><header><b>STUDYMIND　 /　"""+e(kind)+"</b><h1>"+e(title)+"</h1><p>"+e(desc)+
        "</p></header>"+content+"<footer>StudyMind　·　"+e(core.today().isoformat())+"　·　可用浏览器打印或另存为 PDF</footer></main></body></html>",encoding="utf-8")
    return str(path.resolve())
