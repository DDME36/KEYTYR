// A released emitter stops producing light; its existing trail keeps travelling.
export function trailWindow(time, on, off, length, lifetime) {
  const speed = length / lifetime;
  return {
    start: Math.max(0, (time - off) * speed),
    end: Math.min(length, Math.max(0, (time - on) * speed)),
    speed,
  };
}

export function noteEnvelope(time, on, off, release = .42) {
  if (time < on) return 0;
  const attack = 1 - Math.exp(-(time - on) / .055);
  return attack * Math.exp(-Math.max(0, time - off) / release);
}
