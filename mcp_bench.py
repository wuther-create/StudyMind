"""以同一个 STDIO 客户端测量可复现的中等规模学习库。只对临时副本写入。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json,asyncio,shutil,time,statistics
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

async def run(src,folder):
    for fn in ("core.py","server.py","library.py","render.py","quiz.py","study.py"):
        shutil.copyfile(src/fn, folder/fn)
    topics=["虚拟地址","页表缓存","中断处理","进程状态","优先级","系统调用","进程管理","文件系统","设备管理","内存管理"]
    file=folder/"教材.md"
    file.write_text("".join(f"## 第{i}节 {topics[i%10]}\n"+f"第{i}节。"+
        ("学生先记录关键定义，标出典型场景，再根据原文分析处理流程，与上节比较。"*9)+
        f"本节重点为{topics[i%10]}，例题编号 T{i:05}。\n" for i in range(1000)),encoding="utf8")
    with (folder/"service.log").open("w") as err:
        params=StdioServerParameters(command=sys.executable,args=[str(folder/"server.py")],cwd=folder,env={"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"})
        async with stdio_client(params,errlog=err) as (rx,tx),ClientSession(rx,tx) as c:
            await c.initialize()
            tools=(await c.list_tools()).tools
            summary={"tools":len(tools),"structured_schemas":sum(t.outputSchema is not None for t in tools),
                     "annotations":sum(t.annotations is not None for t in tools)}
            async def call(tool,**args):
                r=await c.call_tool(tool,args)
                if r.isError: raise RuntimeError(r.content)
                return r.structuredContent or json.loads(r.content[0].text)
            scope={"course":"测速"}
            summary["chunks"]=(await call("import_materials",**scope,path=str(file)))["chunks"]
            assert summary["chunks"]==1000
            for tool in ("search_notes","get_knowledge_tree","analyze_materials"):
                durations=[]
                for i in range(11):
                    args=dict(query=topics[i%10],limit=4) if tool=="search_notes" else dict(offset=40*(i%10),limit=10)
                    start=time.perf_counter()
                    r=await call(tool,**scope,**args)
                    ms=round(1000*(time.perf_counter()-start),2)
                    if i: durations.append(ms)
                    else: summary[tool+"_first_ms"]=ms
                    if tool=="search_notes": assert len(r["hits"])==4 and all(topics[i%10] in h['chapter'] for h in r['hits'])
                    else: assert r["total"]==1000
                summary[tool+"_median_ms"]=round(statistics.median(durations),2)
            print(json.dumps(summary,ensure_ascii=False))

if __name__=="__main__":
    with TemporaryDirectory(prefix="studymind-bench-") as d:
        asyncio.run(run(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent,Path(d)))
