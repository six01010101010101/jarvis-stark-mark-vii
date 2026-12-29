@echo off
rem Compila o Jarvis.exe (lancador nativo) com o compilador C# do proprio Windows.
rem Uso: duplo clique, ou rodar a partir de qualquer pasta.
setlocal
set "HERE=%~dp0"
set "ROOT=%HERE%..\.."
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
    echo [ERRO] Compilador C# do Windows nao encontrado ^(.NET Framework 4^).
    exit /b 1
)
"%CSC%" /nologo /target:winexe /optimize+ /platform:anycpu ^
    /win32icon:"%ROOT%\assets\jarvis.ico" ^
    /reference:System.Windows.Forms.dll ^
    /out:"%ROOT%\Jarvis.exe" "%HERE%JarvisLauncher.cs"
exit /b %ERRORLEVEL%
