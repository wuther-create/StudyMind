"""仅供自动测试的临时输入，均为合成字符串与格式断言。"""
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject,NameObject as N,DecodedStreamObject
from docx import Document
from pptx import Presentation
from pptx.util import Inches


def build(directory):
    directory.mkdir()
    pdf=PdfWriter()
    for sentence in ["Scheduling: a ready process awaits CPU allocation.",
                     "A blocked process waits until its event completes.",None]:
        p=pdf.add_blank_page(612,792)
        if sentence:
            font=DictionaryObject({N("/Type"):N("/Font"),N("/Subtype"):N("/Type1"),N("/BaseFont"):N("/Helvetica")})
            p[N("/Resources")]=DictionaryObject({N("/Font"):DictionaryObject({N("/F1"):font})})
            stream=DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 50 700 Td ({sentence}) Tj ET".encode())
            p[N("/Contents")]=stream
    pdf.write(directory/"英文术语.pdf")
    doc=Document()
    doc.add_heading("调度",1)
    doc.add_paragraph("进程被调度后才可以占用 CPU。")
    doc.add_table(1,1).cell(0,0).text="表格测试词"
    doc.save(directory/"调度.docx")
    prs=Presentation()
    for a,b in [("等待事件","阻塞态表示仍在等待某个事件。"),
                ("阻塞解除","等待的事件完成后，进程从阻塞态转为就绪态。获得 CPU 调度后才能运行。")]:
        slide=prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text=a
        slide.placeholders[1].text=b
    slide.shapes.add_table(1,2,Inches(1),Inches(5),Inches(7),Inches(1)).table.cell(0,0).text="表格定位"
    slide.notes_slide.notes_text_frame.text="备注定位"
    prs.save(directory/"进程.pptx")
    (directory/"故障.pdf").write_bytes(b"not a PDF")
    (directory/"sub").mkdir()
    (directory/"sub/补充.txt").write_text("演示递归扫描子目录。",encoding="utf-8")
