let sharedAudioContext: AudioContext | null = null;
let lastCheckoutBeepAt = 0;

const CHECKOUT_COOLDOWN_MS = 1500;

type WindowWithWebkitAudio = Window & {
  webkitAudioContext?: typeof AudioContext;
};

function getAudioContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  if (sharedAudioContext) return sharedAudioContext;
  const Ctor =
    window.AudioContext || (window as WindowWithWebkitAudio).webkitAudioContext;
  if (!Ctor) return null;
  try {
    sharedAudioContext = new Ctor();
    return sharedAudioContext;
  } catch {
    return null;
  }
}

function scheduleTone(
  ctx: AudioContext,
  frequencyHz: number,
  startOffsetSec: number,
  durationSec: number,
  peakGain = 0.08
): void {
  const startAt = ctx.currentTime + startOffsetSec;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = "sine";
  osc.frequency.setValueAtTime(frequencyHz, startAt);
  gain.gain.setValueAtTime(0.0001, startAt);
  gain.gain.exponentialRampToValueAtTime(peakGain, startAt + 0.015);
  gain.gain.exponentialRampToValueAtTime(0.0001, startAt + durationSec);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(startAt);
  osc.stop(startAt + durationSec + 0.01);
}

function playWithAutoplayGuard(fn: (ctx: AudioContext) => void): void {
  const ctx = getAudioContext();
  if (!ctx) return;
  try {
    if (ctx.state === "suspended" && typeof ctx.resume === "function") {
      void ctx.resume().catch(() => {});
    }
    fn(ctx);
  } catch {
    // Audio playback is best-effort; ignore browser/environment errors.
  }
}

/**
 * Play a short single chime for newly arrived unread notifications.
 * Suppressed briefly right after a POS checkout chime to avoid double-beeping.
 */
export function playNotificationBeep(): void {
  if (Date.now() - lastCheckoutBeepAt < CHECKOUT_COOLDOWN_MS) {
    return;
  }
  playWithAutoplayGuard((ctx) => {
    scheduleTone(ctx, 880, 0, 0.14);
  });
}

/**
 * Play a short two-tone confirmation chime when a POS sale completes.
 */
export function playCheckoutSuccessBeep(): void {
  lastCheckoutBeepAt = Date.now();
  playWithAutoplayGuard((ctx) => {
    scheduleTone(ctx, 660, 0, 0.08);
    scheduleTone(ctx, 990, 0.08, 0.1);
  });
}

export function __resetSoundStateForTests(): void {
  sharedAudioContext = null;
  lastCheckoutBeepAt = 0;
}
