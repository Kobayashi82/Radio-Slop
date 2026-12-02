# Arranca la emisora y el productor, sin ventanas. Si ya estaban en marcha, no hace nada.
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'
$marcha = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | ForEach-Object CommandLine
foreach ($orden in 'emitir', 'producir') {
    if ($marcha -match "-m radio $orden") { "$orden ya estaba en marcha"; continue }
    # Como proceso de WMI no depende de la ventana desde la que se lanza.
    $cmd = "cmd /c set PYTHONUTF8=1&& .venv\Scripts\python.exe -m radio $orden > data\$orden.log 2>&1"
    $inicio = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
    $r = Invoke-CimMethod Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $PSScriptRoot; ProcessStartupInformation = $inicio }
    "${orden}: arrancado ($($r.ReturnValue))"
}
