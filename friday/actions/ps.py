"""Helpers for the few Windows operations that need PowerShell or netsh.

Rule: scripts passed to :func:`run_ps` are **constants** defined in this
project. No user text and no model output is ever interpolated into a script,
except for values that were first validated against a strict character
allowlist by the caller.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass

_NO_WINDOW = 0x08000000
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", _NO_WINDOW)


@dataclass
class CommandResult:
    ok: bool
    code: int
    stdout: str = ""
    stderr: str = ""
    error: str = ""

    def json(self) -> object | None:
        text = self.stdout.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None


def powershell_exe() -> str | None:
    """Locate PowerShell (Windows PowerShell 5.1 first, then pwsh)."""
    for name in ("powershell.exe", "pwsh.exe"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _run(argv: list[str], timeout: float) -> CommandResult:
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(False, -1, error="The program was not found.")
    except subprocess.TimeoutExpired:
        return CommandResult(False, -1, error="The command timed out.")
    except OSError as exc:
        return CommandResult(False, -1, error=str(exc))
    return CommandResult(
        ok=completed.returncode == 0,
        code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        error="" if completed.returncode == 0 else (completed.stderr or "").strip(),
    )


def run_ps(script: str, timeout: float = 20.0) -> CommandResult:
    """Run a fixed, internally defined PowerShell script."""
    exe = powershell_exe()
    if exe is None:
        return CommandResult(False, -1, error="PowerShell is not available.")
    argv = [
        exe,
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        script,
    ]
    return _run(argv, timeout)


def run_command(argv: list[str], timeout: float = 20.0) -> CommandResult:
    """Run a fixed argument list (no shell, no string concatenation)."""
    return _run(argv, timeout)


# --------------------------------------------------------------------------
# Fixed scripts. Keep them free of interpolation of untrusted values.
# --------------------------------------------------------------------------
SCRIPT_WIFI_ADAPTER = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-NetAdapter -Physical | Where-Object {"
    " $_.InterfaceDescription -match 'Wi-?Fi|Wireless|WLAN' } |"
    " Select-Object -First 1 Name,InterfaceDescription,Status | ConvertTo-Json -Compress"
)

SCRIPT_BLUETOOTH_RADIO = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-PnpDevice -Class Bluetooth | Where-Object {"
    " $_.FriendlyName -match 'Bluetooth' } |"
    " Select-Object -First 1 FriendlyName,Status,InstanceId | ConvertTo-Json -Compress"
)

SCRIPT_GPU_NAMES = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-CimInstance -ClassName Win32_VideoController |"
    " Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress"
)

SCRIPT_BRIGHTNESS_GET = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness |"
    " Select-Object -First 1 CurrentBrightness | ConvertTo-Json -Compress"
)


def script_brightness_set(percent: int) -> str:
    """Fixed script; ``percent`` is an int already clamped to 0..100."""
    value = max(0, min(100, int(percent)))
    return (
        "$ErrorActionPreference='Stop';"
        f"$b=[int]{value};"
        "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods) |"
        " ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName WmiSetBrightness"
        " -Arguments @{ Timeout = [uint32]1; Brightness = [byte]$b } | Out-Null };"
        "'OK'"
    )


def script_pnp_set(instance_id: str, enable: bool) -> str:
    """Enable/disable one PnP device.

    ``instance_id`` is validated by the caller against
    :data:`friday.actions.radios.INSTANCE_ID_RE` and re-checked here, so the
    value can only contain identifier characters.
    """
    import re

    if not re.fullmatch(r"[A-Za-z0-9\\_\-&.{}\[\]]{1,200}", instance_id):
        raise ValueError("unsafe device instance id")
    action = "Enable-PnpDevice" if enable else "Disable-PnpDevice"
    return (
        "$ErrorActionPreference='Stop';"
        f"{action} -InstanceId '{instance_id}' -Confirm:$false -ErrorAction Stop |"
        " Out-Null; 'OK'"
    )


# --------------------------------------------------------------------------
# Windows.Devices.Radios (WinRT). This is the supported way to switch the Wi-Fi and
# Bluetooth *software radio* and it does not need administrator rights, unlike disabling
# the adapter with netsh or Disable-PnpDevice. Windows PowerShell 5.1 only.
# --------------------------------------------------------------------------
_RADIO_PRELUDE = (
    "$ErrorActionPreference='Stop';"
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
    "$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{"
    "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
    "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];"
    "function Await($op,$type){$t=$asTask.MakeGenericMethod($type).Invoke($null,@($op));"
    "$t.Wait(-1)|Out-Null;$t.Result};"
    "[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]|Out-Null;"
    "[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime]|Out-Null;"
    "[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime]|Out-Null;"
    "Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) "
    "([Windows.Devices.Radios.RadioAccessStatus])|Out-Null;"
    "$radios=Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) "
    "([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]);"
)

_RADIO_KINDS = {"wifi": "WiFi", "bluetooth": "Bluetooth"}


def script_radio_state(kind: str) -> str:
    """Report the software-radio state as JSON ({"State":"On"} or nothing)."""
    wanted = _RADIO_KINDS[kind]
    return (
        _RADIO_PRELUDE
        + f"$r=$radios|Where-Object{{$_.Kind -eq '{wanted}'}}|Select-Object -First 1;"
        "if($r){[pscustomobject]@{Name=$r.Name;State=$r.State.ToString()}|ConvertTo-Json -Compress}"
    )


def script_radio_set(kind: str, enabled: bool) -> str:
    """Switch the software radio. ``kind`` and the state come from fixed allowlists."""
    wanted = _RADIO_KINDS[kind]
    state = "On" if enabled else "Off"
    return (
        _RADIO_PRELUDE
        + f"$r=$radios|Where-Object{{$_.Kind -eq '{wanted}'}}|Select-Object -First 1;"
        "if(-not $r){'NORADIO';exit 0};"
        f"$res=Await ($r.SetStateAsync([Windows.Devices.Radios.RadioState]::{state})) "
        "([Windows.Devices.Radios.RadioAccessStatus]);"
        "$res.ToString()"
    )
