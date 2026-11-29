import test from 'node:test';
import assert from 'node:assert/strict';
import { armBrowser, armLocal, browserRecognition } from '../src/voice.ts';

function withGlobals(overrides, fn) {
  const prev = {};
  for (const [k, v] of Object.entries(overrides)) {
    prev[k] = Object.getOwnPropertyDescriptor(globalThis, k);
    Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
  }
  return Promise.resolve()
    .then(fn)
    .finally(() => {
      for (const [k, desc] of Object.entries(prev)) {
        if (desc) Object.defineProperty(globalThis, k, desc);
        else delete globalThis[k];
      }
    });
}

test('[UI-04] browserRecognition detects SpeechRecognition, webkitSpeechRecognition, or undefined', async () => {
  class FakeRec {}
  await withGlobals({ window: {} }, () => {
    assert.equal(browserRecognition(), undefined);
  });
  await withGlobals({ window: { SpeechRecognition: FakeRec } }, () => {
    assert.equal(browserRecognition(), FakeRec);
  });
  await withGlobals({ window: { webkitSpeechRecognition: FakeRec } }, () => {
    assert.equal(browserRecognition(), FakeRec);
  });
});

test('[UI-12] armLocal rejects when mediaDevices.getUserMedia is unavailable', async () => {
  await withGlobals({ navigator: {} }, async () => {
    await assert.rejects(
      () => armLocal({ onset() {}, text() {}, lost() {}, muted: () => false }),
      /Use localhost or HTTPS to enable the microphone\./
    );
  });
});

test('[UI-13] armLocal rejects when /api/health fails or offlineVoice is false', async () => {
  await withGlobals(
    {
      navigator: { mediaDevices: { getUserMedia: async () => { throw Error('should not be called'); } } },
      fetch: async () => ({ ok: false, json: async () => ({}) }),
    },
    async () => {
      await assert.rejects(
        () => armLocal({ onset() {}, text() {}, lost() {}, muted: () => false }),
        /Local speech service unavailable\./
      );
    }
  );

  await withGlobals(
    {
      navigator: { mediaDevices: { getUserMedia: async () => { throw Error('should not be called'); } } },
      fetch: async () => { throw TypeError('Failed to fetch'); },
    },
    async () => {
      await assert.rejects(
        () => armLocal({ onset() {}, text() {}, lost() {}, muted: () => false }),
        /Local speech service unavailable\./
      );
    }
  );

  await withGlobals(
    {
      navigator: { mediaDevices: { getUserMedia: async () => { throw Error('should not be called'); } } },
      fetch: async () => ({ ok: true, json: async () => ({ offlineVoice: false }) }),
    },
    async () => {
      await assert.rejects(
        () => armLocal({ onset() {}, text() {}, lost() {}, muted: () => false }),
        /Local speech service unavailable\./
      );
    }
  );
});

test('[UI-16][UI-17][UI-15] armLocal VAD posts 16kHz Int16 PCM, honors muted guard, and triggers lost on track end', async () => {
  let portHandler = null;
  let stoppedTrack = false;
  let closedCtx = false;
  const track = { onended: null, stop() { stoppedTrack = true; } };
  const recognizeCalls = [];
  const onsetCount = [];
  const texts = [];
  const lostMsgs = [];
  let isMuted = false;

  class FakeAudioContext {
    state = 'running';
    destination = {};
    audioWorklet = { async addModule() {} };
    async resume() {}
    createMediaStreamSource() { return { connect() {} }; }
    createGain() { return { gain: { value: 1 }, connect() {} }; }
    async close() { closedCtx = true; this.state = 'closed'; }
  }
  class FakeAudioWorkletNode {
    port = {
      set onmessage(fn) { portHandler = fn; },
      get onmessage() { return portHandler; },
    };
    connect() {}
  }

  await withGlobals(
    {
      AudioContext: FakeAudioContext,
      AudioWorkletNode: FakeAudioWorkletNode,
      navigator: {
        mediaDevices: {
          getUserMedia: async () => ({
            getTracks: () => [track],
            getAudioTracks: () => [track],
          }),
        },
      },
      fetch: async (url, init) => {
        if (url === '/api/health') return { ok: true, json: async () => ({ offlineVoice: true }) };
        recognizeCalls.push({ url, byteLength: init.body.byteLength, ct: init.headers['Content-Type'] });
        return { ok: true, json: async () => ({ text: 'chakra start procedure', uncertain: false }) };
      },
    },
    async () => {
      const stop = await armLocal({
        onset: () => onsetCount.push(1),
        text: (t, u) => texts.push([t, u]),
        lost: (m) => lostMsgs.push(m),
        muted: () => isMuted,
      });

      const loudBlock = new Float32Array(1024).fill(0.2);
      const quietBlock = new Float32Array(1024).fill(0.0);

      // Muted audio must be dropped completely
      isMuted = true;
      portHandler({ data: loudBlock });
      assert.equal(onsetCount.length, 0);

      // Unmuted: 2 pre-roll quiet blocks + 1 loud onset + 10 quiet blocks (10240 >= 9500)
      isMuted = false;
      portHandler({ data: quietBlock });
      portHandler({ data: quietBlock });
      portHandler({ data: loudBlock });
      assert.equal(onsetCount.length, 1);
      for (let i = 0; i < 10; i++) portHandler({ data: quietBlock });

      await new Promise((r) => setTimeout(r, 20));
      assert.equal(recognizeCalls.length, 1);
      assert.equal(recognizeCalls[0].ct, 'application/octet-stream');
      assert.equal(recognizeCalls[0].byteLength, 13 * 1024 * 2);
      assert.deepEqual(texts, [['chakra start procedure', false]]);

      // Simulate microphone unplug -> track.onended
      track.onended();
      assert.equal(lostMsgs.length, 1);
      assert.match(lostMsgs[0], /Microphone disconnected/);
      assert.equal(stoppedTrack, true);
      assert.equal(closedCtx, true);
      stop();
    }
  );
});

