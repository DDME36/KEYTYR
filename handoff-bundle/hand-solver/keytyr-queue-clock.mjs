// The queue runs one build at a time. Use a monotonic clock between server
// samples so delayed callbacks (e.g. a background tab) don't lose seconds.
export function syncQueueClock(previous, job, now) {
  if (!job || job.stale) return null;
  const same = previous?.id === job.id && previous.startedAt === job.startedAt;
  const elapsed = job.elapsedSec || 0;
  const start = same && Math.abs(now - previous.start - elapsed) < 1.5
    ? previous.start : now - elapsed;
  let end = job.etaSec > 0 ? start + elapsed + job.etaSec : null;
  // Ignore the one-second jitter from independently rounded elapsed and ETA.
  if (same && end != null && previous.end != null && previous.end > now
      && previous.step === job.stepIndex && Math.abs(previous.end - end) <= 1) {
    end = previous.end;
  }
  return { id: job.id, startedAt: job.startedAt, step: job.stepIndex, start, end };
}

export function queueTimes(clock, now, waitingSeconds) {
  const elapsed = Math.max(0, Math.floor(now - clock.start));
  const remaining = clock.end == null ? 0 : Math.max(0, Math.round(clock.end - clock.start) - elapsed);
  return { elapsed, remaining, total: remaining ? remaining + waitingSeconds : null };
}
