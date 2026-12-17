"""The service layer: the one place that reads the catalog (titles, characters, actors,
Wikipedia chunks) for the rest of the app.

The agent's tools call these functions in-process (stage 3), and so do the REST endpoints
(stages 6 and 7), so both answer from the same queries. `lists.py` serves only the list
pages; the tools use the other modules.

Each function takes a Session the caller owns and returns frozen dataclasses (like Swift
structs with only `let` properties), never ORM objects. Expected problems, such as an
unknown or ambiguous name, raise `QueryError` with a message written for a person or the
agent.
"""
