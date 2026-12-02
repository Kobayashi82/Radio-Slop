# Cierra la emisora y el productor (y los modelos que tenga abiertos el productor).
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and $_.CommandLine -match '-m radio (emitir|producir)'
} | ForEach-Object { taskkill /PID $_.ProcessId /T /F }
