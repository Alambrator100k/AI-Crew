"""AI Crew - a manager/worker router over free LLM tiers.

The manager (an agent or a human) assigns a task with a role. The router picks
the best free model for that role, runs it, and can hand the draft to a second,
different provider for review. Every call is recorded in a local ledger.
"""

__version__ = "0.1.0"