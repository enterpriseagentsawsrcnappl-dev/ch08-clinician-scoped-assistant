# Architecture: clinician-scoped visit-summary assistant

This diagram shows how the verified identity, the session check, the care-team access check and the scoped summary agent fit together. The REST routes in `app/main.py` and the MCP server in `app/mcp_server.py` both verify the bearer token in `app/tools.py` before any note is read. The Amazon Cognito, Verified Permissions, KMS and Bedrock parts are represented in code or not called; the offline token check uses a local secret and is for tests and the demo only.

```mermaid
flowchart LR
  Clinician["Clinician, Authorization Bearer token and X-Session-Id"] --> API["app/main.py REST routes"]
  MCPHost["MCP host, passes token"] --> MCP["app/mcp_server.py FastMCP tools"]
  API --> Verify["app/tools.py verify_token and touch_session"]
  MCP --> Verify
  API --> Agent["app/agent.py SummaryAgent"]
  MCP --> Agent
  Agent --> Access["check_access, care-team rule"]
  Agent --> Role["role_for, frozen AgentRole"]
  Agent --> Notes["get_visit_notes, scoped by role"]
  Agent --> Model["app/llm.py SummaryModel"]
  Agent --> Audit["write_audit"]
  Verify --> Store["app/store.py Store"]
  Access --> Store
  Role --> Store
  Notes --> Store
  Audit --> Store
  Model --> Offline["OfflineModel, local summary"]
  Model --> Bedrock["BedrockModel, not called"]
  Store --> Postgres["PostgresStore, local stand-in for DynamoDB"]
  Store --> Memory["MemoryStore, tests and demo"]
```
