@echo off
REM Build and test Portfolio.Resilience (Java port) without Maven.
REM Requires JDK 21+ (javac/java on PATH).
REM Usage: build.bat [--skip-tests]
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist target\classes mkdir target\classes
if not exist target\test-classes mkdir target\test-classes

echo == Compiling main sources ==
set "SRCS="
for /r src\main\java %%f in (*.java) do set "SRCS=!SRCS! "%%f""
javac -d target\classes !SRCS!
if errorlevel 1 exit /b 1

if /i "%~1"=="--skip-tests" (
    echo Done ^(tests skipped^).
    exit /b 0
)

echo == Compiling test runners ==
javac -cp target\classes -d target\test-classes "src\test\java\io\github\sancy1\portfolioresilience\TestRunner.java" "src\test\java\io\github\sancy1\portfolioresilience\ConformanceRunner.java"
if errorlevel 1 exit /b 1

echo.
echo == TestRunner ==
java -cp "target\classes;target\test-classes" io.github.sancy1.portfolioresilience.TestRunner
if errorlevel 1 exit /b 1

echo.
echo == ConformanceRunner ==
java -cp "target\classes;target\test-classes" io.github.sancy1.portfolioresilience.ConformanceRunner
if errorlevel 1 exit /b 1

echo.
echo All checks passed.
exit /b 0
