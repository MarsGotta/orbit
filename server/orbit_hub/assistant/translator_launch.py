"""The environment that tells an orbit-mcp whom it serves.

The hub sets these variables when it starts the translator for an agent, and
the translator reads them (`orbit_mcp.config`). Hermes starts its own
orbit-mcp, with the ones its operator writes in the profile.
"""

# The translator's own TOML; without it, its default path.
CONFIG_VARIABLE = "ORBIT_MCP_CONFIG"
# Which agent this translator serves, by the id `[[agents]]` fixes; without
# it, the default agent.
AGENT_VARIABLE = "ORBIT_MCP_AGENT"
# The Mac whose conversations this translator serves, by its id: the hub sets
# it when it starts orbit-mcp for one Mac's connection, and a tool that names
# no Mac uses that one, the Mac the person writes from. Without it (Hermes
# starts its own orbit-mcp for every Mac) the translator chooses one itself
# (`orbit_mcp.devices.device_selection`). A device id is at most 128
# characters (`bridge_route.BridgeRequest.device_id`).
DEVICE_VARIABLE = "ORBIT_MCP_DEVICE"