test('[UI-19][UI-20][UI-21][UI-22] armBrowser handles language, confidence threshold, no-speech, and auto-restart', async () => {
  let instance = null;
  let startCount = 0;
  class MockSpeechRec {
    lang = '';
    continuous = false;
    interimResults = true;
    maxAlternatives = 0;
    onresult = null;
    onspeechstart = null;
    onerror = null;
    onend = null;
    onstart = null;
    constructor() { instance = this; }
    start() {
      startCount++;
      setTimeout(() => this.onstart?.(), 0);
    }
    abort() {}
  }

  const emitted = [];
  const lost = [];
  await withGlobals({ window: { SpeechRecognition: MockSpeechRec } }, async () => {
    const stop = await armBrowser('ta-IN', {
      onset() {},
      text: (raw, uncertain) => emitted.push({ raw, uncertain }),
      lost: (msg) => lost.push(msg),
      muted: () => false,
    });
    assert.equal(instance.lang, 'ta-IN');
    assert.equal(startCount, 1);

    instance.onerror?.({ error: 'no-speech' });
    assert.equal(lost.length, 0);

    instance.onresult?.({
      resultIndex: 0,
      results: [
        { 0: { transcript: 'Chakra overlay on', confidence: 0.4 }, isFinal: true, length: 1 },
        { 0: { transcript: 'Chakra confirm finding', confidence: 0.9 }, isFinal: true, length: 1 },
        { 0: { transcript: 'Chakra read back', confidence: 0.0 }, isFinal: true, length: 1 },
      ],
    });
    assert.deepEqual(emitted, [
      { raw: 'Chakra overlay on', uncertain: true },
      { raw: 'Chakra confirm finding', uncertain: false },
      { raw: 'Chakra read back', uncertain: false },
    ]);

    instance.onend?.();
    assert.equal(startCount, 2);
    stop();
  });
});

