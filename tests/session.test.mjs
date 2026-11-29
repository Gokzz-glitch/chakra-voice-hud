import test from 'node:test';
import assert from 'node:assert/strict';
import { cases, command, demoScript, exportBundle, initial, report, stamp } from '../src/session.ts';

const original = { time: 6.25, image: 'frame-75' };
const later = { time: 18, image: 'frame-216' };
const say = (state, text, frame = later, uncertain = false) => command(state, `Chakra, ${text}`, frame, uncertain);
const start = (index = 0) => say(initial(index), 'start procedure');

test('[ST-01] Wake variants accepted across Latin, Tamil, and Devanagari prefixes', () => {
  const prefixes = ['chakra', 'chakrā', 'சக்ரா', 'சக்ர', 'चक्र', 'चक्रा'];
  for (const wake of prefixes) {
    const s = command(start(), `${wake} overlay on`, later);
    assert.equal(s.overlay, true, `Wake prefix failed: ${wake}`);
    assert.equal(s.reply, 'Demo markers shown.');
  }
});

test('[ST-02] No wake word is a strict identity no-op', () => {
  const s = start();
  for (const words of ['mark this frame', 'please say Chakra confirm close', 'confirm finding', '']) {
    assert.equal(command(s, words, original), s);
  }
});

test('[ST-03] Uncertain non-mark command asks user to repeat', () => {
  const s = say(start(), 'confirm finding', later, true);
  assert.equal(s.reply, 'Unclear command. Please repeat with Chakra.');
  assert.equal(s.findings.length, 0);
});

test('[ST-04] Uncertain mark/capture still creates empty pending finding and prompts for region', () => {
  for (const phrase of ['mark this frame', 'capture frame']) {
    const s = say(start(), `${phrase} ascending colon 6`, original, true);
    assert.ok(s.pending, `Pending should be created for uncertain ${phrase}`);
    assert.equal(s.pending.site, '');
    assert.equal(s.pending.size, null);
    assert.match(s.reply, /Which colon region/);
  }
});

test('[ST-05] Setup start procedure transitions to Procedure', () => {
  const s = say(initial(0), 'start procedure');
  assert.equal(s.phase, 'Procedure');
  assert.equal(s.reply, 'HUD active. Procedure started.');
});

test('[ST-06] Setup start case alias transitions to Procedure', () => {
  const s = say(initial(0), 'start case');
  assert.equal(s.phase, 'Procedure');
  assert.equal(s.reply, 'HUD active. Procedure started.');
});

test('[ST-07] Wrong command in Setup stays in Setup and prompts start procedure', () => {
  const s = say(initial(0), 'confirm finding');
  assert.equal(s.phase, 'Setup');
  assert.equal(s.reply, 'Say Chakra, start procedure.');
});

test('[ST-08] Mark with site and size populates pending finding from onset frame', () => {
  const s = say(start(), 'mark this frame, ascending colon, six millimetres', original);
  assert.ok(s.pending);
  assert.equal(s.pending.site, 'ascending colon');
  assert.equal(s.pending.size, 6);
  assert.equal(s.pending.time, original.time);
  assert.equal(s.pending.image, original.image);
});

test('[ST-09] Mark aliases capture frame and bookmark frame behave identically', () => {
  for (const alias of ['capture frame', 'bookmark frame']) {
    const s = say(start(), `${alias}, cecum, seven millimetres`, original);
    assert.ok(s.pending);
    assert.equal(s.pending.site, 'cecum');
    assert.equal(s.pending.size, 7);
    assert.equal(s.pending.image, original.image);
  }
});

test('[ST-10] Mark without ready video frame is rejected', () => {
  const s = say(start(), 'mark this frame, cecum, six millimetres', { time: 0, image: '' });
  assert.equal(s.pending, null);
  assert.equal(s.reply, 'Video frame unavailable. Wait until the clip is ready.');
});

test('[ST-11] Mark with missing site prompts for colon region', () => {
  const s = say(start(), 'mark this frame, six millimetres', original);
  assert.ok(s.pending);
  assert.equal(s.pending.site, '');
  assert.equal(s.pending.size, 6);
  assert.equal(s.reply, 'Which colon region? Say Chakra, site, then the region.');
});

