#!/usr/bin/env python3
"""
v5_mcp_agent.py - Mini Claude Code: Async MCP + Full Features

V5 = The Final Chapter: Connecting to the External World

This version combines:
- Async architecture (asyncio) for MCP stream support
- MCP client (MCPManager) to connect external services
- Subagent system (Task tool) for task decomposition  
- TodoManager for structured planning
- Skills mechanism for domain expertise
- Safety checks (path security, dangerous command blocking)

Core Insight: MCP turns your agent from a local tool into a universal connector.

Usage:
    1. Create mcp_config.json (optional, see example below)
    2. python v5_mcp_agent.py

Example mcp_config.json:
    {
      "mcpServers": {
        "filesystem": {
          "command": "npx",
          "args": ["-y", "@anthropic-ai/mcp-server-filesystem", "./"]
        }
      }
    }
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from contextlib import AsyncExitStack

from dotenv import load_dotenv

# === MCP Imports ===
# pip install mcp
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from anthropic import AsyncAnthropic

load_dotenv()

# =============================================================================
# Configuration
# =============================================================================

API_KEY = os.getenv("ANTHROPIC_API_KEY")
BASE_URL = os.getenv("ANTHROPIC_BASE_URL")
MODEL = os.getenv("MODEL_NAME", "claude-sonnet-4-20250514")
WORKDIR = Path.cwd()
SKILLS_DIR = WORKDIR / "skills"
CONFIG_FILE = WORKDIR / "mcp_config.json"

# Initialize Async Client (note: AsyncAnthropic for async/await)
client = AsyncAnthropic(api_key=API_KEY, base_url=BASE_URL) if BASE_URL else AsyncAnthropic(api_key=API_KEY)


# =============================================================================
# MCP Manager - The Core Addition in V5
# =============================================================================

class MCPManager:
    """
    Manages connections to multiple MCP servers.
    
    MCP (Model Context Protocol) lets your agent connect to external services:
    - Databases (PostgreSQL, MySQL)
    - APIs (GitHub, Notion, Slack)
    - Remote systems (SSH, Kubernetes)
    
    Instead of implementing each integration, you connect to MCP servers
    that handle the protocol details. Your agent just calls tools.
    """
    
    def __init__(self):
        self.sessions = []
        self.exit_stack = AsyncExitStack()
        self.tool_router = {}  # tool_name -> (session, tool_definition)

    async def load_from_config(self, config_path: Path):
        """Read mcp_config.json and connect to all configured servers."""
        if not config_path.exists():
            print(f"ℹ️  No {config_path.name} found. Running in standalone mode.")
            return

        try:
            print(f"🔌 Loading MCP config from {config_path.name}...")
            config = json.loads(config_path.read_text())
            servers = config.get("mcpServers", {})
            
            for name, server_conf in servers.items():
                command = server_conf.get("command")
                args = server_conf.get("args", [])
                env = server_conf.get("env", None)
                
                # Merge with current env to ensure PATH works
                full_env = os.environ.copy()
                if env:
                    full_env.update(env)

                await self.connect_server(name, command, args, full_env)
                
        except Exception as e:
            print(f"❌ Error loading config: {e}")

    async def connect_server(self, name: str, command: str, args: list, env: dict):
        """Connect to a single MCP server and discover its tools."""
        print(f"   Connecting to [{name}]...")
        server_params = StdioServerParameters(command=command, args=args, env=env)

        try:
            # Establish stdio connection
            stdio_transport = await self.exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            read, write = stdio_transport
            session = await self.exit_stack.enter_async_context(
                ClientSession(read, write)
            )
            
            await session.initialize()
            
            # Dynamic tool discovery - ask the server what tools it provides
            result = await session.list_tools()
            
            # Register each tool to our router
            added_tools = []
            for tool in result.tools:
                self.tool_router[tool.name] = (session, tool)
                added_tools.append(tool.name)
            
            self.sessions.append(session)
            print(f"   ✅ [{name}] Active. Tools: {', '.join(added_tools)}")
            
        except Exception as e:
            print(f"   ❌ [{name}] Failed: {e}")

    async def get_tools_schema(self):
        """Convert MCP tools to Anthropic tool format."""
        schema = []
        for name, (_, tool) in self.tool_router.items():
            schema.append({
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema
            })
        return schema

    async def call_tool(self, name: str, arguments: dict) -> str:
        """Route tool call to the correct MCP session."""
        if name not in self.tool_router:
            return f"Error: Tool {name} not found in MCP router."
        
        session, _ = self.tool_router[name]
        try:
            result = await session.call_tool(name, arguments)
            
            # Convert MCP content to text
            text_content = []
            for content in result.content:
                if content.type == 'text':
                    text_content.append(content.text)
                elif content.type == 'image':
                    text_content.append("[Image Content]")
                elif content.type == 'resource':
                    text_content.append(f"[Resource: {content.uri}]")
            return "\n".join(text_content)
        except Exception as e:
            return f"MCP Error on {name}: {str(e)}"

    async def cleanup(self):
        """Close all MCP connections gracefully."""
        await self.exit_stack.aclose()


# Global MCP Manager
MCP = MCPManager()


# =============================================================================
# SkillLoader (from V4)
# =============================================================================

class SkillLoader:
    """Load domain expertise from SKILL.md files. See v4 for details."""
    
    def __init__(self, skills_dir: Path):
        self.skills_dir = skills_dir
        self.skills = {}
        self.load_skills()

    def parse_skill_md(self, path: Path) -> dict:
        content = path.read_text()
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", content, re.DOTALL)
        if not match:
            return None
        frontmatter, body = match.groups()
        metadata = {}
        for line in frontmatter.strip().split("\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                metadata[key.strip()] = value.strip().strip("\"'")
        if "name" not in metadata or "description" not in metadata:
            return None
        return {
            "name": metadata["name"],
            "description": metadata["description"],
            "body": body.strip(),
            "path": path,
            "dir": path.parent,
        }

    def load_skills(self):
        if not self.skills_dir.exists():
            return
        for skill_dir in self.skills_dir.iterdir():
            if not skill_dir.is_dir():
                continue
            skill_md = skill_dir / "SKILL.md"
            if skill_md.exists():
                skill = self.parse_skill_md(skill_md)
                if skill:
                    self.skills[skill["name"]] = skill

    def get_descriptions(self) -> str:
        if not self.skills:
            return "(no skills available)"
        return "\n".join(f"- {name}: {skill['description']}" for name, skill in self.skills.items())

    def get_skill_content(self, name: str) -> str:
        if name not in self.skills:
            return None
        skill = self.skills[name]
        content = f"# Skill: {skill['name']}\n\n{skill['body']}"
        
        # List available resources
        resources = []
        for folder, label in [("scripts", "Scripts"), ("references", "References"), ("assets", "Assets")]:
            folder_path = skill["dir"] / folder
            if folder_path.exists():
                files = list(folder_path.glob("*"))
                if files:
                    resources.append(f"{label}: {', '.join(f.name for f in files)}")
        
        if resources:
            content += f"\n\n**Available resources in {skill['dir']}:**\n"
            content += "\n".join(f"- {r}" for r in resources)
        
        return content

    def list_skills(self) -> list:
        return list(self.skills.keys())


SKILLS = SkillLoader(SKILLS_DIR)


# =============================================================================
# Agent Type Registry (from V3)
# =============================================================================

AGENT_TYPES = {
    "explore": {
        "description": "Read-only agent for exploring code, finding files, searching",
        "tools": ["bash", "read_file"],
        "prompt": "You are an exploration agent. Search and analyze, but never modify files. Return a concise summary.",
    },
    "code": {
        "description": "Full agent for implementing features and fixing bugs",
        "tools": "*",
        "prompt": "You are a coding agent. Implement the requested changes efficiently.",
    },
    "plan": {
        "description": "Planning agent for designing implementation strategies",
        "tools": ["bash", "read_file"],
        "prompt": "You are a planning agent. Analyze the codebase and output a numbered implementation plan. Do NOT make changes.",
    },
}


def get_agent_descriptions() -> str:
    return "\n".join(f"- {name}: {cfg['description']}" for name, cfg in AGENT_TYPES.items())


# =============================================================================
# TodoManager (from V2)
# =============================================================================

class TodoManager:
    """Task list with constraints. Only one item can be in_progress at a time."""

    def __init__(self):
        self.items = []

    def update(self, items: list) -> str:
        validated = []
        in_progress = 0

        for i, item in enumerate(items):
            content = str(item.get("content", "")).strip()
            status = str(item.get("status", "pending")).lower()
            active = str(item.get("activeForm", "")).strip()

            if not content or not active:
                raise ValueError(f"Item {i}: content and activeForm required")
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"Item {i}: invalid status")
            if status == "in_progress":
                in_progress += 1

            validated.append({"content": content, "status": status, "activeForm": active})

        if in_progress > 1:
            raise ValueError("Only one task can be in_progress")

        self.items = validated[:20]
        return self.render()

    def render(self) -> str:
        if not self.items:
            return "No todos."
        lines = []
        for t in self.items:
            mark = "[x]" if t["status"] == "completed" else \
                   "[>]" if t["status"] == "in_progress" else "[ ]"
            lines.append(f"{mark} {t['content']}")
        done = sum(1 for t in self.items if t["status"] == "completed")
        return "\n".join(lines) + f"\n({done}/{len(self.items)} done)"


TODO = TodoManager()


# =============================================================================
# Tool Definitions
# =============================================================================

BASE_TOOLS = [
    {
        "name": "bash",
        "description": "Run shell command.",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
    {
        "name": "read_file",
        "description": "Read file contents.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "limit": {"type": "integer", "description": "Max lines to read"}
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Write to file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"}
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace text in file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "TodoWrite",
        "description": "Update task list.",
        "input_schema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "content": {"type": "string"},
                            "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                            "activeForm": {"type": "string"},
                        },
                        "required": ["content", "status", "activeForm"],
                    },
                }
            },
            "required": ["items"],
        },
    },
]

TASK_TOOL = {
    "name": "Task",
    "description": f"Spawn a subagent for a focused subtask.\n\nAgent types:\n{get_agent_descriptions()}",
    "input_schema": {
        "type": "object",
        "properties": {
            "description": {"type": "string", "description": "Short task description (3-5 words)"},
            "prompt": {"type": "string", "description": "Detailed instructions for the subagent"},
            "agent_type": {"type": "string", "enum": list(AGENT_TYPES.keys())},
        },
        "required": ["description", "prompt", "agent_type"],
    },
}

SKILL_TOOL = {
    "name": "Skill",
    "description": f"""Load a skill to gain specialized knowledge.

