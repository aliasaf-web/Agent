using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;

namespace AgentApp;

public sealed partial class MainWindow
{
    private TextBlock? _currentText;
    private StepView? _currentStep;
    private bool _stickToEnd = true;

    private void InitChat()
    {
        ChatScroll.ViewChanged += (_, _) => _stickToEnd = ChatScroll.ScrollableHeight - ChatScroll.VerticalOffset < 80;
    }

    private void ScrollEnd()
    {
        ChatScroll.UpdateLayout();
        ChatScroll.ChangeView(null, ChatScroll.ScrollableHeight, null, true);
    }

    private void ClearChat()
    {
        Messages.Children.Clear();
        ApprovalHost.Children.Clear();
        _currentText = null;
        _currentStep = null;
    }

    // ---- messages -----------------------------------------------------------------------------

    private void AddUser(string text, bool steering)
    {
        EmptyState.Visibility = Visibility.Collapsed;
        _currentText = null;
        var body = new StackPanel { Spacing = 4 };
        if (steering) body.Children.Add(new TextBlock { Text = "Sent while Agent was working", Style = (Style)Root.Resources["SecondaryText"], FontSize = 11 });
        body.Children.Add(new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true, FontSize = 15 });
        var card = new Border { Style = (Style)Root.Resources["CardBorder"], Child = body, HorizontalAlignment = HorizontalAlignment.Left, MaxWidth = 700 };
        Messages.Children.Add(card);
    }

    private void AddChip(string text)
    {
        EmptyState.Visibility = Visibility.Collapsed;
        Messages.Children.Add(new Border
        {
            Style = (Style)Root.Resources["PillBorder"],
            HorizontalAlignment = HorizontalAlignment.Left,
            Child = new TextBlock { Text = text, FontSize = 12 },
        });
    }

    private void AppendAssistant(string text)
    {
        EmptyState.Visibility = Visibility.Collapsed;
        if (_currentText == null)
        {
            _currentText = new TextBlock { TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true, FontSize = 15, LineHeight = 24 };
            Messages.Children.Add(_currentText);
        }
        _currentText.Text += text;
    }

    private void AddNote(string kind, string text)
    {
        EmptyState.Visibility = Visibility.Collapsed;
        var severity = kind switch
        {
            "error" => InfoBarSeverity.Error,
            "warn" => InfoBarSeverity.Warning,
            _ => InfoBarSeverity.Informational,
        };
        if (kind == "info" || kind == "strong")
        {
            Messages.Children.Add(new TextBlock
            {
                Text = text,
                Style = (Style)Root.Resources["SecondaryText"],
                FontSize = 12.5,
                FontWeight = kind == "strong" ? FontWeights.SemiBold : FontWeights.Normal,
                IsTextSelectionEnabled = true,
            });
        }
        else
        {
            Messages.Children.Add(new InfoBar { Severity = severity, Message = text, IsOpen = true, IsClosable = false });
        }
        _currentText = null;
    }

    // ---- tool steps -----------------------------------------------------------------------------

    private void BeginStep(string tool, string summary)
    {
        EmptyState.Visibility = Visibility.Collapsed;
        _currentText = null;
        _currentStep = new StepView(Root, tool, summary);
        Messages.Children.Add(_currentStep.Root);
    }

    private void EndStep(bool ok, string summary)
    {
        _currentStep?.Finish(ok, summary);
        _currentStep = null;
        _currentText = null;
    }

    private sealed class StepView
    {
        public readonly Expander Root;
        private readonly FrameworkElement _host;
        private readonly Grid _icon = new() { Width = 18, Height = 18 };
        private readonly ProgressRing _ring = new() { Width = 14, Height = 14, IsActive = true };
        private readonly TextBlock _result = new() { FontSize = 12, TextWrapping = TextWrapping.Wrap };
        private readonly TextBlock _out = new() { FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 12.5, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
        private int _length;

        public StepView(FrameworkElement host, string tool, string summary)
        {
            _host = host;
            _icon.Children.Add(_ring);
            var header = new Grid { ColumnSpacing = 10 };
            header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            header.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            Grid.SetColumn(_icon, 0);
            var title = new TextBlock { Text = Ui.Friendly(tool), FontWeight = FontWeights.SemiBold, VerticalAlignment = VerticalAlignment.Center };
            Grid.SetColumn(title, 1);
            var sum = new TextBlock
            {
                Text = summary,
                FontFamily = new FontFamily("Cascadia Mono, Consolas"),
                FontSize = 12,
                TextTrimming = TextTrimming.CharacterEllipsis,
                VerticalAlignment = VerticalAlignment.Center,
                Opacity = 0.75,
            };
            Grid.SetColumn(sum, 2);
            header.Children.Add(_icon);
            header.Children.Add(title);
            header.Children.Add(sum);

            var body = new StackPanel { Spacing = 6 };
            body.Children.Add(_result);
            body.Children.Add(new ScrollViewer { MaxHeight = 260, Content = _out, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });
            Root = new Expander
            {
                Header = header,
                Content = body,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                IsExpanded = false,
            };
        }

        public void Append(string text, Brush? brush)
        {
            if (_length > 40_000) return;
            _length += text.Length;
            var run = new Run { Text = text };
            if (brush != null) run.Foreground = brush;
            _out.Inlines.Add(run);
        }

        public void Finish(bool ok, string summary)
        {
            _icon.Children.Clear();
            _icon.Children.Add(new FontIcon
            {
                Glyph = ok ? "" : "",
                FontSize = 14,
                Foreground = ok ? Ui.Good(_host) : Ui.Bad(_host),
            });
            _result.Text = summary;
            if (!ok) _result.Foreground = Ui.Bad(_host);
        }
    }

    // ---- approvals ----------------------------------------------------------------------------

    private void ShowApproval(string text)
    {
        var parts = text.Split('\u001f', 2);
        var what = parts[0];
        var destructive = parts.Length > 1 && parts[1] == "true";
        string? reason = null;
        var m = Regex.Match(what, @"^(.*?)\s*\(risky: (.*)\)$", RegexOptions.Singleline);
        if (m.Success) { what = m.Groups[1].Value; reason = m.Groups[2].Value; }
        var colon = what.IndexOf(':');
        var verb = colon > 0 ? what[..colon].Trim() : "do something";
        var detail = colon > 0 ? what[(colon + 1)..].Trim() : what;
        var title = verb switch
        {
            "run command" => "Agent wants to run a command",
            "write file" => "Agent wants to write a file",
            "edit file" => "Agent wants to change a file",
            _ => "Agent asks for your permission",
        };

        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock { Text = title, FontWeight = FontWeights.SemiBold, FontSize = 15 });
        if (!string.IsNullOrEmpty(reason))
            panel.Children.Add(new TextBlock { Text = "Why it asks: this " + reason + ".", Style = (Style)Root.Resources["SecondaryText"] });
        panel.Children.Add(new Border
        {
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(24, 128, 128, 128)),
            CornerRadius = new CornerRadius(6),
            Padding = new Thickness(10, 8, 10, 8),
            Child = new TextBlock { Text = detail, Style = (Style)Root.Resources["MonoText"] },
        });
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        var allow = new Button { Content = "Allow once", Style = (Style)Application.Current.Resources["AccentButtonStyle"] };
        allow.Click += async (_, _) => await Answer("y", "You allowed it.");
        buttons.Children.Add(allow);
        if (!destructive)
        {
            var always = new Button { Content = "Allow for this task" };
            always.Click += async (_, _) => await Answer("a", "You allowed this kind of action for the rest of the task.");
            buttons.Children.Add(always);
        }
        var deny = new Button { Content = "Don't allow" };
        deny.Click += async (_, _) => await Answer("n", "You did not allow it.");
        buttons.Children.Add(deny);
        panel.Children.Add(buttons);
        ApprovalHost.Children.Clear();
        ApprovalHost.Children.Add(new Border { Style = (Style)Root.Resources["AskBorder"], Child = panel });
        StateText.Text = "Waiting for you";
    }

    private async Task Answer(string text, string note)
    {
        ApprovalHost.Children.Clear();
        AddNote("info", note);
        StateText.Text = "Working";
        await _engine.Call("answer", new JsonObject { ["text"] = text });
    }
}
