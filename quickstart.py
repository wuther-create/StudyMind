"""无需聊天客户端的本地摘录与填空自测。"""
import argparse
from datetime import timedelta
from pathlib import Path
import sys
import tomllib
import subprocess


def main():
    import core
    import study
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path",help="单个课件或目录的路径")
    ap.add_argument("--course",default="",help="可选的资料分组")
    ap.add_argument("--recursive",action="store_true")
    ap.add_argument("--notes",action="store_true",help="包含幻灯片演讲者备注")
    ap.add_argument("--count",type=int,default=10)
    ap.add_argument("--minutes",type=int,default=60)
    ap.add_argument("--days",type=int,help="距离考试天数，未提供则不生成计划")
    ap.add_argument("--cards",action="store_true",help="额外生成记忆卡 HTML 和 CSV")
    ap.add_argument("--cram",type=int,help="额外导出考前冲刺，指定分钟数")
    args=ap.parse_args()
    data=core.import_materials(args.path,args.course,args.recursive,args.notes)
    for doc in data["documents"]:
        print(doc["file"],doc["status"],doc["pages"],"页或节",*doc["warnings"])
    for bad in data["failed"]:
        print("未导入",bad["path"],bad["reason"])
    if not data["doc_ids"]:
        sys.exit("无可用课件")
    scope={"course":data["course"],"doc_ids":data["doc_ids"]}
    print("笔记",study.export_notes(**scope)["path"])
    try:
        result=study.export_exam(**scope,count=args.count)
        print("试卷",result["exam"],"\n解析",result["answers"],"\n试卷编号",result["exam_id"],*result["warnings"])
    except ValueError as e:
        print("未导出试卷",e)
    if args.days:
        end=(core.today()+timedelta(days=args.days)).isoformat()
        plan=study.create_review_plan(**scope,exam_date=end,daily_minutes=args.minutes)
        print("计划",plan["path"],*plan["warnings"])
    if args.cards:
        try:
            cards=study.export_flashcards(**scope,count=args.count)
            print("翻面记忆卡",cards["path"],"\nCSV",cards["csv"])
        except ValueError as e:
            print("未能生成卡片",e)
    if args.cram:
        rush=study.exam_cram(**scope,minutes=args.cram)
        print("冲刺",rush["path"],"未排入",len(rush["omitted"]),"项")


if __name__=="__main__":
    conf=Path(__file__).resolve().parent/".codex/config.toml"
    if conf.exists():
        python=Path(tomllib.loads(conf.read_text(encoding="utf-8"))["mcp_servers"]["studymind"]["command"])
        if python.exists() and python.absolute()!=Path(sys.executable).absolute():
            sys.exit(subprocess.call([str(python),str(Path(__file__).resolve()),*sys.argv[1:]]))
    main()