test('[ST-12] Mark with missing size prompts to repeat the size', () => {
  const s = say(start(), 'mark this frame, cecum', original);
  assert.ok(s.pending);
  assert.equal(s.pending.site, 'cecum');
  assert.equal(s.pending.size, null);
  assert.match(s.reply, /^Please repeat the size/);
});

test('[ST-13] Multiple sizes in mark command trigger disambiguation and leave size null', () => {
  const s = say(start(), 'mark this frame, sigmoid colon, six or sixteen', original);
  assert.ok(s.pending);
  assert.equal(s.pending.site, 'sigmoid colon');
  assert.equal(s.pending.size, null);
  assert.equal(s.reply, 'Which size did you mean? Say Chakra, size, then one number.');
});

test('[ST-14] Correct size variants update pending size and log corrections', () => {
  let s = say(start(), 'mark this frame, ascending colon, six millimetres', original);
  s = say(s, 'correct size to sixteen');
  assert.equal(s.pending?.size, 16);
  assert.equal(s.pending?.corrections.length, 1);
  s = say(s, 'size twelve');
  assert.equal(s.pending?.size, 12);
  assert.equal(s.pending?.corrections.length, 2);
});

test('[ST-15] Correct site / region variants update pending site and log corrections', () => {
  let s = say(start(), 'mark this frame, ascending colon, six millimetres', original);
  s = say(s, 'correct site, rectum');
  assert.equal(s.pending?.site, 'rectum');
  s = say(s, 'region, cecum');
  assert.equal(s.pending?.site, 'cecum');
  assert.equal(s.pending?.corrections.length, 2);
});

test('[ST-16] Confirm finding with complete draft saves finding and clears pending', () => {
  let s = say(start(), 'mark this frame, ascending colon, six millimetres', original);
  s = say(s, 'confirm finding');
  assert.equal(s.pending, null);
  assert.equal(s.findings.length, 1);
  assert.equal(s.findings[0].site, 'ascending colon');
  assert.equal(s.findings[0].size, 6);
  assert.equal(s.findings[0].image, original.image);
  assert.equal(s.reply, 'Finding confirmed. Original frame saved.');
});

test('[ST-17] Confirm finding when incomplete re-prompts without saving', () => {
  let s = say(start(), 'mark this frame, six millimetres', original);
  s = say(s, 'confirm finding');
  assert.equal(s.findings.length, 0);
  assert.match(s.reply, /Which colon region/);

  let s2 = say(start(), 'mark this frame, cecum', original);
  s2 = say(s2, 'confirm finding');
  assert.equal(s2.findings.length, 0);
  assert.match(s2.reply, /Please repeat the size/);
});

test('[ST-18] Confirm finding with no pending reports no pending finding', () => {
  const s = say(start(), 'confirm finding');
  assert.equal(s.reply, 'There is no pending finding.');
});

test('[ST-19] Cancel and scratch that clear pending finding or note', () => {
  let s = say(start(), 'mark this frame, cecum, four millimetres', original);
  s = say(s, 'cancel');
  assert.equal(s.pending, null);
  assert.equal(s.reply, 'Pending entry cancelled.');

  let s2 = say(start(), 'note biopsy taken');
  s2 = say(s2, 'scratch that');
  assert.equal(s2.pendingNote, '');
  assert.equal(s2.reply, 'Pending entry cancelled.');
});

test('[ST-20] Mark while pending entry exists is blocked', () => {
  const s1 = say(say(start(), 'mark this frame, cecum, four millimetres', original), 'mark this frame, rectum, five millimetres', later);
  assert.equal(s1.reply, 'Finish or cancel the pending entry first.');
  assert.equal(s1.pending?.site, 'cecum');

  const s2 = say(say(start(), 'note biopsy taken'), 'mark this frame, rectum, five millimetres', later);
  assert.equal(s2.reply, 'Finish or cancel the pending entry first.');
  assert.equal(s2.pending, null);
});

