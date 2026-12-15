using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;

namespace AgentApp;

/// <summary>Talks to the agent engine (agent-cli.exe --engine) over JSON lines.</summary>
public sealed class EngineClient : IDisposable
{
    private Process? _proc;
    private StreamWriter? _in;
    private int _next;
    private readonly ConcurrentDictionary<int, TaskCompletionSource<JsonObject>> _pending = new();
    private readonly object _writeLock = new();
    private readonly TaskCompletionSource _ready = new();

    public event Action<JsonObject>? EventReceived;
    public event Action? Exited;

    public static string FindEngine()
    {
        var env = Environment.GetEnvironmentVariable("AGENT_ENGINE");
        if (!string.IsNullOrEmpty(env) && File.Exists(env)) return env;
        return Path.Combine(AppContext.BaseDirectory, "engine", "agent-cli.exe");
    }

    public void Start()
    {
        var psi = new ProcessStartInfo(FindEngine(), "--engine")
        {
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            CreateNoWindow = true,
            UseShellExecute = false,
            WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
        };
        psi.Environment["NO_COLOR"] = "1";
        _proc = Process.Start(psi) ?? throw new InvalidOperationException("The engine could not be started.");
        _in = _proc.StandardInput;
        _in.AutoFlush = true;
        new Thread(ReadLoop) { IsBackground = true, Name = "engine-out" }.Start();
        new Thread(() =>
        {
            try { while (_proc.StandardError.ReadLine() is { } l) Log.Write("engine: " + l); } catch { }
        }) { IsBackground = true }.Start();
    }

    public Task WaitReady(TimeSpan timeout) => Task.WhenAny(_ready.Task, Task.Delay(timeout)).ContinueWith(t =>
    {
        if (!_ready.Task.IsCompleted) throw new TimeoutException("The engine did not start.");
    });

    private void ReadLoop()
    {
        try
        {
            while (_proc!.StandardOutput.ReadLine() is { } line)
            {
                JsonObject? v;
                try { v = JsonNode.Parse(line) as JsonObject; } catch { continue; }
                if (v == null) continue;
                if (v["ready"] != null) { _ready.TrySetResult(); continue; }
                if (v["event"] is JsonObject ev) { EventReceived?.Invoke(ev); continue; }
                if (v["reply"] is JsonNode id && _pending.TryRemove(id.GetValue<int>(), out var tcs)) tcs.TrySetResult(v);
            }
        }
        catch (Exception e) { Log.Write("read loop: " + e.Message); }
        foreach (var p in _pending.Values) p.TrySetException(new IOException("The engine stopped."));
        Exited?.Invoke();
    }

    public Task<JsonObject> Call(string cmd, JsonObject? args = null)
    {
        var id = Interlocked.Increment(ref _next);
        var msg = args ?? new JsonObject();
        msg["cmd"] = cmd;
        msg["id"] = id;
        var tcs = new TaskCompletionSource<JsonObject>(TaskCreationOptions.RunContinuationsAsynchronously);
        _pending[id] = tcs;
        try
        {
            lock (_writeLock) _in!.WriteLine(msg.ToJsonString());
        }
        catch (Exception e)
        {
            _pending.TryRemove(id, out _);
            tcs.TrySetException(e);
        }
        return tcs.Task;
    }

    public void Dispose()
    {
        try { _in?.Close(); } catch { }
        try { if (_proc is { HasExited: false }) _proc.WaitForExit(1500); } catch { }
        try { if (_proc is { HasExited: false }) _proc.Kill(true); } catch { }
    }
}
