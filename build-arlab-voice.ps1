$ErrorActionPreference = 'Stop'
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android/Sdk' }
$jar = Join-Path $sdk 'platforms/android-35/android.jar'
$d8 = Join-Path $sdk 'build-tools/36.0.0/d8.bat'
if (!(Test-Path $jar) -or !(Test-Path $d8)) { throw 'Android SDK platform 35 and build-tools 36.0.0 are required' }
$dest = Join-Path $env:LOCALAPPDATA 'AndroidCallAudioBridge'
$null = New-Item -ItemType Directory -Force $dest
$previous = $env:JAVA_TOOL_OPTIONS
try {
    $env:JAVA_TOOL_OPTIONS = "$previous -XX:ActiveProcessorCount=2 -Xint"
    javac -encoding UTF-8 --release 11 -cp $jar -d $dest (Join-Path $PSScriptRoot 'ArlabCall.java')
    if ($LASTEXITCODE) { throw 'ArlabCall compilation failed' }
    & $d8 --min-api 31 --lib $jar --output $dest (Join-Path $dest 'ArlabCall.class')
    if ($LASTEXITCODE) { throw 'Android dex compilation failed' }
    Get-FileHash (Join-Path $dest 'classes.dex')

} finally {
    $env:JAVA_TOOL_OPTIONS = $previous
}
