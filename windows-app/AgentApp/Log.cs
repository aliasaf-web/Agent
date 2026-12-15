namespace AgentApp;

public static class Log
{
    private static readonly string PathName = System.IO.Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "agent", "window.log");

    public static void Write(string line)
    {
        try
        {
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(PathName)!);
            var info = new FileInfo(PathName);
            if (info.Exists && info.Length > 500_000) File.Delete(PathName);
            File.AppendAllText(PathName, $"{DateTime.Now:s} {line}{Environment.NewLine}");
        }
        catch { }
    }
}