Available skills:
{SKILLS.get_descriptions()}

Use IMMEDIATELY when a task matches a skill description.""",
    "input_schema": {
        "type": "object",
        "properties": {"skill": {"type": "string", "description": "Name of the skill to load"}},
        "required": ["skill"],
    },
}

ALL_TOOLS = BASE_TOOLS + [TASK_TOOL, SKILL_TOOL]


def get_tools_for_agent(agent_type: str) -> list:
    """Filter tools based on agent type permissions."""
    allowed = AGENT_TYPES.get(agent_type, {}).get("tools", "*")
    if allowed == "*":
        return BASE_TOOLS
    return [t for t in BASE_TOOLS if t["name"] in allowed]


# =============================================================================
# Tool Implementations
# =============================================================================

def safe_path(p: str) -> Path:
    """Ensure path stays within workspace (security)."""
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"Path escapes workspace: {p}")
    return path


def run_bash(cmd: str) -> str:
    """Execute shell command with safety checks."""
    if any(d in cmd for d in ["rm -rf /", "sudo", "shutdown"]):
        return "Error: Dangerous command blocked"
    try:
        r = subprocess.run(cmd, shell=True, cwd=WORKDIR, capture_output=True, text=True, timeout=60)
        return ((r.stdout + r.stderr).strip() or "(no output)")[:50000]
    except Exception as e:
        return f"Error: {e}"


def run_read(path: str, limit: int = None) -> str:
    try:
        lines = safe_path(path).read_text().splitlines()
        if limit:
            lines = lines[:limit]
        return "\n".join(lines)[:50000]
    except Exception as e:
        return f"Error: {e}"


def run_write(path: str, content: str) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content)
        return f"Wrote {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error: {e}"


def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        fp = safe_path(path)
        text = fp.read_text()
        if old_text not in text:
            return f"Error: Text not found in {path}"
        fp.write_text(text.replace(old_text, new_text, 1))
        return f"Edited {path}"
    except Exception as e:
        return f"Error: {e}"


def run_todo(items: list) -> str:
    try:
        return TODO.update(items)
    except Exception as e:
        return f"Error: {e}"


def run_skill(skill_name: str) -> str:
    content = SKILLS.get_skill_content(skill_name)
    if content is None:
        available = ", ".join(SKILLS.list_skills()) or "none"
        return f"Error: Unknown skill '{skill_name}'. Available: {available}"
    
    return f"""<skill-loaded name="{skill_name}">
{content}
</skill-loaded>

