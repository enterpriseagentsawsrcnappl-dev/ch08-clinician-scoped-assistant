# MCP and agent tool invocations

This sequence shows how an MCP host passes a token to the tools in `app/mcp_server.py`, which verify it before running the same `SummaryAgent` as the REST route. Inside the agent, each tool is checked against `TOOL_PERMISSIONS` in `app/tools.py` before it runs. The `audit.list` tool shows only the caller's own entries unless the privacy officer group is present.

```mermaid
sequenceDiagram
  participant H as MCP host
  participant MCP as app/mcp_server.py
  participant T as app/tools.py
  participant A as app/agent.py SummaryAgent
  participant S as app/store.py Store
  H->>MCP: visit.summary(token, patient_id)
  MCP->>T: verify_token(token)
  alt token rejected
    MCP-->>H: error
  else token accepted
    MCP->>A: summarise(identity, patient_id, visit_summary)
    loop check_access, get_visit_notes, write_audit
      A->>A: _call(tool), denied if scope missing
      A->>T: run tool
      T->>S: read or write
    end
    A-->>MCP: status, summary or reason, trace
    MCP-->>H: result
  end
  H->>MCP: audit.list(token)
  MCP->>T: verify_token, then read audit entries
  MCP-->>H: caller's entries, or all for the privacy officer group
```
