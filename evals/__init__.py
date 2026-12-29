"""Evaluation harness for AI SQL Analyst.

Measures success rate, safety, cost and latency of the real LangGraph agent
against a throwaway PostgreSQL database, and fails CI on regressions.

Only `evals/adapter.py` imports the agent (`backend.*`).
"""
__version__ = "1.0.0"
