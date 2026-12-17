using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;

namespace AgentApp;

public sealed partial class MainWindow
{
    private string _query = "";

    private async Task LoadConfig()
    {
        var r = await _engine.Call("get_config");
        if (r["config"] is JsonObject c) _config = c;
        _configured = (_config["providers"] as JsonArray)?.Count > 0 && !string.IsNullOrEmpty(Ui.Str(_config["active"]));
        BuildSafety();
    }

    private async void Search_Changed(object sender, TextChangedEventArgs e)
    {
        _query = SearchBox.Text.Trim();
        await LoadSessions();
    }

    // ---- sessions -----------------------------------------------------------------------------

    private async Task LoadSessions()
    {
        var args = new JsonObject();
        if (_query.Length > 0) args["query"] = _query;
        var r = await _engine.Call("sessions", args);
        _currentSession = Ui.Str(r["current"]);
        _listLoading = true;
        SessionList.Items.Clear();
        if (r["sessions"] is not JsonArray list) { _listLoading = false; return; }
        foreach (var node in list)
        {
            if (node is not JsonObject s) continue;
            var id = Ui.Str(s["id"]);
            var title = Ui.Str(s["title"]);
            if (title.Length == 0) title = "New task";
            var sub = Ui.Ago(Ui.Num(s["updated"]));
            var excerpt = Ui.Str(s["excerpt"]);
            var stack = new StackPanel { Spacing = 2, Padding = new Thickness(2, 6, 2, 6) };
            stack.Children.Add(new TextBlock { Text = title, TextTrimming = TextTrimming.CharacterEllipsis, MaxLines = 1 });
            stack.Children.Add(new TextBlock
            {
                Text = excerpt.Length > 0 ? excerpt : sub,
                Style = (Style)Root.Resources["SecondaryText"],
                FontSize = 11.5,
                TextTrimming = TextTrimming.CharacterEllipsis,
                MaxLines = 1,
            });
            var item = new ListViewItem { Content = stack, Tag = id, IsSelected = id == _currentSession };
            var menu = new MenuFlyout();
            var rename = new MenuFlyoutItem { Text = "Rename", Icon = new FontIcon { Glyph = "" } };
            rename.Click += async (_, _) => await RenameSession(id, title);
            var copy = new MenuFlyoutItem { Text = "Make a copy", Icon = new FontIcon { Glyph = "" } };
            copy.Click += async (_, _) => await Report(await _engine.Call("duplicate", new JsonObject { ["session"] = id }));
            var del = new MenuFlyoutItem { Text = "Delete", Icon = new FontIcon { Glyph = "" } };
            del.Click += async (_, _) => await DeleteSession(id, title);
            menu.Items.Add(rename);
            menu.Items.Add(copy);
            menu.Items.Add(del);
            item.ContextFlyout = menu;
            SessionList.Items.Add(item);
        }
        _listLoading = false;
    }

    private async Task Report(JsonObject reply)
    {
        if (!Ui.Flag(reply["ok"])) AddNote("error", Ui.Str(reply["error"]));
        await Task.CompletedTask;
    }

    private bool _listLoading;

