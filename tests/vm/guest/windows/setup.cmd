@echo off
echo Windows is installed, configuring it > COM1
mkdir C:\smartie
copy "%~dp0agent.cmd" C:\smartie\agent.cmd > COM1
if errorlevel 1 goto failed
schtasks /create /f /tn smartie /sc onstart /ru SYSTEM /rl highest /tr C:\smartie\agent.cmd > COM1 2>&1
if errorlevel 1 goto failed
rem Only the installer has network access.
cscript //nologo C:\Windows\System32\slmgr.vbs /ato > COM1 2>&1
cscript //nologo C:\Windows\System32\slmgr.vbs /xpr > COM1 2>&1
powershell -NoProfile -NonInteractive -Command "if (-not (Get-CimInstance SoftwareLicensingProduct -Filter 'LicenseStatus = 1' -ErrorAction Stop | Where-Object ApplicationID -eq '55c92734-d682-4d71-983e-d6ec3f16059f')) { exit 1 }" > COM1 2>&1
if errorlevel 1 (
    echo Could not verify Windows activation. > COM1
    goto failed
)
sc config wuauserv start= disabled > COM1
powercfg /h off
echo 0 > COM2
goto done

:failed
echo 1 > COM2

:done
shutdown /s /t 5
