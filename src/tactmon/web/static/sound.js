/* Warning beeps (WebAudio, no audio files).
 * Browser autoplay policy: an AudioContext starts suspended until a user gesture, so
 * Sound.unlock() is called from the first click/key press (always happens: "Bắt đầu ca",
 * "Start"...). Chromium kiosk additionally runs with --autoplay-policy=no-user-gesture-required.
 *
 * Pattern (per position, driven by alert level changes in app.js):
 *   orange  -> one soft beep when entering
 *   red     -> 3 quick beeps, repeated every 2 s
 *   overdue -> 4 higher quick beeps, repeated every 3 s
 * Break / hold / idle are silent. Every beep has an on-screen reason (the coloured bar). */
window.Sound = (function () {
  let ctx = null;
  let enabled = true;
  let volume = 0.6;
  let muted = false;

  function unlock() {
    try {
      if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
      if (ctx.state === "suspended") ctx.resume();
    } catch (e) { /* no audio device: stay silent */ }
  }

  function tone(freq, startOffset, dur, gain) {
    if (!ctx || ctx.state !== "running") return;
    const t0 = ctx.currentTime + startOffset;
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = freq;
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(Math.max(0.001, gain * volume), t0 + 0.015);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(g).connect(ctx.destination);
    osc.start(t0);
    osc.stop(t0 + dur + 0.02);
  }

  const active = () => enabled && !muted;
  const patterns = {
    orange: () => tone(660, 0, 0.16, 0.35),
    red: () => { for (let i = 0; i < 3; i++) tone(880, i * 0.17, 0.11, 0.6); },
    overdue: () => { for (let i = 0; i < 4; i++) tone(1040, i * 0.14, 0.09, 0.8); },
  };

  return {
    unlock,
    configure(opts) { if ("enabled" in opts) enabled = !!opts.enabled; if ("volume" in opts) volume = opts.volume; },
    setMuted(m) { muted = !!m; },
    isMuted: () => muted,
    isEnabled: () => enabled,
    play(level) { if (active() && patterns[level]) patterns[level](); },
    /* minimum seconds between repeats while a level persists */
    repeatEvery: { orange: 0, red: 2, overdue: 3 },
    available: () => !!ctx && ctx.state === "running",
  };
})();
