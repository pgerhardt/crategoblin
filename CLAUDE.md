# Working on crategoblin

- Build plan: https://claude.ai/artifact/196Hy7vqXb9dT6rqnyfher. Build milestones in order.
- Every pipeline change is judged by `cg eval` against `eval/truth/`. Log runs with `--name`.
- Run `ruff check .` and `pytest -q` before committing. Tests must not use the network; replay
  recorded fixtures.
- Decode video only through `crategoblin.video.decode` (handles rotation and HDR tone mapping).
- Tunable numbers go in `config.toml`, not in code. Secrets go in `.env`, never in git.
- Local models first; Claude API only as fallback, with the per-video cost cap enforced.
