// Hit and miss sounds, made with the Web Audio API: no audio files to load.
// The mute choice is kept in localStorage, so it survives a reload.

const MUTED_KEY = 'monsterGame.muted';

let context = null;

export function isMuted(storage = window.localStorage) {
  try {
    return storage.getItem(MUTED_KEY) === 'true';
  } catch {
    return false;
  }
}

export function setMuted(muted, storage = window.localStorage) {
  try {
    storage.setItem(MUTED_KEY, muted ? 'true' : 'false');
  } catch {
    // Private mode or storage full: the choice lasts until the page reloads.
  }
}

function audioContext() {
  if (context) return context;
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return null;
  context = new AudioContextClass();
  return context;
}

function tone({ type, fromHz, toHz, durationMs, gain }) {
  if (isMuted()) return;
  const ctx = audioContext();
  if (!ctx) return;
  if (ctx.state === 'suspended') ctx.resume();

  const now = ctx.currentTime;
  const end = now + durationMs / 1000;
  const oscillator = ctx.createOscillator();
  const volume = ctx.createGain();
  oscillator.type = type;
  oscillator.frequency.setValueAtTime(fromHz, now);
  if (toHz !== fromHz) oscillator.frequency.exponentialRampToValueAtTime(toHz, end);
  volume.gain.setValueAtTime(gain, now);
  volume.gain.exponentialRampToValueAtTime(0.0001, end);
  oscillator.connect(volume).connect(ctx.destination);
  oscillator.start(now);
  oscillator.stop(end);
}

// Square wave, 660 Hz falling to 220 Hz, 120 ms.
export function playHit() {
  tone({ type: 'square', fromHz: 660, toHz: 220, durationMs: 120, gain: 0.15 });
}

// Sine wave, 160 Hz, 180 ms.
export function playMiss() {
  tone({ type: 'sine', fromHz: 160, toHz: 160, durationMs: 180, gain: 0.1 });
}
