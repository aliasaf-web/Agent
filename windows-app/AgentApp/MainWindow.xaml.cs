using System.Text.Json.Nodes;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.System;

namespace AgentApp;

public sealed partial class MainWindow : Window
{
    private readonly EngineClient _engine = new();
    private long _after;
    private bool _running;
    private bool _configured;
    private string _folder = "";
    private string _currentSession = "";
    private JsonObject _config = new();
    private readonly List<string> _attachments = new();

    public MainWindow()
    {
        InitializeComponent();
        InitChat();
        SystemBackdrop = new MicaBackdrop();
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(TitleBarGrid);
        try
        {
            AppWindow.SetIcon(System.IO.Path.Combine(AppContext.BaseDirectory, "Assets", "agent.ico"));
            var work = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Primary).WorkArea;
            var w = Math.Min(1320, (int)(work.Width * 0.94));
            var h = Math.Min(860, (int)(work.Height * 0.94));
            AppWindow.MoveAndResize(new Windows.Graphics.RectInt32(work.X + (work.Width - w) / 2, work.Y + (work.Height - h) / 2, w, h));
        }
        catch (Exception e) { Log.Write("window setup: " + e.Message); }

        var esc = new KeyboardAccelerator { Key = VirtualKey.Escape };
        esc.Invoked += (_, a) => { if (_running) { Stop_Click(this, new RoutedEventArgs()); a.Handled = true; } };
        Root.KeyboardAccelerators.Add(esc);