test('[M1-NET-01] armLocal retries transient 503/429 and warns without killing mic', async () => {
  let portHandler = null;
  let closedCtx = false;
  const track = { onended: null, stop() {} };
  let postCount = 0;
  const texts = [];
  const warns = [];
  const lost = [];

  class FakeAudioContext {
    sampleRate = 16000;
    state = 'running';
    destination = {};
    audioWorklet = { async addModule() {} };
    async resume() {}
    createMediaStreamSource() { return { connect() {} }; }
    createGain() { return { gain: { value: 1 }, connect() {} }; }
    async close() { closedCtx = true; this.state = 'closed'; }
  }
  class FakeAudioWorkletNode {
    port = {
      set onmessage(fn) { portHandler = fn; },
      get onmessage() { return portHandler; },
    };
    connect() {}
  }

  await withGlobals(
    {
      AudioContext: FakeAudioContext,
      AudioWorkletNode: FakeAudioWorkletNode,
      navigator: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [track], getAudioTracks: () => [track] }) } },
      fetch: async (url) => {
        if (url === '/api/health') return { ok: true, json: async () => ({ offlineVoice: true }) };
        postCount++;
        if (postCount === 1) return { ok: false, status: 503, headers: new Headers(), json: async () => ({}) };
        if (postCount === 2) return { ok: false, status: 429, headers: new Headers({ 'Retry-After': '0.01' }), json: async () => ({}) };
        return { ok: true, status: 200, json: async () => ({ text: 'chakra overlay on', uncertain: false }) };
      },
    },
    async () => {
      const stop = await armLocal({
        onset() {},
        text: (t) => texts.push(t),
        warn: (m) => warns.push(m),
        lost: (m) => lost.push(m),
        muted: () => false,
      });
      portHandler({ data: new Float32Array(1024).fill(0.2) });
      for (let i = 0; i < 10; i++) portHandler({ data: new Float32Array(1024).fill(0) });
      await new Promise((r) => setTimeout(r, 400));
      assert.equal(postCount, 3);
      assert.deepEqual(texts, ['chakra overlay on']);
      assert.deepEqual(lost, []);
      assert.equal(closedCtx, false);

      // Exhaust all 3 attempts on persistent 503 -> warns without lost()
      postCount = 0;
      await withGlobals(
        {
          fetch: async () => ({ ok: false, status: 503, headers: new Headers(), json: async () => ({}) }),
        },
        async () => {
          portHandler({ data: new Float32Array(1024).fill(0.2) });
          for (let i = 0; i < 10; i++) portHandler({ data: new Float32Array(1024).fill(0) });
          await new Promise((r) => setTimeout(r, 1100));
        }
      );
      assert.deepEqual(lost, []);
      assert.ok(warns.some((w) => /Voice service busy/.test(w)));
      stop();
    }
  );
});

test('[M1-RESAMPLE-01] armLocal resamples 48kHz AudioContext down to 16kHz PCM', async () => {
  let portHandler = null;
  const track = { onended: null, stop() {} };
  const postedSizes = [];

  class Fake48kAudioContext {
    sampleRate = 48000;
    state = 'running';
    destination = {};
    audioWorklet = { async addModule() {} };
    async resume() {}
    createMediaStreamSource() { return { connect() {} }; }
    createGain() { return { gain: { value: 1 }, connect() {} }; }
    async close() { this.state = 'closed'; }
  }
  class FakeAudioWorkletNode {
    port = {
      set onmessage(fn) { portHandler = fn; },
      get onmessage() { return portHandler; },
    };
    connect() {}
  }

  await withGlobals(
    {
      AudioContext: Fake48kAudioContext,
      AudioWorkletNode: FakeAudioWorkletNode,
      navigator: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [track], getAudioTracks: () => [track] }) } },
      fetch: async (url, init) => {
        if (url === '/api/health') return { ok: true, json: async () => ({ offlineVoice: true }) };
        postedSizes.push(init.body.byteLength);
        return { ok: true, status: 200, json: async () => ({ text: '', uncertain: true }) };
      },
    },
    async () => {
      const stop = await armLocal({ onset() {}, text() {}, lost() {}, muted: () => false });
      for (let i = 0; i < 3; i++) portHandler({ data: new Float32Array(1024).fill(0.2) });
      for (let i = 0; i < 30; i++) portHandler({ data: new Float32Array(1024).fill(0) });
      await new Promise((r) => setTimeout(r, 40));
      assert.equal(postedSizes.length, 1);
      // 33 * 1024 samples at 48kHz -> ~11264 samples at 16kHz -> ~22528 bytes
      assert.ok(postedSizes[0] >= 21000 && postedSizes[0] <= 24000, `Unexpected resampled size ${postedSizes[0]}`);
      stop();
    }
  );
});

test('[M1-BRW-01] armBrowser guards duplicate onset before final result', async () => {
  let instance = null;
  let onsets = 0;
  class MockSpeechRec {
    lang = '';
    continuous = false;
    interimResults = false;
    maxAlternatives = 1;
    onresult = null;
    onspeechstart = null;
    onerror = null;
    onend = null;
    onstart = null;
    constructor() { instance = this; }
    start() { setTimeout(() => this.onstart?.(), 0); }
    abort() {}
  }
  await withGlobals({ window: { SpeechRecognition: MockSpeechRec } }, async () => {
    const stop = await armBrowser('en-IN', {
      onset: () => { onsets++; },
      text() {},
      lost() {},
      muted: () => false,
    });
    instance.onspeechstart?.();
    instance.onspeechstart?.();
    assert.equal(onsets, 1);
    instance.onresult?.({ resultIndex: 0, results: [{ 0: { transcript: 'Chakra overlay on', confidence: 0.9 }, isFinal: true, length: 1 }] });
    instance.onspeechstart?.();
    assert.equal(onsets, 2);
    stop();
  });
});
