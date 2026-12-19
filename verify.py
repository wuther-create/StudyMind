"""V2.2 完整本地验收入口。运行临时副本，不接触正式学习库。"""
import json, sys, tomllib, os, subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parent
config=ROOT/".codex/config.toml"
python=sys.executable
if config.exists():
    python=tomllib.loads(config.read_text(encoding="utf8"))["mcp_servers"]["studymind"]["command"]
elif (ROOT/".venv").is_dir():
    python=str(ROOT/".venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python"))
env={**os.environ,"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"}
def run(script,*args):
    p=subprocess.run([python,str(ROOT/script),*args],cwd=ROOT,env=env,
                     capture_output=True,text=True,encoding="utf8",errors="replace")
    if p.returncode:
        print(p.stdout)
        print(p.stderr,file=sys.stderr)
        sys.exit(p.returncode)
    return p.stdout
if __name__=="__main__":
    print("1/5 课件与学习状态回归",flush=True)
    print(run("check_demo.py").strip().splitlines()[-1])
    print("2/5 V2.0 原始扩展测试",flush=True)
    results=json.loads(run("test_original.py",str(ROOT)))
    print(f"通过 {results['passed']}/{results['total']}，口语问题前三条命中 {results['top3']['plain']}/10")
    print("3/5 Skill 工作流与 MCP 工具调用",flush=True)
    flow=json.loads(run("test_workflows.py"))
    print(f"通过 {len(flow['workflows'])} 组流程，实际调用 {flow['tools_called']} 个工具，跨学科首条命中 {flow['subject_top1']}/5")
    print("4/5 MCP 接口与数据隔离",flush=True)
    print(run("test_mcp.py").strip())
    print("5/5 V2.2 考纲、今日复习与计划重排",flush=True)
    checks=json.loads(run("test_v22.py"))
    print(f"通过 {len(checks)} 项 V2.2 专项测试。")
    print("以上为本地接口与工作流验收，未调用在线模型。")
