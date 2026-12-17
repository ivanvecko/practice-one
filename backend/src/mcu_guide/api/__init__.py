"""The HTTP API for the web app: the streaming chat and the health check (stage 6), and the
list endpoints behind the list pages (stage 7).

It runs the same agent and the same service layer as the terminal commands, in the same
process: no HTTP hop between the API and the agent or the services.
"""
