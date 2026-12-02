"""`desk office`: a local web app that is the fund's trading office (paper trading only).

Modules: marketdata (clock + free Yahoo quotes/bars), journal (SQLite log), paper (broker
adapter interface + persistent paper broker), riskgate (pre-trade fund checks), engine (the
live loop tying data, strategy, stops, alerts and journal together), lab (strategy lab and
presets), server (FastAPI + SSE + static UI).
"""
