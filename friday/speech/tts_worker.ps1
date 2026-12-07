param()

# Long-lived Windows SAPI worker for Friday.
#
# Protocol (one command per line on stdin, "COMMAND<TAB>base64-utf8-payload"):
#   SPEAK, VOICE, RATE, VOLUME, LIST, STOP, EXIT
# Replies (one per line on stdout, "KIND|base64-utf8-payload"):
#   READY, VOICE, VOICES, END, STOPPED, ERROR
#
# Why this is written the way it is:
# * A PowerShell script block used as a .NET event handler (the old
#   SpeakCompleted handler) cannot run while the script is blocked in
#   Console.In.ReadLine(), so "END" was never sent and Friday believed it was
#   speaking for up to a minute. Here stdin is read on a background .NET thread
#   and the main loop polls the synthesizer state instead.
# * Console output is written WITHOUT a byte-order mark, otherwise the first
#   line ("READY") arrives as "\ufeffREADY" and the Python side never sees it.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
try { [Console]::OutputEncoding = $utf8NoBom } catch { }
try { [Console]::InputEncoding = $utf8NoBom } catch { }

function Out-Line([string]$Text) {
    [Console]::Out.WriteLine($Text)
    [Console]::Out.Flush()
}

function Encode-Text([string]$Text) {
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    return [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($Text))
}

function Decode-Text([string]$Value) {
    if ([string]::IsNullOrWhiteSpace($Value)) { return "" }
    return [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Value.Trim()))
}

Add-Type -TypeDefinition @"
using System;
using System.Collections.Concurrent;
using System.IO;
using System.Text;
using System.Threading;

public static class FridayStdin
{
    public static readonly ConcurrentQueue<string> Lines = new ConcurrentQueue<string>();
    public static volatile bool Closed = false;

    public static void Start()
    {
        Thread worker = new Thread(delegate ()
        {
            try
            {
                StreamReader reader = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false));
                string line;
                while ((line = reader.ReadLine()) != null)
                {
                    Lines.Enqueue(line);
                }
            }
            catch (Exception)
            {
            }
            Closed = true;
        });
        worker.IsBackground = true;
        worker.Start();
    }
}
"@

$synth = $null
try {
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try { $synth.SetOutputToDefaultAudioDevice() } catch { }
    $synth.Volume = 100
    $synth.Rate = 0

    [FridayStdin]::Start()
    Out-Line ("READY|" + (Encode-Text $synth.Voice.Name))

    $speaking = $false
    $speakStarted = [DateTime]::UtcNow
    $ready = [System.Speech.Synthesis.SynthesizerState]::Ready
    $exit = $false

    while (-not $exit) {
        $line = $null
        if (-not [FridayStdin]::Lines.TryDequeue([ref]$line)) {
            if ([FridayStdin]::Closed) { break }
            if ($speaking) {
                $age = ([DateTime]::UtcNow - $speakStarted).TotalMilliseconds
                if ($age -gt 300 -and $synth.State -eq $ready) {
                    $speaking = $false
                    Out-Line "END"
                }
            }
            Start-Sleep -Milliseconds 40
            continue
        }
        if ([string]::IsNullOrWhiteSpace($line)) { continue }

        $parts = $line -split "`t", 2
        $command = $parts[0].Trim([char]0xFEFF).Trim()
        $payload = if ($parts.Length -gt 1) { $parts[1] } else { "" }

        try {
            switch ($command) {
                'SPEAK' {
                    $text = Decode-Text $payload
                    if (-not [string]::IsNullOrWhiteSpace($text)) {
                        $synth.SpeakAsync($text) | Out-Null
                        $speaking = $true
                        $speakStarted = [DateTime]::UtcNow
                    }
                }
                'VOICE' {
                    $name = Decode-Text $payload
                    if (-not [string]::IsNullOrWhiteSpace($name)) {
                        $synth.SelectVoice($name)
                        Out-Line ("VOICE|" + (Encode-Text $synth.Voice.Name))
                    }
                }
                'RATE' {
                    $value = [int](Decode-Text $payload)
                    if ($value -lt -10) { $value = -10 }
                    if ($value -gt 10) { $value = 10 }
                    $synth.Rate = $value
                }
                'VOLUME' {
                    $value = [int](Decode-Text $payload)
                    if ($value -lt 0) { $value = 0 }
                    if ($value -gt 100) { $value = 100 }
                    $synth.Volume = $value
                }
                'LIST' {
                    $items = @()
                    foreach ($voice in $synth.GetInstalledVoices()) {
                        if (-not $voice.Enabled) { continue }
                        $info = $voice.VoiceInfo
                        $items += [pscustomobject]@{
                            name     = $info.Name
                            culture  = $info.Culture.DisplayName
                            language = $info.Culture.Name
                            gender   = $info.Gender.ToString()
                        }
                    }
                    $json = ConvertTo-Json -InputObject @($items) -Compress -Depth 3
                    if ($null -eq $json) { $json = '[]' }
                    Out-Line ("VOICES|" + (Encode-Text $json))
                }
                'STOP' {
                    $synth.SpeakAsyncCancelAll()
                    $speaking = $false
                    Out-Line "STOPPED"
                }
                'EXIT' { $exit = $true }
                default { }
            }
        } catch {
            Out-Line ("ERROR|" + (Encode-Text $_.Exception.Message))
        }
    }
} catch {
    Out-Line ("ERROR|" + (Encode-Text $_.Exception.Message))
    exit 1
} finally {
    if ($null -ne $synth) {
        try { $synth.SpeakAsyncCancelAll() } catch { }
        try { $synth.Dispose() } catch { }
    }
}