Follow the instructions in the skill above to complete the user's task."""


async def run_task(description: str, prompt: str, agent_type: str) -> str:
    """Execute a subagent task (async version)."""
    if agent_type not in AGENT_TYPES:
        return f"Error: Unknown agent type '{agent_type}'"

    config = AGENT_TYPES[agent_type]
    sub_system = f"""You are a {agent_type} subagent at {WORKDIR}.

{config["prompt"]}

Complete the task and return a clear, concise summary."""

    sub_tools = get_tools_for_agent(agent_type)
    sub_messages = [{"role": "user", "content": prompt}]

    print(f"  [{agent_type}] {description}")
    start = time.time()
    tool_count = 0

    while True:
        response = await client.messages.create(
            model=MODEL,
            system=sub_system,
            messages=sub_messages,
            tools=sub_tools,
            max_tokens=8000,
        )

        if response.stop_reason != "tool_use":
            break

        tool_calls = [b for b in response.content if b.type == "tool_use"]
        results = []

        for tc in tool_calls:
            tool_count += 1
            output = await execute_tool(tc.name, tc.input)
            results.append({"type": "tool_result", "tool_use_id": tc.id, "content": output})

            elapsed = time.time() - start
            sys.stdout.write(f"\r  [{agent_type}] {description} ... {tool_count} tools, {elapsed:.1f}s")
            sys.stdout.flush()

        sub_messages.append({"role": "assistant", "content": response.content})
        sub_messages.append({"role": "user", "content": results})

    elapsed = time.time() - start
    sys.stdout.write(f"\r  [{agent_type}] {description} - done ({tool_count} tools, {elapsed:.1f}s)\n")

    for block in response.content:
        if hasattr(block, "text"):
            return block.text

    return "(subagent returned no text)"


