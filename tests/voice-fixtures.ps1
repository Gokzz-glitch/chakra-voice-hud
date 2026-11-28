param([string]$Destination = (Join-Path $env:TEMP 'chakra-hud-synthetic-speech'))
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force $Destination | Out-Null
$phrases = [ordered]@{
    room='Please turn the light on'; unaddressed='mark this frame'; start='Chakra start procedure';
    frame='Chakra mark this frame ascending colon six millimeters'; correct='Chakra correct size to sixteen';
    confirm='Chakra confirm finding'; history='Chakra check prior pathology'; end='Chakra end procedure';
    close='Chakra confirm close'
}
foreach($key in $phrases.Keys) {
    $voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $wav = Join-Path $Destination "$key.wav"
    try { $voice.SetOutputToWaveFile($wav); $voice.Speak($phrases[$key]) } finally { $voice.Dispose() }
    & ffmpeg -y -loglevel error -i $wav -ar 16000 -ac 1 -f s16le (Join-Path $Destination "$key.pcm")
    if ($LASTEXITCODE) { throw 'Audio conversion failed' }
}
