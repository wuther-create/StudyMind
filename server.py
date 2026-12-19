"""StudyMind 本地 MCP 入口。"""
from core import mcp
import quiz
import study

if __name__ == "__main__":
    mcp.run(transport="stdio")
