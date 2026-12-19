"""在本次命令行会话中显式加载项目服务，不改用户全局 MCP 配置。"""
from pathlib import Path
import json
import sys
import shutil
import subprocess
import tomllib


def main():
    here=Path(__file__).resolve().parent
    file=here/".codex/config.toml"
    if not file.is_file():
        sys.exit("请先运行 python setup_local.py")
    config=tomllib.loads(file.read_text(encoding="utf-8"))["mcp_servers"]["studymind"]
    if not Path(config["command"]).is_file() or Path(config["args"][0]).resolve()!=here/"server.py":
        sys.exit("请先核对项目配置中的 Python 与 server.py 路径")
    exe=shutil.which("codex")
    if not exe:
        sys.exit("未发现 Codex CLI。可以用受信任的 Codex 项目打开本目录，或运行 quickstart.py。")
    args=[exe]
    for key in ("command","args","startup_timeout_sec","tool_timeout_sec"):
        if key in config:
            args+=["-c","mcp_servers.studymind."+key+"="+json.dumps(config[key],ensure_ascii=False)]
    if sys.argv[1:]==["--check"]:
        args+=["mcp","get","studymind","--json"]
    elif sys.argv[1:]:
        sys.exit("用法：python start_codex.py [--check]")
    sys.exit(subprocess.call(args,cwd=here))


if __name__=="__main__":
    main()
