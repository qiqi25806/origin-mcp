# Conda Runtime for This Repository

## Fixed installation

The Anaconda root for this Windows machine is:

```text
E:\Anaconda
```

Validated on 2026-07-16:

- Activation script: `E:\Anaconda\Scripts\activate.bat`
- Conda executable: `E:\Anaconda\Scripts\conda.exe`
- Conda version: `24.5.0`

## Interactive terminal

Use the user-provided command to open an activated Anaconda command prompt:

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

## Automation and subagents

Automation must not depend on shell activation or `PATH`. Use the absolute executable:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env list
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python --version
```

The dedicated environment for this project is named `origin-mcp`.
