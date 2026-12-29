import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  __resetSoundStateForTests,
  playCheckoutSuccessBeep,
  playNotificationBeep,
} from "./sound";

describe("sound utilities", () => {
  const originalAudioContext = window.AudioContext;

  beforeEach(() => {
    __resetSoundStateForTests();
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-30T00:00:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
    window.AudioContext = originalAudioContext;
  });

  it("no-ops silently when AudioContext is unavailable", () => {
    // @ts-expect-error testing missing AudioContext
    delete window.AudioContext;
    expect(() => playNotificationBeep()).not.toThrow();
    expect(() => playCheckoutSuccessBeep()).not.toThrow();
  });

  it("resumes suspended AudioContext safely and schedules tones", () => {
    const start = vi.fn();
    const stop = vi.fn();
    const connect = vi.fn();
    const setValueAtTime = vi.fn();
    const exponentialRampToValueAtTime = vi.fn();
    const resume = vi.fn().mockRejectedValue(new Error("Autoplay blocked"));

    class MockAudioContext {
      state = "suspended";
      currentTime = 1.0;
      destination = {};
      resume = resume;
      createOscillator = vi.fn(() => ({
        type: "sine",
        frequency: { setValueAtTime },
        connect,
        start,
        stop,
      }));
      createGain = vi.fn(() => ({
        gain: { setValueAtTime, exponentialRampToValueAtTime },
        connect,
      }));
    }

    window.AudioContext = MockAudioContext as unknown as typeof AudioContext;

    playCheckoutSuccessBeep();
    expect(resume).toHaveBeenCalledTimes(1);
    expect(start).toHaveBeenCalledTimes(2);
    expect(stop).toHaveBeenCalledTimes(2);

    // Notification beep immediately after checkout is suppressed by cooldown
    playNotificationBeep();
    expect(start).toHaveBeenCalledTimes(2);

    // After cooldown expires, notification beep plays 1 tone
    vi.advanceTimersByTime(2000);
    playNotificationBeep();
    expect(start).toHaveBeenCalledTimes(3);
  });
});
