// J.A.R.V.I.S. - lançador nativo do Windows (Jarvis.exe).
//
// Por que um lançador e não o app inteiro "congelado"? O Jarvis guarda .env,
// memória (jarvis_memory.db), configurações e logs AO LADO do código, e o
// atualizador automático troca os arquivos .py. Um .exe congelado (PyInstaller)
// esconderia o código dentro do .exe e quebraria as duas coisas. Este lançador
// é um .exe de verdade, com ícone, que:
//   1) se o Jarvis já está aberto, traz a janela para frente;
//   2) se já está instalado, abre direto (pythonw, sem janela preta);
//   3) se é a primeira vez (ou tem atualização pendente), roda o instalador
//      abrir_jarvis.ps1 numa janela visível, que prepara tudo e abre.
// Compilado com o csc.exe do próprio Windows (tools\launcher\compilar.bat).

using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("J.A.R.V.I.S.")]
[assembly: System.Reflection.AssemblyProduct("J.A.R.V.I.S. - Stark Industries Mark VII")]
[assembly: System.Reflection.AssemblyDescription("Assistente de voz J.A.R.V.I.S.")]
[assembly: System.Reflection.AssemblyVersion("1.4.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.4.0.0")]

internal static class JarvisLauncher
{
    private const string MutexName = "JarvisStarkMarkVII_SingleInstance";
    private const string WindowTitle = "J.A.R.V.I.S. // STARK INDUSTRIES MARK VII";
    private const string Caption = "J.A.R.V.I.S.";

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr FindWindow(string lpClassName, string lpWindowName);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [STAThread]
    private static int Main(string[] args)
    {
        string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        try
        {
            if (BringExistingToFront())
            {
                return 0;
            }

            string pythonw = Path.Combine(baseDir, @".venv\Scripts\pythonw.exe");
            string stamp = Path.Combine(baseDir, @".venv\.jarvis-dependencias-ok");
            string env = Path.Combine(baseDir, ".env");
            string pending = Path.Combine(baseDir, @"atualizacao_pendente\update_pendente.json");
            string installer = Path.Combine(baseDir, "abrir_jarvis.ps1");

            bool ready = File.Exists(pythonw) && File.Exists(stamp) && File.Exists(env) && !File.Exists(pending);
            bool forceSetup = Array.Exists(args, a => a.Equals("--instalar", StringComparison.OrdinalIgnoreCase));

            if (!ready || forceSetup)
            {
                if (!File.Exists(installer))
                {
                    Fail("Não encontrei o abrir_jarvis.ps1 na pasta do Jarvis:\n" + baseDir +
                         "\n\nBaixe o pacote de novo ou avise o Dog.");
                    return 2;
                }
                var setup = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -File \"" + installer + "\"");
                setup.WorkingDirectory = baseDir;
                setup.UseShellExecute = false;
                Process.Start(setup);
                return 0;
            }

            var psi = new ProcessStartInfo(pythonw, "-m jarvis");
            psi.WorkingDirectory = baseDir;
            psi.UseShellExecute = false;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            Process proc = Process.Start(psi);

            // Se o Python morrer logo de cara, mostra o motivo em vez de sumir calado.
            if (proc != null && proc.WaitForExit(4000) && proc.ExitCode != 0)
            {
                Fail("O Jarvis fechou ao abrir (código " + proc.ExitCode + ").\n\n" +
                     "Veja o arquivo logs\\diagnostico-jarvis.txt na pasta do Jarvis, " +
                     "ou abra pelo CLIQUE-PARA-ABRIR-O-JARVIS.bat para ver a mensagem.\n\n" + baseDir);
                return proc.ExitCode;
            }
            return 0;
        }
        catch (Exception ex)
        {
            Fail("Não consegui abrir o Jarvis: " + ex.Message + "\n\nPasta: " + baseDir);
            return 1;
        }
    }

    private static bool BringExistingToFront()
    {
        Mutex existing;
        if (!Mutex.TryOpenExisting(MutexName, out existing))
        {
            return false;
        }
        existing.Dispose();
        IntPtr hwnd = FindWindow(null, WindowTitle);
        if (hwnd != IntPtr.Zero)
        {
            ShowWindow(hwnd, 9); // SW_RESTORE
            SetForegroundWindow(hwnd);
        }
        return true;
    }

    private static void Fail(string message)
    {
        MessageBox.Show(message, Caption, MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }
}
