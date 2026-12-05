"""acko-owe-data MCP server: one shared, guarded endpoint for the discovery
tools every journey-mapping agent needs (read-only BigQuery, read-only GitHub,
and the journey-output validator). Credentials live only in the environment
of the machine or deployment that runs this server - never in the repo."""
