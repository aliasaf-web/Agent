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
    private EngineClient _engine = new();
    private bool _closing;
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
        Root.KeyboardAcceleratorPlacementMode = KeyboardAcceleratorPlacementMode.Hidden;

        _folder = LoadFolder();
        ShowFolder();
        Closed += (_, _) =>
        {
            _closing = true;
            _engine.Dispose();
        };
        Title = "Agent " + Ui.Version;
        TitleText.Text = "Agent " + Ui.Version;
        Root.SizeChanged += Root_SizeChanged;
        Root.Loaded += async (_, _) =>
        {
            if (Environment.GetCommandLineArgs().Contains("--demo")) { ShowDemo(); return; }
            if (Environment.GetCommandLineArgs().Contains("--dialog-test"))
            {
                try { Log.Write("dialog-test: opened"); var r = FileDialogs.PickFiles(Hwnd, "Attach pictures or text files"); Log.Write("dialog-test: returned " + r.Count); }
                catch (Exception ex) { Log.Write("dialog-test: failed " + ex); }
                return;
            }
            await StartEngine();
        };
    }

    private async Task StartEngine()
    {
        try
        {
            _engine.EventReceived += e => DispatcherQueue.TryEnqueue(() => OnEvent(e));
            var mine = _engine;
            _engine.Exited += () => DispatcherQueue.TryEnqueue(() =>
            {
                if (_closing || mine != _engine) return;
                SetState("The engine stopped", false);
                SetRunning(false);
                ShowRestart();
            });
            _engine.Start();
            await _engine.WaitReady(TimeSpan.FromSeconds(30));
            var hello = await _engine.Call("hello");
            _configured = Ui.Flag(hello["configured"]);
            await LoadConfig();
            await LoadSessions();
            await LoadHistory();
            SetState("Ready", false);
            if (Environment.GetCommandLineArgs().Contains("--selftest-open")) { await SelfTestOpen(); return; }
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

    private bool _sending;

    private async Task Send()
    {
        if (_sending) return;
        _sending = true;
        try { await SendCore(); }
        catch (Exception e)
        {
            Log.Write("send: " + e);
            AddNote("error", "Could not send: " + e.Message);
        }
        finally { _sending = false; InputBox.Focus(FocusState.Programmatic); }
    }

    private async Task SendCore()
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
        ShowAttachments();
        EmptyState.Visibility = Visibility.Collapsed;
        _paused = false;
        _stickToEnd = true;
        AddUser(text, false);
        SetRunning(true);
        ScrollEnd();
    }

    private async void Input_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter) return;
        var shift = Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift).HasFlag(Windows.UI.Core.CoreVirtualKeyStates.Down);
        if (shift) return;
        e.Handled = true;
        await Send();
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

    private IntPtr Hwnd => WinRT.Interop.WindowNative.GetWindowHandle(this);

    private void Folder_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var f = FileDialogs.PickFolder(Hwnd, "Choose the folder Agent works in", _folder);
            if (f == null) return;
            _folder = f;
            SaveFolder();
            ShowFolder();
            BuildSafety();
        }
        catch (Exception ex)
        {
            Log.Write("folder dialog: " + ex);
            AddNote("error", "The folder window could not open: " + ex.Message);
        }
    }

    private void Attach_Click(object sender, RoutedEventArgs e)
    {
        try { AddAttachments(FileDialogs.PickFiles(Hwnd, "Attach pictures or text files")); }
        catch (Exception ex)
        {
            Log.Write("file dialog: " + ex);
            AddNote("error", "The file window could not open: " + ex.Message);
        }
    }

    private void AddAttachments(IEnumerable<string> paths)
    {
        foreach (var p in paths) if (File.Exists(p) && !_attachments.Contains(p)) _attachments.Add(p);
        ShowAttachments();
    }

    private void ClearAttachments_Click(object sender, RoutedEventArgs e)
    {
        _attachments.Clear();
        ShowAttachments();
    }

    private void Root_DragOver(object sender, DragEventArgs e)
    {
        if (e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.StorageItems))
        {
            e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
            e.DragUIOverride.Caption = "Attach to your message";
        }
    }

    private async void Root_Drop(object sender, DragEventArgs e)
    {
        try
        {
            if (!e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.StorageItems)) return;
            var items = await e.DataView.GetStorageItemsAsync();
            AddAttachments(items.OfType<Windows.Storage.StorageFile>().Select(f => f.Path));
        }
        catch (Exception ex) { Log.Write("drop: " + ex.Message); }
    }

    private void ShowAttachments()
    {
        AttachBar.Visibility = _attachments.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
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

    private async Task SelfTestOpen()
    {
        try
        {
            Log.Write($"selftest: sessions={SessionList.Items.Count} messages={Messages.Children.Count}");
            for (var i = 0; i < SessionList.Items.Count; i++)
            {
                SessionList.SelectedIndex = i;
                await Task.Delay(2500);
                Log.Write($"selftest: picked {i} current={_currentSession} messages={Messages.Children.Count}");
            }
        }
        catch (Exception ex) { Log.Write("selftest failed: " + ex); }
    }

    private void ShowRestart()
    {
        var button = new Button { Content = "Restart Agent" };
        var bar = new InfoBar { Severity = InfoBarSeverity.Error, Title = "Agent stopped unexpectedly", Message = "Your tasks are saved. Restart to carry on.", IsOpen = true, IsClosable = false, ActionButton = button };
        button.Click += async (_, _) =>
        {
            Messages.Children.Remove(bar);
            var old = _engine;
            _engine = new EngineClient();
            old.Dispose();
            _after = 0;
            await StartEngine();
        };
        Messages.Children.Add(bar);
        if (_stickToEnd) ScrollEnd();
    }
}
