"""The HTTP API for the web app (stage 6): the streaming chat and the health check.

It runs the same agent as `make chat`, in the same process: no HTTP hop between the API
and the agent or the services. Stage 7 adds the list endpoints next to these.
"""
