using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class BrowserLauncher
{
    private static readonly string Record = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Shortownia", "web-server.json");

    private static string ActiveAddress()
    {
        try
        {
            var parser = new JavaScriptSerializer();
            var record = parser.Deserialize<Dictionary<string, object>>(File.ReadAllText(Record));
            int port = Convert.ToInt32(record["port"]);
            if (port < 1 || port > 65535) return null;
            string address = "http://127.0.0.1:" + port;
            var request = (HttpWebRequest)WebRequest.Create(address + "/api/state");
            request.Proxy = null;
            request.Timeout = 1500;
            request.ReadWriteTimeout = 1500;
            using (var response = request.GetResponse())
            using (var reader = new StreamReader(response.GetResponseStream()))
            {
                var state = parser.Deserialize<Dictionary<string, object>>(reader.ReadToEnd());
                if (Convert.ToString(state["instance"]) == Convert.ToString(record["instance"]))
                    return address;
            }
        }
        catch (Exception)
        {
            return null;
        }
        return null;
    }

    [STAThread]
    private static void Main()
    {
        try
        {
            using (var mutex = new Mutex(false, @"Local\ShortowniaBrowserLauncher"))
            {
                bool acquired;
                try { acquired = mutex.WaitOne(TimeSpan.FromSeconds(60)); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) return;
                try
                {
                    string address = ActiveAddress();
                    if (address == null)
                    {
                        string directory = AppDomain.CurrentDomain.BaseDirectory;
                        var start = new ProcessStartInfo(Path.Combine(directory, "Shortownia.exe"), "--web --no-browser");
                        start.UseShellExecute = false;
                        start.CreateNoWindow = true;
                        start.WorkingDirectory = directory;
                        Process.Start(start);
                        var deadline = DateTime.UtcNow.AddSeconds(45);
                        while (address == null && DateTime.UtcNow < deadline)
                        {
                            Thread.Sleep(250);
                            address = ActiveAddress();
                        }
                    }
                    if (address == null)
                        throw new InvalidOperationException("Nie udało się uruchomić lokalnego serwera. Zamknij okno desktopowe Shortowni i spróbuj ponownie.");
                    Process.Start(new ProcessStartInfo(address) { UseShellExecute = true });
                }
                finally { mutex.ReleaseMutex(); }
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Shortownia", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
    }
}