# =============================================================================
# Unified Tool Execution (Async)
# =============================================================================

async def execute_tool(name: str, args: dict) -> str:
    """
    Unified tool dispatcher: MCP -> Local -> Subagent -> Skill
    
    MCP tools take priority - if an external service provides a tool,
    use it instead of local implementation.
    """
    
    # 1. Check MCP Router first
    if name in MCP.tool_router:
        return await MCP.call_tool(name, args)

    # 2. Local tools
    if name == "bash":
        return run_bash(args["command"])
    if name == "read_file":
        return run_read(args["path"], args.get("limit"))
    if name == "write_file":
        return run_write(args["path"], args["content"])
    if name == "edit_file":
        return run_edit(args["path"], args["old_text"], args["new_text"])
    if name == "TodoWrite":
        return run_todo(args["items"])
    
    # 3. Subagent (async)
    if name == "Task":
        return await run_task(args["description"], args["prompt"], args["agent_type"])
    
    # 4. Skill
    if name == "Skill":
        return run_skill(args["skill"])
    
    return f"Unknown tool: {name}"


# =============================================================================
# Agent Loop (Async)
# =============================================================================

SYSTEM_PROMPT = f"""You are a versatile coding agent at {WORKDIR}.

Tools available: Local tools + External MCP tools + Skills + Subagents.

**Skills** (load with Skill tool):
{SKILLS.get_descriptions()}

**Subagents** (spawn with Task tool):
{get_agent_descriptions()}

Rules:
1. Use Skill tool to load expert knowledge when task matches a skill.
2. Use Task tool for subtasks needing focused exploration or implementation.
3. If an MCP tool is available, prefer it over bash for that service.
4. Use TodoWrite to track multi-step work.
5. Be concise. Summarize what changed when done."""


