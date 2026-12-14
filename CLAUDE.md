# Working on crategoblin

- Build plan: https://claude.ai/artifact/196Hy7vqXb9dT6rqnyfher. Build milestones in order.
- Every pipeline change is judged by `cg eval` against `eval/truth/`. Log runs with `--name`.
- Run `ruff check .` and `pytest -q` before committing. Tests must not use the network; replay
  recorded fixtures.
- Decode video only through `crategoblin.video.decode` (handles rotation and HDR tone mapping).
  It holds one of [video] max_ffmpeg box-wide slots; run bulk jobs with `cg guard --`
  (docs/incident-2026-12-13-oom.md).
- Tunable numbers go in `config.toml`, not in code. Secrets go in `.env`, never in git.
- Local models first; Claude API only as fallback, with the per-video cost cap enforced.
- The live app runs from `main` in the main checkout (systemd user unit `crategoblin-web`,
  see docs/deploy.md). Back up `data/web/jobs.db` before restarting it; never run work
  there while a job is uploading or running.
- Record decisions and measurements in `docs/` (latest: docs/overnight-2026-12-13.md).