test('[ST-21] Number words one through twenty are parsed accurately', () => {
  const words = [
    'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
    'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen', 'twenty',
  ];
  words.forEach((word, idx) => {
    const s = say(start(), `mark this frame, cecum, ${word} millimetres`, original);
    assert.equal(s.pending?.size, idx + 1, `Failed for word ${word}`);
  });
});

test('[ST-22] Code-switch tokens aaru/aru/chhe/che map to 6', () => {
  for (const token of ['aaru', 'aru', 'chhe', 'che']) {
    const s = say(start(), `mark this frame, ascending colon, ${token} millimetres`, original);
    assert.equal(s.pending?.size, 6, `Failed for code-switch ${token}`);
  }
});

test('[ST-23] Tamil and Hindi numerals map to 6', () => {
  for (const token of ['ஆறு', 'छह']) {
    const s = say(start(), `mark this frame, ascending colon, ${token}`, original);
    assert.equal(s.pending?.size, 6, `Failed for script numeral ${token}`);
  }
});

test('[ST-24] Digit and decimal sizes in range are parsed', () => {
  assert.equal(say(start(), 'mark this frame, rectum, 16', original).pending?.size, 16);
  assert.equal(say(start(), 'mark this frame, rectum, 6.5 mm', original).pending?.size, 6.5);
});

test('[ST-25] Out-of-range sizes (two hundred, 200, 0, zero) are ignored leaving size null', () => {
  for (const phrase of ['two hundred', 'two hundred millimetres', 'two hundred and five', 'one hundred and six', '200', '0', 'zero', '101']) {
    const s = say(start(), `mark this frame, ascending colon, ${phrase}`, original);
    assert.equal(s.pending?.size, null, `Expected null size for ${phrase}, got ${s.pending?.size}`);
  }
  assert.equal(say(start(), 'mark this frame, ascending colon, 100', original).pending?.size, 100);
  assert.equal(say(start(), 'mark this frame, ascending colon, one hundred', original).pending?.size, 100);
});

test('[ST-26] All six colon sites are recognized accurately', () => {
  const sites = ['ascending colon', 'descending colon', 'transverse colon', 'sigmoid colon', 'rectum', 'cecum'];
  for (const site of sites) {
    const s = say(start(), `mark this frame, ${site}, five millimetres`, original);
    assert.equal(s.pending?.site, site);
  }
});

test('[ST-27] Create note sets pendingNote and prompts confirmation', () => {
  const s = say(start(), 'note biopsy taken');
  assert.equal(s.pendingNote, 'biopsy taken');
  assert.equal(s.reply, 'biopsy taken. Say Chakra, confirm note.');
});

test('[ST-28] Confirm note saves note and clears pendingNote', () => {
  let s = say(start(), 'note biopsy taken');
  s = say(s, 'confirm note');
  assert.equal(s.pendingNote, '');
  assert.deepEqual(s.notes, ['biopsy taken']);
  assert.equal(s.reply, 'Note confirmed.');
});

test('[ST-29] Confirm note when none pending reports no pending note', () => {
  const s = say(start(), 'confirm note');
  assert.equal(s.reply, 'There is no pending note.');
});

test('[ST-30] Note creation is blocked while a pending finding exists', () => {
  let s = say(start(), 'mark this frame, cecum, four millimetres', original);
  s = say(s, 'note biopsy taken');
  assert.equal(s.pendingNote, '');
  assert.equal(s.reply, 'Finish or cancel the pending entry first.');
});

test('[ST-31] Overlay on and off toggle overlay state and replies', () => {
  let s = say(start(), 'overlay on');
  assert.equal(s.overlay, true);
  assert.equal(s.reply, 'Demo markers shown.');
  s = say(s, 'overlay off');
  assert.equal(s.overlay, false);
  assert.equal(s.reply, 'Demo markers hidden.');
});

test('[ST-32] Check prior pathology opens history for MDU-017 with tubular adenoma', () => {
  const s = say(start(0), 'check prior pathology');
  assert.equal(s.history, true);
  assert.equal(s.reply, cases[0].history);
  assert.match(s.reply, /tubular adenoma/);
});