        _folder = LoadFolder();
        ShowFolder();
        Closed += (_, _) => _engine.Dispose();
        Root.SizeChanged += Root_SizeChanged;
        Root.Loaded += async (_, _) =>
        {
            if (Environment.GetCommandLineArgs().Contains("--demo")) { ShowDemo(); return; }
            await StartEngine();
        };
    }

    private async Task StartEngine()
    {
        try
        {
            _engine.EventReceived += e => DispatcherQueue.TryEnqueue(() => OnEvent(e));
            _engine.Exited += () => DispatcherQueue.TryEnqueue(() => SetState("The engine stopped", false));
            _engine.Start();
            await _engine.WaitReady(TimeSpan.FromSeconds(30));
            var hello = await _engine.Call("hello");
            _configured = Ui.Flag(hello["configured"]);
            await LoadConfig();
            await LoadSessions();
            await LoadHistory();
            SetState("Ready", false);
            if (!_configured) await ShowSettings(true);
        }
        catch (Exception e)
        {
            Log.Write("start: " + e);
            SetState("Could not start", false);
            AddNote("error", "Agent could not start its engine: " + e.Message + " Reinstalling Agent usually fixes this.");
        }
    }

    // ---- events from the engine -------------------------------------------------------------

    private void OnEvent(JsonObject e)
    {
        var id = Ui.Num(e["id"]);
        if (id <= _after) return;
        _after = id;
        var kind = Ui.Str(e["kind"]);
        var text = Ui.Str(e["text"]);
        try { Handle(kind, text); }
        catch (Exception ex) { Log.Write($"event {kind}: {ex}"); }
    }

    private void Handle(string kind, string text)
    {
        switch (kind)
        {
            case "text":
                AppendAssistant(text);
                break;
            case "break":
                _currentText = null;
                break;
            case "tool":
            {
                var parts = text.Split('\u001f', 2);
                BeginStep(parts[0], parts.Length > 1 ? parts[1] : "");
                break;
            }
            case "output":
                _currentStep?.Append(text, null);
                break;
            case "add":
                _currentStep?.Append("+ " + text + "\n", Ui.Good(Root));
                break;
            case "del":
                _currentStep?.Append("- " + text + "\n", Ui.Bad(Root));
                break;
            case "result":
            {
                var parts = text.Split('\u001f', 2);
                EndStep(parts[0] == "ok", parts.Length > 1 ? parts[1] : "");
                break;
            }
            case "approval":
                ShowApproval(text);
                break;
            case "approval_done":
                ApprovalHost.Children.Clear();
                break;
            case "state":
                _ = RefreshRunState();
                break;
            case "info":
                AddNote("info", text);
                break;
            case "warn":
                AddNote("warn", text);
                break;
            case "error":
                AddNote("error", text);
                break;
            case "notice":
                AddNote("strong", text);
                break;
            case "usage":
                UsageText.Text = text;
                break;
            case "tasks":
                ShowTasks(text);
                break;
            case "session":
                _ = ReloadAll();
                break;
            case "sessions":
                _ = LoadSessions();
                break;
        }
        if (_stickToEnd) ScrollEnd();
    }

    private async Task RefreshRunState()
    {
        try
        {
            var s = await _engine.Call("state");
            SetRunning(Ui.Flag(s["running"]));
            if (!_running)
            {
                await LoadSessions();
                await LoadChanges();
            }
        }
        catch (Exception e) { Log.Write("state: " + e.Message); }
    }

    private async Task ReloadAll()
    {
        await LoadSessions();
        await LoadHistory();
    }

    private void SetRunning(bool running)
    {
        _running = running;
        WorkRing.IsActive = running;
        WorkRing.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
        StopButton.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
        StateText.Text = running ? "Working" : "Ready";
        SendButton.IsEnabled = true;
        NewChatButton.IsEnabled = !running;
        if (!running) ContinueButton.Visibility = _paused ? Visibility.Visible : Visibility.Collapsed;
        else ContinueButton.Visibility = Visibility.Collapsed;
    }

    private bool _paused;

    private void SetState(string text, bool running)
    {
        StateText.Text = text;
        SetRunning(running);
        StateText.Text = text;
    }

    // ---- toolbar and composer -----------------------------------------------------------------

    private async void Send_Click(object sender, RoutedEventArgs e) => await Send();

    private async Task Send()
    {
        var text = InputBox.Text.Trim();
        if (text.Length == 0 && _attachments.Count == 0) return;
        if (_running)
        {
            if (text.Length == 0) return;
            await _engine.Call("steer", new JsonObject { ["text"] = text });
            AddUser(text, true);
            InputBox.Text = "";
            return;
        }
        var args = new JsonObject
        {
            ["text"] = text,
            ["files"] = new JsonArray(_attachments.Select(a => (JsonNode)JsonValue.Create(a)!).ToArray()),
            ["cwd"] = _folder,
        };
        var reply = await _engine.Call("submit", args);
        if (!Ui.Flag(reply["ok"]))
        {
            AddNote("error", Ui.Str(reply["error"]));
            return;
        }
        InputBox.Text = "";
        _attachments.Clear();
        AttachList.Visibility = Visibility.Collapsed;
        EmptyState.Visibility = Visibility.Collapsed;
        _paused = false;
        _stickToEnd = true;
        AddUser(text, false);
        SetRunning(true);
        ScrollEnd();
    }

    private async void Input_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter && Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(Windows.UI.Core.CoreVirtualKeyStates.Down))
        {
            e.Handled = true;
            await Send();
        }
    }

    private async void Stop_Click(object sender, RoutedEventArgs e)
    {
        _paused = true;
        await _engine.Call("stop");
    }

    private async void Continue_Click(object sender, RoutedEventArgs e)
    {
        _paused = false;
        var r = await _engine.Call("continue");
        if (!Ui.Flag(r["ok"])) AddNote("error", Ui.Str(r["error"]));
        else SetRunning(true);
    }

    private async void NewChat_Click(object sender, RoutedEventArgs e)
    {
        var r = await _engine.Call("new");
        if (!Ui.Flag(r["ok"])) AddNote("error", Ui.Str(r["error"]));
    }

    private async void Plan_Click(object sender, RoutedEventArgs e)
    {
        await _engine.Call("plan", new JsonObject { ["on"] = PlanToggle.IsChecked == true });
        BuildSafety();
    }

    private void Pane_Click(object sender, RoutedEventArgs e) => SetPane(RightColumn.Width.Value == 0);

    private void SetPane(bool show)
    {
        RightColumn.Width = new GridLength(show ? 300 : 0);
        RightPane.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
    }

    private void Root_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (e.NewSize.Width < 1100 && RightColumn.Width.Value > 0) SetPane(false);
    }

    private async void Folder_Click(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FolderPicker();
        WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(this));
        picker.FileTypeFilter.Add("*");
        var f = await picker.PickSingleFolderAsync();
        if (f == null) return;
        _folder = f.Path;
        SaveFolder();
        ShowFolder();
        BuildSafety();
    }

    private async void Attach_Click(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(this));
        picker.FileTypeFilter.Add("*");
        var files = await picker.PickMultipleFilesAsync();
        if (files == null) return;
        foreach (var f in files) if (!_attachments.Contains(f.Path)) _attachments.Add(f.Path);
        ShowAttachments();
    }

    private void ShowAttachments()
    {
        AttachList.Visibility = _attachments.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
        AttachList.Text = "Attached: " + string.Join(", ", _attachments.Select(System.IO.Path.GetFileName));
    }

    private string FolderFile => System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "agent", "window.json");

    private string LoadFolder()
    {
        try
        {
            if (File.Exists(FolderFile) && JsonNode.Parse(File.ReadAllText(FolderFile)) is JsonObject o && Directory.Exists(Ui.Str(o["folder"])))
                return Ui.Str(o["folder"]);
        }
        catch { }
        return Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
    }

    private void SaveFolder()
    {
        try
        {
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(FolderFile)!);
            File.WriteAllText(FolderFile, new JsonObject { ["folder"] = _folder }.ToJsonString());
        }
        catch (Exception e) { Log.Write("save folder: " + e.Message); }
    }

    private void ShowFolder() => FolderText.Text = string.IsNullOrEmpty(_folder) ? "Choose folder" : System.IO.Path.GetFileName(_folder.TrimEnd('\\')) is { Length: > 0 } n ? n : _folder;
}
