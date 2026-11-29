# CHAKRA Voice HUD

A hands-free colonoscopy documentation simulator for the Scaler × Wispr Flow healthcare entry. All case names, histories and measurements are fictional. A licensed still supplies the simulated motion replay. The application can record an operator's observation and play it back. It has no connection to an endoscope or clinical record.

## Run the handoff

From the extracted source directory, with Docker running:

    docker compose up --build

For a manual container build use

    docker build -t chakra-voice-hud .
    docker run --rm -p 127.0.0.1:4183:8080 chakra-voice-hud

Open http://127.0.0.1:4183 on the same computer. The first build downloads dependencies. The running container handles speech and read-back locally. Browser voice, if chosen, uses the browser provider and may require the internet. For a phone, use an HTTPS deployment with microphone permission. A phone's localhost points to the phone.

## Judge rehearsal

1. The circulating nurse selects a synthetic case, enables spoken read-back and arms the microphone in Setup. The command guide lists the available phrases. Speak after the reply finishes.
2. Say “Chakra, start procedure,” then “Chakra, overlay on.” Two reference times appear on the clip timeline.
3. Say “Chakra, mark this frame, ascending colon, six millimeters.” The app attaches the thumbnail from speech onset and reads back the pending values.
4. Say “Chakra, correct size to sixteen,” then “Chakra, confirm finding.” The case should contain one 16 mm finding at the original timestamp.
5. Say “Chakra, check prior pathology,” then “Chakra, note biopsy taken” and “Chakra, confirm note.”
6. Say “Chakra, end procedure” and listen to the review. “Chakra, cancel” resumes the case. “Chakra, confirm close” closes it and releases the microphone.

A second fictional case has no prior pathology. Switching cases resets the session. If the microphone disconnects, staff reconnect it and the pending frame remains available. For an evaluator without a microphone, select **Scripted replay** and **Play guided demo**. The simulation supplies transcripts and uses the same state transitions.

## Input and output

- Local speech runs fully offline with no API keys. By default it uses the bundled Vosk Indian-English model (vosk-model-small-en-in-0.4) for free-form recognition; set VOICE_ENGINE=pocketsphinx to use the PocketSphinx bounded command grammar instead (with an explicit CHAKRA pronunciation). If the Vosk model is unavailable, the server falls back to PocketSphinx automatically. Local note dictation supports the example phrase “biopsy taken.” Browser voice can accept free-text notes and supports explicit language selection where available. Language selections and a few aliases do not constitute validated regional-language ASR.
- Browser synthesis uses an English device voice when available. The Docker host supplies eSpeak NG read-back if the device voice is missing or fails. Captions remain visible.
- A focused note field accepts standard text insertion, including installed Wispr Flow dictation, in Setup or Review. Genuine Wispr Flow development use requires separate evidence.
- The server receives bounded PCM segments and read-back text in memory. The app saves no raw audio or case records to disk. Closing or reloading the tab discards the session.

## Reproduce the checks

Use Node 24 to run npm ci, npm test and npm run build. Test browser dependencies are Python 3.11, Playwright Chromium and FFmpeg. On Windows, tests/voice-fixtures.ps1 generates synthetic speech using the installed default system voice.

    npm ci
    npm test
    python -m pip install playwright
    python -m playwright install chromium
    powershell -File tests/voice-fixtures.ps1
    python tests/browser_checks.py --samples "%TEMP%\chakra-hud-synthetic-speech"

The final argument above uses cmd.exe syntax. In PowerShell use (Join-Path $env:TEMP 'chakra-hud-synthetic-speech'). Tests write evidence to the local evidence directory. The browser test uses a file-fed microphone. It cannot measure human operator touches, accent robustness or room sterility.

## Sources and structure

src/session.ts owns intent normalization, pending and confirmed records, case isolation, review and closure. src/voice.ts handles capture and recovery. src/main.tsx renders the workspace and produces read-back. server/commands.py defines the local recognizers (Vosk free-form plus the PocketSphinx bounded vocabulary). server/app.py serves the compiled UI and the two bounded voice endpoints. public/idea-deck.html contains the printable deck.

The synthetic replay reuses CHAKRA Review Studio’s 8-second animated version of Polyp.jpeg by Stephen Holland, M.D. CHAKRA looped it to 30 seconds and reuses the saved annotation track. Image source: https://commons.wikimedia.org/wiki/File:Polyp.jpeg . License: https://creativecommons.org/licenses/by/2.5/ . Recognition libraries: https://github.com/cmusphinx/pocketsphinx and https://github.com/alphacep/vosk-api . Read-back: https://github.com/espeak-ng/espeak-ng .

The Round 2 FAQ permits any working Compose setup. From a clean checkout, run docker compose up --build and open http://localhost:4183. The optional HUD_PORT setting changes the host port. No .env file or API keys are required. The optional VOICE_ENGINE setting selects the local recognizer (vosk by default, or pocketsphinx). The seven-slide pitch deck is available at /idea-deck.html.
