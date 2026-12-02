# Compila la app en data\app\RadioSlop.apk, sin Gradle: aapt2, javac, d8, zipalign y apksigner.
# Necesita JDK 17 (%LOCALAPPDATA%\Programs\jdk-17) y el SDK de Android (plataforma 34 y build-tools 34.0.0).
# La clave de firma está en android\keys (no se sube a Git): hay que conservarla para poder actualizar la app.
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot
$version = (Get-Content "$PSScriptRoot\version.txt" -Raw).Trim()
$p = $version.Split('.')
$codigo = [int]$p[0] * 10000 + [int]$p[1] * 100 + [int]$p[2]
$jdk = if ($env:JAVA_HOME) { $env:JAVA_HOME } else { "$env:LOCALAPPDATA\Programs\jdk-17" }
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "$env:LOCALAPPDATA\Android\Sdk" }
$bt = "$sdk\build-tools\34.0.0"; $plataforma = "$sdk\platforms\android-34\android.jar"
foreach ($x in "$jdk\bin\javac.exe", "$bt\aapt2.exe", $plataforma) { if (-not (Test-Path $x)) { throw "Falta $x" } }
$env:JAVA_HOME = $jdk; $env:PATH = "$jdk\bin;$env:PATH"
function Lanza([string]$exe, [string[]]$a) { & $exe @a; if ($LASTEXITCODE -ne 0) { throw "$exe ha fallado ($LASTEXITCODE)" } }
$b = "$PSScriptRoot\build"
if (Test-Path $b) { Remove-Item -Recurse -Force $b }
New-Item -ItemType Directory -Force "$b\gen", "$b\clases", "$b\dex", "$raiz\data\app" | Out-Null
Lanza "$bt\aapt2.exe" @('compile', '--dir', "$PSScriptRoot\res", '-o', "$b\res.zip")
Lanza "$bt\aapt2.exe" @('link', '-o', "$b\base.apk", '-I', $plataforma, '--manifest', "$PSScriptRoot\AndroidManifest.xml", '--java', "$b\gen",
    '--min-sdk-version', '24', '--target-sdk-version', '34', '--version-code', "$codigo", '--version-name', $version, "$b\res.zip")
$fuentes = @(Get-ChildItem -Recurse "$PSScriptRoot\src", "$b\gen" -Filter *.java | ForEach-Object FullName)
Lanza 'javac' (@('-encoding', 'UTF-8', '-source', '11', '-target', '11', '-nowarn', '-Xlint:-options', '-classpath', $plataforma, '-d', "$b\clases") + $fuentes)
$clases = @(Get-ChildItem -Recurse "$b\clases" -Filter *.class | ForEach-Object FullName)
Lanza "$bt\d8.bat" (@('--release', '--min-api', '24', '--lib', $plataforma, '--output', "$b\dex") + $clases)
Copy-Item "$b\base.apk" "$b\sin.apk"
Push-Location "$b\dex"; try { Lanza 'jar' @('uf', "$b\sin.apk", 'classes.dex') } finally { Pop-Location }
Lanza "$bt\zipalign.exe" @('-f', '-p', '4', "$b\sin.apk", "$b\alineada.apk")
$ks = "$PSScriptRoot\keys\radioslop.jks"; $pf = "$ks.password.txt"
if (-not (Test-Path $ks)) {
    New-Item -ItemType Directory -Force "$PSScriptRoot\keys" | Out-Null
    $bytes = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    Set-Content $pf (($bytes | ForEach-Object { $_.ToString('x2') }) -join '') -NoNewline -Encoding ASCII
    $c = (Get-Content $pf -Raw).Trim()
    Lanza 'keytool' @('-genkeypair', '-keystore', $ks, '-alias', 'radio', '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
        '-storepass', $c, '-keypass', $c, '-dname', 'CN=Radio Slop')
}
$apk = "$raiz\data\app\RadioSlop.apk"
Lanza "$bt\apksigner.bat" @('sign', '--ks', $ks, '--ks-key-alias', 'radio', '--ks-pass', "file:$pf", '--out', $apk, "$b\alineada.apk")
Lanza "$bt\apksigner.bat" @('verify', $apk)
Remove-Item "$apk.idsig" -ErrorAction SilentlyContinue
[IO.File]::WriteAllText("$raiz\data\app\RadioSlop.json", "{`"version`": `"$version`", `"codigo`": $codigo}")
"Radio Slop $version -> $apk ($([Math]::Round((Get-Item $apk).Length / 1KB)) KB)"
