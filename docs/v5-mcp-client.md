# v5: Async MCP - Connecting to the External World

v4 introduced Skills—letting the model load domain expertise on demand. But a bigger question emerges: **How does an agent interact with external systems?**

SSH to remote servers? Query PostgreSQL? Create GitHub issues? These aren't simple bash commands—they require **protocol adaptation**, **auth management**, and **connection pooling**.

This is what **MCP (Model Context Protocol)** solves: an open standard for agents to connect to any external service uniformly.

v5 adds a complete MCP client to v4's foundation, while converting the entire architecture to async—the **final chapter** of this series.

## What's New in V5

| Feature | V4 | V5 |
|---------|:--:|:--:|
| Skills | ✅ | ✅ |
| Subagents | ✅ | ✅ (async) |
| TodoManager | ✅ | ✅ |
| edit_file | ✅ | ✅ |
| Safety checks | ✅ | ✅ |
| **Async architecture** | ❌ | ✅ |
| **MCP client** | ❌ | ✅ |

## Why MCP?

Local tools (bash, read_file) can't elegantly handle:
- Database queries (connection pools, auth)
- API calls (tokens, pagination)
- Remote systems (SSH sessions, state)

MCP provides a **protocol layer**:

```
Agent <-> MCP Client <-> stdio <-> MCP Server <-> External Service
         (v5 adds)              (separate process)
```

Key insight: **The agent doesn't implement integrations—it connects to servers that do.**

## Core Addition: MCPManager

```python
class MCPManager:
    def __init__(self):
        self.tool_router = {}  # tool_name -> (session, tool_def)

    async def load_from_config(self, config_path):
        """Connect to all servers in mcp_config.json"""
        for name, conf in config.get("mcpServers", {}).items():
            await self.connect_server(name, conf["command"], ...)

    async def connect_server(self, name, command, args, env):
        """Connect and discover tools dynamically"""
        session = ClientSession(read, write)
        result = await session.list_tools()  # Ask "what can you do?"
        for tool in result.tools:
            self.tool_router[tool.name] = (session, tool)
```

Configuration (`mcp_config.json`):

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

## Why Async?

MCP uses bidirectional streams. This requires async I/O:

```python
# v4: Synchronous
response = client.messages.create(...)  # Blocks

# v5: Asynchronous  
response = await client.messages.create(...)  # Non-blocking
```

This change propagates everywhere—including `run_task()` for subagents.

## Unified Tool Dispatch

```python
async def execute_tool(name, args):
    # 1. MCP tools take priority
    if name in MCP.tool_router:
        return await MCP.call_tool(name, args)

    # 2. Local tools
    if name == "bash": return run_bash(args["command"])
    # ...
    
    # 3. Subagent (async)
    if name == "Task":
        return await run_task(...)
```

MCP priority means: if an external service provides a better implementation, use it automatically.

## The Complete Picture

v5 combines everything from v0-v4:

| Version | Concept | v5 Status |
|---------|---------|-----------|
| v0 | Tool loop | ✅ Core pattern |
| v1 | 4 base tools | ✅ bash, read, write, edit |
| v2 | TodoManager | ✅ Structured planning |
| v3 | Subagents | ✅ Task decomposition (async) |
| v4 | Skills | ✅ Domain expertise |
| **v5** | **MCP** | ✅ **External connections** |

## Key Insights

1. **Protocol > Implementation**: Don't implement integrations—connect to servers that do
2. **Process isolation**: MCP servers are separate processes; crashes don't affect the agent
3. **Dynamic discovery**: Add services by editing config, not code
4. **Standardized protocol**: One MCP server works with any compatible client

## Running V5

```bash
pip install anthropic python-dotenv mcp

# Optional: create mcp_config.json for external services
python v5_mcp_agent.py
```

Output:
```
🚀 Mini Claude Code V5 (Async MCP + Full Features) at /workspace
🔌 Loading MCP config from mcp_config.json...
   ✅ [filesystem] Active. Tools: list_directory, search_files

📚 Skills: pdf, mcp-builder, code-review
🤖 Agent types: explore, code, plan
```

## Series Summary

| Version | Lines | Core Insight |
|---------|-------|--------------|
| v0 | ~50 | Bash + recursion = complete agent |
| v1 | ~200 | Model is 80%, code is the loop |
| v2 | ~300 | Todo makes planning explicit |
| v3 | ~450 | Subagents isolate context |
| v4 | ~550 | Skills inject expertise |
| **v5** | **~600** | **MCP connects to the world** |

---

**v5 is the final chapter.**

From local tools to external connections. From ~50 lines to ~600. Each version answered one question about how agents work.

For production use, see [Kode CLI](https://github.com/shareAI-lab/Kode).