async def agent_loop(messages: list):
    """Main agent loop with dynamic MCP tool discovery."""
    
    # Combine local tools with dynamically discovered MCP tools
    mcp_tool_defs = await MCP.get_tools_schema()
    all_tools = ALL_TOOLS + mcp_tool_defs

    print("   (Thinking...)")
    
    try:
        response = await client.messages.create(
            model=MODEL,
            system=SYSTEM_PROMPT,
            messages=messages,
            tools=all_tools,
            max_tokens=8000,
        )
    except Exception as e:
        print(f"API Error: {e}")
        return

    # Handle text output
    for block in response.content:
        if hasattr(block, "text"):
            print(f"\n🤖 {block.text}")

    if response.stop_reason != "tool_use":
        messages.append({"role": "assistant", "content": response.content})
        return

    # Handle tool calls
    tool_results = []
    messages.append({"role": "assistant", "content": response.content})

    for block in response.content:
        if block.type == "tool_use":
            # Different display for different tool types
            if block.name == "Task":
                print(f"\n> Task: {block.input.get('description', 'subtask')}")
            elif block.name == "Skill":
                print(f"\n> Loading skill: {block.input.get('skill', '?')}")
            else:
                print(f"\n🛠️  Call: {block.name}")
            
            result = await execute_tool(block.name, block.input)
            
            # Display output (truncated)
            if block.name == "Skill":
                print(f"  Skill loaded ({len(result)} chars)")
            elif block.name != "Task":
                display = result[:200] + "..." if len(result) > 200 else result
                print(f"   Ret: {display}")

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result
            })

    messages.append({"role": "user", "content": tool_results})
    
    # Continue until done
    await agent_loop(messages)


# =============================================================================
# Main Entry Point
# =============================================================================

async def main():
    print(f"🚀 Mini Claude Code V5 (Async MCP + Full Features) at {WORKDIR}")
    
    # Initialize MCP connections from config
    await MCP.load_from_config(CONFIG_FILE)
    
    print(f"\n📚 Skills: {', '.join(SKILLS.list_skills()) or 'none'}")
    print(f"🤖 Agent types: {', '.join(AGENT_TYPES.keys())}")
    print("\n💡 Type 'exit' to quit. Enter your request:")
    
    history = []

    try:
        while True:
            user_input = input("\nYou: ").strip()
            
            if not user_input or user_input.lower() in ("exit", "quit", "q"):
                break
            
            history.append({"role": "user", "content": user_input})
            await agent_loop(history)
            
    except KeyboardInterrupt:
        print("\nSee you!")
    finally:
        print("\n🔌 Shutting down MCP connections...")
        await MCP.cleanup()


if __name__ == "__main__":
    # Windows async compatibility
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())