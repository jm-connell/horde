"""Quality evals for Horde's AI features.

A golden set of made-up videos and queries with known right answers
(``data/``), run through the real search and summary code. Model answers are
recorded once from a live provider (``cassettes/``) and replayed in CI, where
the scores must equal the committed ``baselines/``.

Run from ``backend/``: ``python -m evals --help``. Guide:
``docs/development/ai-evals.md``.
"""