test('[ST-33] All prior history aliases open history panel', () => {
  const aliases = ['check history', 'pichla report dikhao', 'show history', 'முந்தைய ரிப்போர்ட்', 'पिछला रिपोर्ट दिखाओ'];
  for (const alias of aliases) {
    const s = say(start(0), alias);
    assert.equal(s.history, true, `Alias failed: ${alias}`);
    assert.match(s.reply, /tubular adenoma/);
  }
});

test('[ST-34] Prior pathology on MDU-024 reports no prior pathology record', () => {
  const s = say(start(1), 'check prior pathology');
  assert.equal(s.history, true);
  assert.match(s.reply, /No prior pathology record is available/);
});

test('[ST-35] Hide history closes history panel', () => {
  let s = say(start(0), 'check prior pathology');
  s = say(s, 'hide history');
  assert.equal(s.history, false);
  assert.equal(s.reply, 'History closed.');
});

test('[ST-36] Read back reads pending finding prompt or pending note', () => {
  const s1 = say(say(start(), 'mark this frame, cecum', original), 'read back');
  assert.match(s1.reply, /^Please repeat the size/);
  const s2 = say(say(start(), 'note biopsy taken'), 'read back');
  assert.equal(s2.reply, 'biopsy taken');
});

test('[ST-37] Read back with no pending reads aggregated report', () => {
  let s = say(start(), 'mark this frame, ascending colon, sixteen millimetres', original);
  s = say(s, 'confirm finding');
  s = say(say(s, 'note biopsy taken'), 'confirm note');
  s = say(s, 'read back');
  assert.equal(s.reply, 'ascending colon, 16 millimetres. biopsy taken');
});

test('[ST-38] End procedure transitions to Review with report and close prompt', () => {
  let s = say(say(start(), 'mark this frame, cecum, 5 mm', original), 'confirm finding');
  s = say(s, 'end procedure');
  assert.equal(s.phase, 'Review');
  assert.equal(s.reply, 'cecum, 5 millimetres Close this demo case?');
});

test('[ST-39] End procedure is blocked when pending finding or note exists', () => {
  const s1 = say(say(start(), 'mark this frame, cecum, 5', original), 'end procedure');
  assert.equal(s1.phase, 'Procedure');
  assert.equal(s1.reply, 'A draft is pending. Confirm or cancel it first.');

  const s2 = say(say(start(), 'note biopsy taken'), 'end procedure');
  assert.equal(s2.phase, 'Procedure');
  assert.equal(s2.reply, 'A draft is pending. Confirm or cancel it first.');
});

test('[ST-40] Review case alias transitions from Procedure to Review', () => {
  const s = say(start(), 'review case');
  assert.equal(s.phase, 'Review');
  assert.equal(s.reply, 'No confirmed findings or notes. Close this demo case?');
});

test('[ST-41] Cancel and resume procedure in Review return to Procedure', () => {
  const r1 = say(say(start(), 'end procedure'), 'cancel');
  assert.equal(r1.phase, 'Procedure');
  assert.equal(r1.reply, 'Procedure resumed.');

  const r2 = say(say(start(), 'end procedure'), 'resume procedure');
  assert.equal(r2.phase, 'Procedure');
  assert.equal(r2.reply, 'Procedure resumed.');
});

test('[ST-42] Read back and review case in Review repeat report and close prompt', () => {
  let s = say(say(start(), 'note biopsy taken'), 'confirm note');
  s = say(s, 'end procedure');
  assert.equal(say(s, 'read back').reply, 'biopsy taken Close this demo case?');
  assert.equal(say(s, 'review case').reply, 'biopsy taken Close this demo case?');
});

test('[ST-43] Confirm close in Review transitions to Closed', () => {
  let s = say(start(), 'end procedure');
  s = say(s, 'confirm close');
  assert.equal(s.phase, 'Closed');
  assert.equal(s.reply, 'Case closed.');
});

