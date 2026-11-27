# Build and test Portfolio.Resilience (Java port) without Maven.
# Requires only a JDK 21+ (javac/java on PATH).
#
# Usage:
#   .\build.ps1            # compile + run TestRunner and ConformanceRunner
#   .\build.ps1 -SkipTests # compile only
#   .\build.ps1 -WithJUnit # additionally compile + run JUnit 5 tests
#                          # (needs lib\junit-platform-console-standalone-*.jar;
#                          #  download once from Maven Central — see README)
#   .\build.ps1 -WithServlet # additionally compile the optional servlet
#                          #  filter (needs lib\jakarta.servlet-api-*.jar)
#   .\build.ps1 -WithOtel   # additionally compile the optional OTel sinks
#                          #  (needs lib\opentelemetry-api-*.jar + context)
param(
    [switch]$SkipTests,
    [switch]$WithJUnit,
    [switch]$WithServlet,
    [switch]$WithOtel
)

# NOTE: keep ErrorActionPreference at Continue — javac writes benign
# "Note:" diagnostics to stderr which PowerShell would otherwise surface
# as NativeCommandError under Stop.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$mainSrc = Get-ChildItem -Recurse src\main\java -Filter *.java | ForEach-Object FullName
$testSrc = @(
    "src\test\java\io\github\sancy1\portfolioresilience\TestRunner.java",
    "src\test\java\io\github\sancy1\portfolioresilience\ConformanceRunner.java"
)

Write-Host "== Compiling main sources ==" -ForegroundColor Cyan
javac -d target\classes $mainSrc
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($SkipTests) { Write-Host "Done (tests skipped)."; exit 0 }

Write-Host "== Compiling test runners ==" -ForegroundColor Cyan
javac -cp target\classes -d target\test-classes $testSrc
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$cp = "target\classes;target\test-classes"

Write-Host "`n== TestRunner ==" -ForegroundColor Cyan
java -cp $cp io.github.sancy1.portfolioresilience.TestRunner
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n== ConformanceRunner ==" -ForegroundColor Cyan
java -cp $cp io.github.sancy1.portfolioresilience.ConformanceRunner
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($WithJUnit) {
    $junitJar = Get-ChildItem lib -Filter "junit-platform-console-standalone-*.jar" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $junitJar) {
        Write-Host "`n== JUnit ==" -ForegroundColor Red
        Write-Host "No junit-platform-console-standalone jar in lib\. Download it once:" -ForegroundColor Yellow
        Write-Host "  Invoke-WebRequest -Uri https://repo1.maven.org/maven2/org/junit/platform/junit-platform-console-standalone/1.10.2/junit-platform-console-standalone-1.10.2.jar -OutFile lib\junit-platform-console-standalone-1.10.2.jar"
        exit 1
    }

    Write-Host "`n== JUnit tests ==" -ForegroundColor Cyan
    $junitSrc = Get-ChildItem -Recurse src\test\java -Filter *.java |
        Where-Object { $_.Name -ne "TestRunner.java" -and $_.Name -ne "ConformanceRunner.java" } |
        ForEach-Object FullName
    javac -cp "target\classes;$($junitJar.FullName)" -d target\test-classes $junitSrc
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    java -jar $junitJar.FullName execute --class-path "target\classes;target\test-classes" --scan-class-path target\test-classes
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if ($WithServlet) {
    $servletJar = Get-ChildItem lib -Filter "jakarta.servlet-api-*.jar" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $servletJar) {
        Write-Host "`n== Servlet filter ==" -ForegroundColor Red
        Write-Host "No jakarta.servlet-api jar in lib\. Download it once:" -ForegroundColor Yellow
        Write-Host "  Invoke-WebRequest -Uri https://repo1.maven.org/maven2/jakarta/servlet/jakarta.servlet-api/6.0.0/jakarta.servlet-api-6.0.0.jar -OutFile lib\jakarta.servlet-api-6.0.0.jar"
        exit 1
    }

    Write-Host "`n== Servlet filter (optional) ==" -ForegroundColor Cyan
    $servletSrc = Get-ChildItem -Recurse src\optional\java\io\github\sancy1\portfolioresilience\servlet -Filter *.java -ErrorAction SilentlyContinue |
        ForEach-Object FullName
    if ($servletSrc) {
        New-Item -ItemType Directory -Force target\optional-classes | Out-Null
        javac -cp "target\classes;$($servletJar.FullName)" -d target\optional-classes $servletSrc
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Write-Host "Compiled $($servletSrc.Count) optional source file(s) -> target\optional-classes"
    } else {
        Write-Host "No optional sources found."
    }
}

if ($WithOtel) {
    $otelJars = (Get-ChildItem lib -Filter "opentelemetry-*.jar" -ErrorAction SilentlyContinue |
        ForEach-Object FullName) -join ';'
    if (-not $otelJars) {
        Write-Host "`n== OTel sinks ==" -ForegroundColor Red
        Write-Host "No opentelemetry jars in lib\. Download opentelemetry-api + opentelemetry-context (1.49.0) from Maven Central." -ForegroundColor Yellow
        exit 1
    }

    Write-Host "`n== OTel sinks (optional) ==" -ForegroundColor Cyan
    $otelSrc = Get-ChildItem -Recurse src\optional\java\io\github\sancy1\portfolioresilience\otel -Filter *.java -ErrorAction SilentlyContinue |
        ForEach-Object FullName
    if ($otelSrc) {
        New-Item -ItemType Directory -Force target\optional-classes | Out-Null
        javac -cp "target\classes;$otelJars" -d target\optional-classes $otelSrc
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Write-Host "Compiled $($otelSrc.Count) optional source file(s) -> target\optional-classes"
    } else {
        Write-Host "No optional OTel sources found."
    }
}

Write-Host "`nAll checks passed." -ForegroundColor Green