    private async void Session_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (_listLoading || SessionList.SelectedItem is not ListViewItem item || item.Tag is not string id) return;
        if (id == _currentSession) return;
        try
        {
            Log.Write("opening session " + id);
            await Report(await _engine.Call("open", new JsonObject { ["session"] = id }));
        }
        catch (Exception ex)
        {
            Log.Write("open session: " + ex);
            AddNote("error", "That task could not be opened: " + ex.Message);
        }
    }

    private async Task RenameSession(string id, string title)
    {
        var box = new TextBox { Text = title, SelectionStart = title.Length };
        var dlg = new ContentDialog
        {
            Title = "Rename task",
            Content = box,
            PrimaryButtonText = "Rename",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = Root.XamlRoot,
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary)
            await Report(await _engine.Call("rename", new JsonObject { ["session"] = id, ["title"] = box.Text }));
    }

    private async Task DeleteSession(string id, string title)
    {
        var dlg = new ContentDialog
        {
            Title = "Delete this task?",
            Content = "\"" + title + "\" and its saved files will be removed. Changes Agent made to your files stay as they are.",
            PrimaryButtonText = "Delete",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = Root.XamlRoot,
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary)
            await Report(await _engine.Call("delete", new JsonObject { ["session"] = id }));
    }

    // ---- history ------------------------------------------------------------------------------

    private async Task LoadHistory()
    {
        var r = await _engine.Call("history");
        ClearChat();
        if (!Ui.Flag(r["ok"]) || r["session"] is not JsonObject session)
        {
            EmptyState.Visibility = Visibility.Visible;
            ShowTasks("[]");
            ShowChanges(null);
            _after = Math.Max(_after, 0);
            return;
        }
        _after = Ui.Num(r["after"]);
        SetRunning(Ui.Flag(r["running"]));
        var any = false;
        if (session["messages"] is JsonArray msgs)
        {
            foreach (var m in msgs)
            {
                var role = Ui.Str(m?["role"]);
                if (m?["parts"] is not JsonArray parts) continue;
                foreach (var p in parts)
                {
                    var type = Ui.Str(p?["type"]);
                    switch (type)
                    {
                        case "text":
                        {
                            var text = Ui.Str(p?["text"]);
                            if (role == "user")
                            {
                                if (text.StartsWith("[Self-check]")) AddNote("info", "Checked the work before finishing");
                                else if (text.StartsWith("[Attached file: ")) AddChip("📎 " + text.Split('\n')[0].Replace("[Attached file: ", "").TrimEnd(']'));
                                else AddUser(text, false);
                            }
                            else
                            {
                                AppendAssistant(text);
                                _currentText = null;
                            }
                            any = true;
                            break;
                        }
                        case "image":
                            AddChip("🖼 " + Ui.Str(p?["name"]));
                            any = true;
                            break;
                        case "tool_use":
                            BeginStep(Ui.Str(p?["name"]), Ui.Summarize(Ui.Str(p?["name"]), p?["input"]));
                            any = true;
                            break;
                        case "tool_result":
                        {
                            var content = Ui.Str(p?["content"]);
                            var first = content.Split('\n').FirstOrDefault() ?? "";
                            _currentStep?.Append(content, null);
                            EndStep(!Ui.Flag(p?["is_error"]), first.Length > 160 ? first[..160] : first);
                            break;
                        }
                    }
                }
            }
        }
        EmptyState.Visibility = any ? Visibility.Collapsed : Visibility.Visible;
        ShowTasks(session["tasks"]?.ToJsonString() ?? "[]");
        ShowChanges(session["snapshots"] as JsonArray);
        _stickToEnd = true;
        ScrollEnd();
    }

    private async Task LoadChanges()
    {
        var r = await _engine.Call("history");
        ShowChanges(r["session"]?["snapshots"] as JsonArray);
    }

    // ---- side panel ---------------------------------------------------------------------------

    private void ShowTasks(string json)
    {
        TasksPanel.Children.Clear();
        JsonArray? list = null;
        try { list = JsonNode.Parse(json) as JsonArray; } catch { }
        if (list == null || list.Count == 0)
        {
            TasksPanel.Children.Add(new TextBlock { Text = "No task list yet. Agent makes one for bigger jobs.", Style = (Style)Root.Resources["SecondaryText"], FontSize = 12 });
            return;
        }
        foreach (var t in list)
        {
            var status = Ui.Str(t?["status"]);
            var row = new Grid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            UIElement icon = status switch
            {
                "done" => new FontIcon { Glyph = "", FontSize = 13, Foreground = Ui.Good(Root) },
                "doing" => new ProgressRing { Width = 13, Height = 13, IsActive = true },
                _ => new FontIcon { Glyph = "", FontSize = 13, Opacity = 0.5 },
            };
            var label = new TextBlock { Text = Ui.Str(t?["text"]), TextWrapping = TextWrapping.Wrap, FontSize = 13, Opacity = status == "done" ? 0.65 : 1 };
            Grid.SetColumn(label, 1);
            row.Children.Add(icon);
            row.Children.Add(label);
            TasksPanel.Children.Add(row);
        }
    }

    private void ShowChanges(JsonArray? snapshots)
    {
        ChangesPanel.Children.Clear();
        if (snapshots == null || snapshots.Count == 0)
        {
            ChangesPanel.Children.Add(new TextBlock { Text = "Nothing changed yet. Every file Agent changes appears here and can be undone.", Style = (Style)Root.Resources["SecondaryText"], FontSize = 12 });
            return;
        }
        var undo = new Button { Content = "Undo the latest change", HorizontalAlignment = HorizontalAlignment.Stretch, IsEnabled = !_running };
        undo.Click += async (_, _) =>
        {
            await Report(await _engine.Call("undo"));
            await ReloadAll();
        };
        ChangesPanel.Children.Add(undo);
        for (var i = snapshots.Count - 1; i >= 0; i--)
        {
            var path = Ui.Str(snapshots[i]?["path"]);
            var created = snapshots[i]?["backup"] == null;
            var stack = new StackPanel();
            stack.Children.Add(new TextBlock { Text = System.IO.Path.GetFileName(path), FontSize = 13, TextTrimming = TextTrimming.CharacterEllipsis });
            stack.Children.Add(new TextBlock
            {
                Text = (created ? "New file in " : "Edited in ") + (System.IO.Path.GetDirectoryName(path) ?? ""),
                Style = (Style)Root.Resources["SecondaryText"],
                FontSize = 11,
                TextTrimming = TextTrimming.CharacterEllipsis,
                MaxLines = 1,
            });
            ToolTipService.SetToolTip(stack, path);
            ChangesPanel.Children.Add(stack);
        }
    }

    private void BuildSafety()
    {
        SafetyPanel.Children.Clear();
        var approval = Ui.Str(_config["approval"]);
        var asks = approval switch
        {
            "ask" => "Asks before every action that changes something",
            "auto" => "Never asks. File changes can still be undone",
            _ => "Asks before deleting, overwriting or other risky actions",
        };
        AddSafetyRow("", asks);
        AddSafetyRow("", "Works in " + (string.IsNullOrEmpty(_folder) ? "no folder chosen" : _folder));
        AddSafetyRow("", "Never touches the Windows folder, Program Files, other users' folders or a whole drive");
        AddSafetyRow("", Ui.Flag(_config["mask_secrets"]) ? "Hides passwords and keys it reads from the AI" : "Passwords and keys are NOT hidden from the AI");
        AddSafetyRow("", PlanToggle.IsChecked == true ? "Plan only: reads and thinks, changes nothing" : "Can change files and run commands");
        AddSafetyRow("", "Administrator tasks are not available; Agent tells you what to run yourself");
    }

    private void AddSafetyRow(string glyph, string text)
    {
        var row = new Grid { ColumnSpacing = 10 };
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(18) });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        var icon = new FontIcon { Glyph = glyph, FontSize = 14, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(0, 2, 0, 0) };
        var label = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, FontSize = 12.5 };
        Grid.SetColumn(label, 1);
        row.Children.Add(icon);
        row.Children.Add(label);
        SafetyPanel.Children.Add(row);
    }
}
