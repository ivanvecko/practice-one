"""The eval: run a fixed set of questions through the real agent and score the answers.

`mcu-guide eval` (`make eval`) does this. One run of one question goes through:

1. `questions.py` reads `backend/evals/questions.yaml`: each question, its expected facts,
   and optionally the tools and sources it should use and earlier turns of a conversation.
2. `run.py` asks the question with the same loop `mcu-guide chat` uses, and records what
   happened (`records.py`): every tool call with the result the model saw, the answer,
   the sources and the timings.
3. `grade.py` scores the answer: the facts (`facts.py`), and four grounding checks, among
   them names no tool returned (`names.py`).
4. `report.py` prints the tables and saves everything as JSON in `backend/evals/results/`.

The scores show how well the agent answers; the grounding flags show whether the answer
came from the tools or from the model's memory. Both are needed: a right answer from
memory is luck, not grounding.
"""