test('[ST-44] Invalid command in Review stays in Review and guides user', () => {
  let s = say(start(), 'end procedure');
  s = say(s, 'mark this frame, cecum, 5', original);
  assert.equal(s.phase, 'Review');
  assert.equal(s.reply, 'Say Chakra, confirm close, or Chakra, cancel.');
});

test('[ST-45] Closed phase is strictly terminal', () => {
  let s = say(start(), 'end procedure');
  s = say(s, 'confirm close');
  for (const cmd of ['start procedure', 'mark this frame', 'read back', 'cancel']) {
    assert.equal(say(s, cmd), s);
  }
});

test('[ST-46] Transcript log retains last 40 entries when 45+ commands run', () => {
  let s = start(); // 1 entry: 'Chakra, start procedure'
  for (let i = 1; i <= 44; i++) {
    s = say(s, i % 2 === 0 ? 'overlay off' : 'overlay on');
  }
  s = say(s, 'hide history'); // 46th command
  assert.equal(s.log.length, 40);
  assert.notEqual(s.log[0].text, 'Chakra, start procedure');
  assert.equal(s.log.some((entry) => entry.text === 'Chakra, start procedure'), false);
  assert.equal(s.log[39].text, 'Chakra, hide history');
  assert.match(report(s), /No confirmed findings or notes/);
  assert.equal(stamp(6.25), '00:06.2');
  assert.equal(stamp(30), '00:30.0');
});

test('Guided demoScript completes full session end-to-end', () => {
  const s = demoScript.reduce((acc, text) => command(acc, text, original), initial());
  assert.equal(s.phase, 'Closed');
  assert.equal(s.findings.length, 1);
  assert.equal(s.findings[0].size, 16);
  assert.deepEqual(s.notes, ['biopsy taken']);
});

test('[M1-S3-01] Uncertain bookmark frame creates empty pending finding and asks region', () => {
  const s = say(start(), 'bookmark frame ascending colon 6', original, true);
  assert.ok(s.pending);
  assert.equal(s.pending.site, '');
  assert.equal(s.pending.size, null);
  assert.match(s.reply, /Which colon region/);
});

test('[M1-S3-02] Uncertain or missing-site multi-size mark prompts region before size disambiguation', () => {
  const sUncertain = say(start(), 'mark this frame, 6 or 16', original, true);
  assert.ok(sUncertain.pending);
  assert.equal(sUncertain.pending.site, '');
  assert.equal(sUncertain.pending.size, null);
  assert.match(sUncertain.reply, /Which colon region/);

  const sNoSite = say(start(), 'mark this frame, 6 or 16', original, false);
  assert.ok(sNoSite.pending);
  assert.equal(sNoSite.pending.site, '');
  assert.equal(sNoSite.pending.size, null);
  assert.match(sNoSite.reply, /Which colon region/);
});

test('[M1-S3-03] Note strips separators, avoids double punctuation, and rejects empty notes', () => {
  const s1 = say(start(), 'note: biopsy taken');
  assert.equal(s1.pendingNote, 'biopsy taken');
  assert.equal(s1.reply, 'biopsy taken. Say Chakra, confirm note.');

  const s2 = say(start(), 'note, polyp excised.');
  assert.equal(s2.pendingNote, 'polyp excised.');
  assert.equal(s2.reply, 'polyp excised. Say Chakra, confirm note.');

  const s3 = say(start(), 'note- margin clear!');
  assert.equal(s3.pendingNote, 'margin clear!');
  assert.equal(s3.reply, 'margin clear! Say Chakra, confirm note.');

  const s4 = say(start(), 'note: note on cecum');
  assert.equal(s4.pendingNote, 'note on cecum');

  for (const emptyNote of ['note:', 'note: .', 'note   ']) {
    const sBad = say(start(), emptyNote);
    assert.equal(sBad.pendingNote, '');
    assert.equal(sBad.reply, 'Please repeat the note after Chakra, note.');
  }
});

