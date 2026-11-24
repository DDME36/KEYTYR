# Piano goal usage policy

User instruction: continue piano work, read the account's five-hour quota before each work round, and when remaining quota is at most 25%, save code/results/handoff notes and pause the goal to reserve approximately 20%.

Read the current quota through `mcp__codex_app.get_usage_limits`. Prefer `rateLimitsByLimitId.codex.primary`, and verify `windowDurationMins == 300`. `usedPercent` is consumed percentage; remaining percentage is `max(0, 100-usedPercent)`. Missing data is unknown, not zero. Limits are account-wide and another chat can change them.

At 25% remaining or lower, start no new experiment. Preserve completed outputs, live-job identifiers/logs, pending/rejected results and the next concrete step. Then call `update_goal(status="paused")`; this conditional pause is explicitly authorized by the user. Do not mark the piano goal complete merely because the quota threshold has been reached.

This is a polling policy, not an account spending lock. It cannot guarantee an exact 20% reserve. The previous goal was cleared by the user; the current goal is the quota-controlled instruction above.

## Current technical checkpoint

Start with `handoff-bundle/hand-solver/EXPERIMENTS-2026-11-11.md` and the most recent QP continuation entry. Original production motions remain in `hand-solver/out/`. New LP/QP trajectory experiments are isolated in `out-trajectory-*`; do not confuse them with the earlier six-pass contact-only replay.

Latest application checkpoint: main hand-workshop now supports five cached hand/key/audio phrases; generic MIDI still has audio/keys only. Main browser pose/key/seek/hash-rejection checks, audio regression and cached-hand video export passed. Fresh corpus is terminal with thirteen reports (eleven physical passes) and one solver error. The only current long calculation is checkpoint recovery, exec session 61278, log `%TEMP%/piano-qp-resumed-budget120.log`; inspect `hand-solver/out-trajectory-qp-resumed/LIVE-JOB.json` and real process state before restarting. Last quota checkpoint: 26% remaining. Preserve this job/log/checkpoint state when the pause threshold is reached.
