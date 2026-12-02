"""The service layer: the one place that reads the catalog (titles, characters, actors,
Wikipedia chunks) for the rest of the app.

The agent's tools call these functions in-process now (stage 3), and the REST endpoints
will call the same ones in stage 7, so both always answer from the same queries.

Each function takes a Session the caller owns and returns frozen dataclasses (like Swift
structs with only `let` properties), never ORM objects. Expected problems, such as an
unknown or ambiguous name, raise `QueryError` with a message written for a person or the
agent.
"""
