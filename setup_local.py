"""只配置当前解压目录，不改全局设置。"""
from pathlib import Path
import subprocess
import sys
import json
import tomllib
import os

BASE=Path(__file__).resolve().parent


def configure(python):
    file=BASE/".codex/config.toml"
    file.parent.mkdir(exist_ok=True)
    config="[mcp_servers.studymind]\ncommand = "+json.dumps(str(python),ensure_ascii=False)+\
           "\nargs = ["+json.dumps(str(BASE/"server.py"),ensure_ascii=False)+"]\nstartup_timeout_sec = 30\ntool_timeout_sec = 180\n"
    before=file.read_text(encoding="utf-8") if file.exists() else ""
    if before and "studymind" in tomllib.loads(before).get("mcp_servers",{}):
        if before==config:
            print("项目配置已就绪")
            return
        print("已有 studymind 配置，未覆盖。请核对以下项目配置：\n"+config)
        return
    tomllib.loads(before+"\n"+config)
    file.write_text((before+"\n" if before else "")+config,encoding="utf-8")
    print("已写入",file)


if __name__=="__main__":
    env=BASE/".venv"
    exe=env/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    if not exe.exists():
        subprocess.run([sys.executable,"-m","venv",str(env)],check=True)
    subprocess.run([str(exe),"-m","pip","install","-r",str(BASE/"requirements.txt")],check=True)
    subprocess.run([str(exe),str(BASE/"check_demo.py")],check=True)
    configure(exe)
