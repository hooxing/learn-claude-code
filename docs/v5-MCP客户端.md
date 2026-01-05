# v5: 异步 MCP - 连接外部世界

v4 引入了 Skills——让模型按需加载领域知识。但更大的问题浮现：**Agent 如何与外部系统交互？**

SSH 到远程服务器？查询 PostgreSQL？创建 GitHub Issue？这些不是简单的 bash 命令——需要**协议适配**、**认证管理**、**连接池**。

这就是 **MCP (Model Context Protocol)** 解决的问题：一个开放标准，让 Agent 统一连接任意外部服务。

v5 在 v4 基础上添加完整 MCP 客户端，同时将架构异步化——这是本系列的**终章**。

## V5 新增内容

| 特性 | V4 | V5 |
|------|:--:|:--:|
| Skills | ✅ | ✅ |
| Subagent | ✅ | ✅ (异步) |
| TodoManager | ✅ | ✅ |
| edit_file | ✅ | ✅ |
| 安全检查 | ✅ | ✅ |
| **异步架构** | ❌ | ✅ |
| **MCP 客户端** | ❌ | ✅ |

## 为什么需要 MCP？

本地工具 (bash, read_file) 难以优雅处理：
- 数据库查询（连接池、认证）
- API 调用（Token、分页）
- 远程系统（SSH 会话、状态）

MCP 提供**协议层**：

```
Agent <-> MCP Client <-> stdio <-> MCP Server <-> 外部服务
         (v5 新增)              (独立进程)
```

核心洞察：**Agent 不实现集成——它连接实现集成的 Server。**

## 核心新增：MCPManager

```python
class MCPManager:
    def __init__(self):
        self.tool_router = {}  # tool_name -> (session, tool_def)

    async def load_from_config(self, config_path):
        """连接 mcp_config.json 中的所有服务器"""
        for name, conf in config.get("mcpServers", {}).items():
            await self.connect_server(name, conf["command"], ...)

    async def connect_server(self, name, command, args, env):
        """连接并动态发现工具"""
        session = ClientSession(read, write)
        result = await session.list_tools()  # 询问"你能做什么？"
        for tool in result.tools:
            self.tool_router[tool.name] = (session, tool)
```

配置文件 (`mcp_config.json`)：

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@anthropic-ai/mcp-server-filesystem", "./"]
    }
  }
}
```

## 为什么要异步？

MCP 使用双向流，需要异步 I/O：

```python
# v4: 同步
response = client.messages.create(...)  # 阻塞

# v5: 异步
response = await client.messages.create(...)  # 非阻塞
```

这个变化贯穿整个代码——包括子代理的 `run_task()`。

## 统一工具调度

```python
async def execute_tool(name, args):
    # 1. MCP 工具优先
    if name in MCP.tool_router:
        return await MCP.call_tool(name, args)

    # 2. 本地工具
    if name == "bash": return run_bash(args["command"])
    # ...
    
    # 3. Subagent (异步)
    if name == "Task":
        return await run_task(...)
```

MCP 优先意味着：如果外部服务提供更好的实现，自动使用它。

## 完整图景

v5 整合了 v0-v4 的所有概念：

| 版本 | 概念 | v5 状态 |
|------|------|---------|
| v0 | 工具循环 | ✅ 核心模式 |
| v1 | 4 个基础工具 | ✅ bash, read, write, edit |
| v2 | TodoManager | ✅ 结构化规划 |
| v3 | Subagent | ✅ 任务分解 (异步) |
| v4 | Skills | ✅ 领域专业 |
| **v5** | **MCP** | ✅ **外部连接** |

## 核心洞察

1. **协议 > 实现**：不要实现集成——连接实现集成的 Server
2. **进程隔离**：MCP Server 是独立进程，崩溃不影响 Agent
3. **动态发现**：通过编辑配置添加服务，无需改代码
4. **标准化协议**：一个 MCP Server 可被任何兼容客户端使用

## 运行 V5

```bash
pip install anthropic python-dotenv mcp

# 可选：创建 mcp_config.json 配置外部服务
python v5_mcp_agent.py
```

输出：
```
🚀 Mini Claude Code V5 (Async MCP + Full Features) at /workspace
🔌 Loading MCP config from mcp_config.json...
   ✅ [filesystem] Active. Tools: list_directory, search_files

📚 Skills: pdf, mcp-builder, code-review
🤖 Agent types: explore, code, plan
```

## 系列总结

| 版本 | 行数 | 核心洞察 |
|------|------|----------|
| v0 | ~50 | Bash + 递归 = 完整 Agent |
| v1 | ~200 | 模型是 80%，代码是循环 |
| v2 | ~300 | Todo 让规划可见 |
| v3 | ~450 | 子代理隔离上下文 |
| v4 | ~550 | Skills 注入专业 |
| **v5** | **~600** | **MCP 连接世界** |

---

**v5 是终章。**

从本地工具到外部连接。从 ~50 行到 ~600 行。每个版本都回答了一个关于 Agent 如何工作的问题。

生产级使用请参考 [Kode CLI](https://github.com/shareAI-lab/Kode)。
