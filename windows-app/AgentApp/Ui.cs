using System.Text.Json.Nodes;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace AgentApp;

/// <summary>Small helpers shared by the window code.</summary>
public static class Ui
{
    public static string Version { get; } = typeof(Ui).Assembly.GetName().Version is { } v ? $"{v.Major}.{v.Minor}.{v.Build}" : "";

    public static string Str(JsonNode? n)
    {
        if (n is JsonValue v && v.TryGetValue<string>(out var s)) return s;
        return n?.ToString() ?? "";
    }

    public static long Num(JsonNode? n)
    {
        if (n is JsonValue v)
        {
            if (v.TryGetValue<long>(out var l)) return l;
            if (v.TryGetValue<double>(out var d)) return (long)d;
        }
        return 0;
    }

    public static bool Flag(JsonNode? n) => n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    public static SolidColorBrush Good(FrameworkElement e) => Brush(e, 0x0F7B0F, 0x6CCB5F);
    public static SolidColorBrush Bad(FrameworkElement e) => Brush(e, 0xC42B1C, 0xFF99A4);
    public static SolidColorBrush Warn(FrameworkElement e) => Brush(e, 0x9D5D00, 0xFCE100);

    private static SolidColorBrush Brush(FrameworkElement e, int light, int dark)
    {
        var c = e.ActualTheme == ElementTheme.Dark ? dark : light;
        return new SolidColorBrush(Windows.UI.Color.FromArgb(255, (byte)(c >> 16), (byte)(c >> 8), (byte)c));
    }

    public static string Ago(long secs)
    {
        var d = DateTimeOffset.UtcNow - DateTimeOffset.FromUnixTimeSeconds(secs);
        if (d.TotalMinutes < 1) return "just now";
        if (d.TotalMinutes < 60) return $"{(int)d.TotalMinutes} min ago";
        if (d.TotalHours < 24) return $"{(int)d.TotalHours} h ago";
        if (d.TotalDays < 7) return $"{(int)d.TotalDays} d ago";
        return DateTimeOffset.FromUnixTimeSeconds(secs).LocalDateTime.ToString("d MMM yyyy");
    }

    public static string Friendly(string tool) => tool switch
    {
        "run_command" => "Ran a command",
        "read_file" => "Read a file",
        "write_file" => "Wrote a file",
        "edit_file" => "Edited a file",
        "list_files" or "list_dir" => "Looked at a folder",
        "search_files" or "grep" => "Searched files",
        "fetch_url" or "web_fetch" => "Opened a web page",
        "web_search" => "Searched the web",
        "memory_save" => "Saved a note",
        "memory_delete" => "Removed a note",
        "memory_list" => "Looked at notes",
        "update_tasks" => "Updated the steps",
        "delegate" => "Asked a helper",
        "read_output" => "Read earlier output",
        "stop_process" => "Stopped a process",
        _ when tool.StartsWith("mcp__") => "Used " + tool.Split("__").Last().Replace('_', ' '),
        "" => "Did something",
        _ => char.ToUpper(tool[0]) + tool[1..].Replace('_', ' '),
    };

    public static string Summarize(string tool, JsonNode? input)
    {
        if (input is not JsonObject o) return "";
        foreach (var key in new[] { "command", "path", "url", "query", "task", "pattern", "text" })
            if (o[key] != null) return Str(o[key]).ReplaceLineEndings(" ");
        foreach (var kv in o) return Str(kv.Value).ReplaceLineEndings(" ");
        return "";
    }
}
