@echo off
rem Launch the freecode desktop app. The proxy hook starts with its main process.
start "" "%LOCALAPPDATA%\Programs\freecode\freecode.exe"
echo freecode started. Proxy will listen on the port in config.json (default 5218).
