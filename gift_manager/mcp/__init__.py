"""MCP (Model Context Protocol) endpoint that lets AI agents read a user's data.

The endpoint is a stateless Django view (``views.py``) speaking the handshake-era Streamable
HTTP transport, authenticated by per-client bearer tokens (``tokens.py``). Its tools
(``tools.py``) are read-only and go through ``accessible_by`` like the web views.
"""
