using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace AgentApp;

public sealed partial class MainWindow
{
    private static readonly (string Name, string Kind, string Url, string Auth)[] Presets =
    {
        ("Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", "bearer"),
        ("OpenAI", "openai", "https://api.openai.com/v1", "bearer"),
        ("Anthropic", "anthropic", "https://api.anthropic.com", "header"),
        ("Other (OpenAI-compatible)", "openai", "", "bearer"),
        ("Other (Anthropic-compatible)", "anthropic", "", "header"),
    };

    private async void Settings_Click(object sender, RoutedEventArgs e) => await ShowSettings(false);

    private async Task ShowSettings(bool first)
    {
        var providers = _config["providers"] as JsonArray ?? new JsonArray();
        var active = Ui.Str(_config["active"]);
        var current = providers.OfType<JsonObject>().FirstOrDefault(p => Ui.Str(p["name"]) == active);

        var preset = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch, Header = "Service" };
        foreach (var p in Presets) preset.Items.Add(p.Name);
        var url = new TextBox { Header = "Address", PlaceholderText = "https://..." };
        var key = new PasswordBox { Header = "API key", PlaceholderText = current != null && Ui.Flag(current["has_key"]) ? "A key is saved. Type to replace it." : "Paste your key" };
        var model = new ComboBox { Header = "Model", IsEditable = true, HorizontalAlignment = HorizontalAlignment.Stretch };
        var load = new Button { Content = "Load the model list" };
        var status = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 12, Opacity = 0.8 };
        var maxOut = new NumberBox { Header = "Longest answer (tokens)", Minimum = 256, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Hidden, Visibility = Visibility.Collapsed };
        var approval = new RadioButtons { Header = "When Agent may act" };
        approval.Items.Add("Ask before risky actions (recommended)");
        approval.Items.Add("Ask before every change");
        approval.Items.Add("Never ask (file changes can still be undone)");
        approval.SelectedIndex = Ui.Str(_config["approval"]) switch { "ask" => 1, "auto" => 2, _ => 0 };
        var mask = new CheckBox { Content = "Hide passwords, tokens and keys from the AI", IsChecked = _config["mask_secrets"] == null || Ui.Flag(_config["mask_secrets"]) };
        var instructions = new TextBox { Header = "Your instructions for Agent (optional)", AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 70, Text = Ui.Str(_config["instructions"]) };

        var idx = current == null ? 0 : Array.FindIndex(Presets, p => p.Url.TrimEnd('/') == Ui.Str(current["base_url"]).TrimEnd('/'));
        if (idx < 0) idx = Ui.Str(current?["kind"]) == "anthropic" ? 4 : 3;
        preset.SelectedIndex = idx;
        url.Text = current != null ? Ui.Str(current["base_url"]) : Presets[idx].Url;
        if (current != null && Ui.Str(current["model"]).Length > 0) { model.Items.Add(Ui.Str(current["model"])); model.SelectedIndex = 0; }
        if (current != null && current["max_output_tokens"] != null) maxOut.Value = Ui.Num(current["max_output_tokens"]);
        void SyncKind()
        {
            var p = Presets[Math.Max(0, preset.SelectedIndex)];
            maxOut.Visibility = p.Kind == "anthropic" ? Visibility.Visible : Visibility.Collapsed;
            if (p.Kind == "anthropic" && double.IsNaN(maxOut.Value)) maxOut.Value = 8192;
        }
        SyncKind();
        preset.SelectionChanged += (_, _) =>
        {
            var p = Presets[Math.Max(0, preset.SelectedIndex)];
            if (p.Url.Length > 0) url.Text = p.Url;
            SyncKind();
        };

        JsonObject BuildConfig()
        {
            var p = Presets[Math.Max(0, preset.SelectedIndex)];
            var name = p.Url.Length > 0 ? p.Name : "Custom";
            var provider = new JsonObject
            {
                ["name"] = name,
                ["kind"] = p.Kind,
                ["base_url"] = url.Text.Trim(),
                ["api_key"] = key.Password.Trim(),
                ["api_key_env"] = "",
                ["model"] = (model.SelectedItem as string) ?? model.Text?.Trim() ?? "",
                ["auth"] = p.Auth,
                ["max_output_tokens"] = p.Kind == "anthropic" && !double.IsNaN(maxOut.Value) ? (JsonNode)(long)maxOut.Value : null,
            };
            var list = new JsonArray();
            foreach (var old in providers.OfType<JsonObject>().Where(o => Ui.Str(o["name"]) != name))
                list.Add(JsonNode.Parse(old.ToJsonString()));
            list.Add(provider);
            var cfg = JsonNode.Parse(_config.ToJsonString())!.AsObject();
            cfg["providers"] = list;
            cfg["active"] = name;
            cfg["approval"] = approval.SelectedIndex switch { 1 => "ask", 2 => "auto", _ => "destructive" };
            cfg["mask_secrets"] = mask.IsChecked == true;
            cfg["instructions"] = instructions.Text;
            return cfg;
        }

        async Task<bool> Save()
        {
            var r = await _engine.Call("set_config", new JsonObject { ["config"] = BuildConfig() });
            if (!Ui.Flag(r["ok"])) { status.Text = Ui.Str(r["error"]); return false; }
            if (r["config"] is JsonObject c) _config = c;
            key.Password = "";
            return true;
        }

        load.Click += async (_, _) =>
        {
            status.Text = "Loading...";
            if (!await Save()) return;
            var r = await _engine.Call("models");
            if (!Ui.Flag(r["ok"])) { status.Text = Ui.Str(r["error"]); return; }
            var keep = (model.SelectedItem as string) ?? model.Text;
            model.Items.Clear();
            foreach (var m in r["models"]!.AsArray()) model.Items.Add(Ui.Str(m));
            if (!string.IsNullOrEmpty(keep) && model.Items.Contains(keep)) model.SelectedItem = keep;
            else if (model.Items.Count > 0) model.SelectedIndex = 0;
            status.Text = $"{model.Items.Count} models found. The key works.";
        };

        var form = new StackPanel { Spacing = 12, Width = 460 };
        if (first)
            form.Children.Add(new TextBlock { Text = "To begin, connect an AI service: choose it, paste your API key, then load the model list and pick one.", TextWrapping = TextWrapping.Wrap });
        form.Children.Add(preset);
        form.Children.Add(url);
        form.Children.Add(key);
        form.Children.Add(model);
        form.Children.Add(maxOut);
        form.Children.Add(load);
        form.Children.Add(status);
        form.Children.Add(approval);
        form.Children.Add(mask);
        form.Children.Add(instructions);
        form.Children.Add(new TextBlock { Text = "Agent version " + Ui.Version, Style = (Style)Root.Resources["SecondaryText"], FontSize = 12 });

        var dlg = new ContentDialog
        {
            Title = first ? "Welcome to Agent" : "Settings",
            Content = new ScrollViewer { Content = form, MaxHeight = 620, Padding = new Thickness(0, 0, 14, 0) },
            PrimaryButtonText = "Save",
            CloseButtonText = first ? "Later" : "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = Root.XamlRoot,
        };
        dlg.PrimaryButtonClick += async (d, a) =>
        {
            var deferral = a.GetDeferral();
            var ok = await Save();
            a.Cancel = !ok;
            deferral.Complete();
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary)
        {
            await LoadConfig();
            BuildSafety();
        }
    }
}