test('[M1-COR-01] Invalid or ambiguous corrections preserve valid pending site/size', () => {
  let s = say(start(), 'mark this frame, ascending colon, six millimetres', original);
  const sBadSize = say(s, 'correct size to unclear words');
  assert.equal(sBadSize.pending?.size, 6);
  assert.match(sBadSize.reply, /Please repeat the size/);

  const sTwoSizes = say(s, 'correct size to 6 or 16');
  assert.equal(sTwoSizes.pending?.size, 6);
  assert.equal(sTwoSizes.reply, 'Which size did you mean? Say Chakra, size, then one number.');

  const sBadSite = say(s, 'correct site to stomach');
  assert.equal(sBadSite.pending?.site, 'ascending colon');
  assert.match(sBadSite.reply, /Which colon region/);
});

test('[M1-NUM-01] Compound numbers 21-99 parse accurately while out-of-range stays null', () => {
  assert.equal(say(start(), 'mark this frame, cecum, twenty five millimetres', original).pending?.size, 25);
  assert.equal(say(start(), 'mark this frame, cecum, thirty two millimetres', original).pending?.size, 32);
  assert.equal(say(start(), 'mark this frame, cecum, ninety nine', original).pending?.size, 99);
  assert.equal(say(start(), 'mark this frame, cecum, two hundred and five', original).pending?.size, null);
});

test('[M1-DEC-01] Spoken decimals parse as single number and disambiguate when multiple', () => {
  assert.equal(say(start(), 'mark this frame, cecum, six point five millimetres', original).pending?.size, 6.5);
  assert.equal(say(start(), 'mark this frame, cecum, zero point five', original).pending?.size, 0.5);
  const sAmb = say(start(), 'mark this frame, cecum, six point five or eight', original);
  assert.equal(sAmb.pending?.size, null);
  assert.equal(sAmb.reply, 'Which size did you mean? Say Chakra, size, then one number.');
});

test('[M1-ANAT-01] Extended colon anatomy sites and Commonwealth caecum alias work in utterance order', () => {
  for (const [spoken, expected] of [
    ['caecum', 'cecum'],
    ['hepatic flexure', 'hepatic flexure'],
    ['splenic flexure', 'splenic flexure'],
    ['ileocecal valve', 'ileocecal valve'],
    ['terminal ileum', 'terminal ileum'],
    ['ascending colon no sigmoid colon', 'sigmoid colon'],
  ]) {
    const s = say(start(), `mark this frame, ${spoken}, 5 mm`, original);
    assert.equal(s.pending?.site, expected);
  }
});

test('[M1-PAT-01][M1-UNDO-01][M1-PROV-01][M1-EXP-01] Verify patient, undo/edit, untruncated auditLog, and FHIR export', () => {
  let s = say(initial(0), 'verify patient');
  assert.equal(s.patientVerified, true);
  assert.match(s.reply, /Ravi Kumar.*MDU-017/);

  s = say(s, 'start procedure');
  s = say(s, 'mark this frame, cecum, 8 mm', { ...original, captureMode: 'Local voice', imageHash: 'fnv1a:1234abcd' });
  s = say(s, 'confirm finding');
  assert.equal(s.findings.length, 1);

  s = say(s, 'edit last finding');
  assert.equal(s.findings.length, 0);
  assert.equal(s.pending?.site, 'cecum');
  s = say(s, 'confirm finding');
  assert.equal(s.findings.length, 1);

  s = say(s, 'undo last finding');
  assert.equal(s.findings.length, 0);
  assert.equal(s.reply, 'Last confirmed finding removed.');

  s = say(s, 'note: margin clear');
  s = say(s, 'confirm note');
  s = say(s, 'undo last note');
  assert.equal(s.notes.length, 0);

  for (let i = 0; i < 45; i++) s = say(s, i % 2 ? 'overlay off' : 'overlay on');
  assert.equal(s.log.length, 40);
  assert.ok(s.auditLog.length > 45);
  assert.equal(s.auditLog[1].text, 'Chakra, start procedure');

  const bundle = exportBundle(s, { setupNote: 'fasting', mode: 'Local voice' });
  assert.equal(bundle.resourceType, 'Bundle');
  assert.equal(bundle.patient.id, 'MDU-017');
  assert.equal(bundle.patientVerified, true);
  assert.equal(bundle.transcript.length, s.auditLog.length);
});
