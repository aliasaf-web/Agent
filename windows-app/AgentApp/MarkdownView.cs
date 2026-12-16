using Markdig;
using Markdig.Extensions.Tables;
using Markdig.Syntax;
using Block = Markdig.Syntax.Block;
using FontWeight = Windows.UI.Text.FontWeight;
using Markdig.Syntax.Inlines;
using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;
using Windows.ApplicationModel.DataTransfer;

namespace AgentApp;

/// <summary>Shows Markdown text (parsed by Markdig) as native controls. Text can be added while it streams in.</summary>
public sealed class MarkdownView : StackPanel
{
    private static readonly MarkdownPipeline Pipeline = new MarkdownPipelineBuilder()
        .UsePipeTables()
        .UseTaskLists()
        .UseAutoLinks()
        .Build();

    private static readonly FontFamily Mono = new("Cascadia Mono, Consolas");
    private readonly DispatcherTimer _timer = new() { Interval = TimeSpan.FromMilliseconds(120) };
    private string _text = "";

    public MarkdownView()
    {
        Spacing = 10;
        _timer.Tick += (_, _) =>
        {
            _timer.Stop();
            Render();
        };
    }

    public void Append(string text)
    {
        _text += text;
        if (!_timer.IsEnabled) _timer.Start();
    }

    private void Render()
    {
        Children.Clear();
        var doc = Markdown.Parse(_text, Pipeline);
        foreach (var block in doc) AddBlock(this, block);
    }

    private static Brush Theme(string key) => (Brush)Application.Current.Resources[key];

    private void AddBlock(Panel into, Block block)
    {
        switch (block)
        {
            case HeadingBlock h:
            {
                var size = h.Level switch { 1 => 24, 2 => 20, 3 => 17, _ => 15 };
                into.Children.Add(Rich(h.Inline, size, FontWeights.SemiBold));
                break;
            }
            case ParagraphBlock p:
                into.Children.Add(Rich(p.Inline, 15, FontWeights.Normal));
                break;
            case ListBlock list:
                into.Children.Add(List(list));
                break;
            case FencedCodeBlock code:
                into.Children.Add(Code(code.Lines.ToString().TrimEnd(), code.Info));
                break;
            case CodeBlock code:
                into.Children.Add(Code(code.Lines.ToString().TrimEnd(), ""));
                break;
            case QuoteBlock quote:
            {
                var inner = new StackPanel { Spacing = 6 };
                foreach (var b in quote) AddBlock(inner, b);
                into.Children.Add(new Border
                {
                    BorderBrush = Theme("ControlStrongStrokeColorDefaultBrush"),
                    BorderThickness = new Thickness(3, 0, 0, 0),
                    Padding = new Thickness(12, 2, 0, 2),
                    Child = inner,
                });
                break;
            }
            case ThematicBreakBlock:
                into.Children.Add(new Border { Height = 1, Background = Theme("DividerStrokeColorDefaultBrush"), Margin = new Thickness(0, 4, 0, 4) });
                break;
            case Table table:
                into.Children.Add(TableView(table));
                break;
            case ContainerBlock container:
                foreach (var b in container) AddBlock(into, b);
                break;
            case LeafBlock leaf:
                into.Children.Add(new TextBlock { Text = leaf.Lines.ToString(), TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true, FontSize = 15 });
                break;
        }
    }

    private RichTextBlock Rich(ContainerInline? inline, double size, FontWeight weight)
    {
        var box = new RichTextBlock { TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true, FontSize = size, FontWeight = weight, LineHeight = size * 1.6 };
        var paragraph = new Paragraph();
        if (inline != null) AddInlines(paragraph.Inlines, inline);
        box.Blocks.Add(paragraph);
        return box;
    }

    private static void AddInlines(InlineCollection into, ContainerInline container)
    {
        for (var node = container.FirstChild; node != null; node = node.NextSibling)
        {
            switch (node)
            {
                case LiteralInline lit:
                    into.Add(new Run { Text = lit.Content.ToString() });
                    break;
                case LineBreakInline:
                    into.Add(new LineBreak());
                    break;
                case CodeInline code:
                    into.Add(new Run { Text = code.Content, FontFamily = Mono, Foreground = Theme("AccentTextFillColorPrimaryBrush") });
                    break;
                case EmphasisInline em:
                {
                    Span span = em.DelimiterCount >= 2 && em.DelimiterChar != (char)126 ? new Bold() : new Italic();
                    AddInlines(span.Inlines, em);
                    into.Add(span);
                    break;
                }
                case LinkInline link when link.IsImage:
                    into.Add(new Run { Text = "[picture: " + PlainText(link) + "]" });
                    break;
                case LinkInline link:
                {
                    if (Uri.TryCreate(link.Url, UriKind.Absolute, out var uri) && (uri.Scheme == "http" || uri.Scheme == "https" || uri.Scheme == "mailto"))
                    {
                        var h = new Hyperlink { NavigateUri = uri };
                        AddInlines(h.Inlines, link);
                        into.Add(h);
                    }
                    else
                    {
                        AddInlines(into, link);
                    }
                    break;
                }
                case AutolinkInline auto:
                {
                    if (Uri.TryCreate(auto.Url, UriKind.Absolute, out var uri) && (uri.Scheme == "http" || uri.Scheme == "https" || uri.Scheme == "mailto"))
                    {
                        var h = new Hyperlink { NavigateUri = uri };
                        h.Inlines.Add(new Run { Text = auto.Url });
                        into.Add(h);
                    }
                    else into.Add(new Run { Text = auto.Url });
                    break;
                }
                case HtmlInline html:
                    into.Add(new Run { Text = html.Tag });
                    break;
                case Markdig.Extensions.TaskLists.TaskList task:
                    into.Add(new Run { Text = task.Checked ? "☑ " : "☐ " });
                    break;
                case ContainerInline nested:
                    AddInlines(into, nested);
                    break;
            }
        }
    }

    private static string PlainText(ContainerInline container)
    {
        var sb = new System.Text.StringBuilder();
        for (var n = container.FirstChild; n != null; n = n.NextSibling)
        {
            if (n is LiteralInline l) sb.Append(l.Content.ToString());
            else if (n is ContainerInline c) sb.Append(PlainText(c));
        }
        return sb.ToString();
    }

    private UIElement List(ListBlock list)
    {
        var stack = new StackPanel { Spacing = 4 };
        var number = int.TryParse(list.OrderedStart, out var start) ? start : 1;
        foreach (var item in list.OfType<ListItemBlock>())
        {
            var row = new Grid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(24) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            var marker = new TextBlock { Text = list.IsOrdered ? number++ + "." : "•", FontSize = 15, HorizontalAlignment = HorizontalAlignment.Right };
            var content = new StackPanel { Spacing = 4 };
            foreach (var b in item) AddBlock(content, b);
            Grid.SetColumn(content, 1);
            row.Children.Add(marker);
            row.Children.Add(content);
            stack.Children.Add(row);
        }
        return stack;
    }

    private UIElement Code(string text, string? language)
    {
        var copy = new Button
        {
            Content = "Copy",
            FontSize = 12,
            Padding = new Thickness(8, 2, 8, 2),
            Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            BorderThickness = new Thickness(0),
        };
        copy.Click += async (_, _) =>
        {
            var data = new DataPackage();
            data.SetText(text);
            Clipboard.SetContent(data);
            copy.Content = "Copied";
            await Task.Delay(1500);
            copy.Content = "Copy";
        };
        var header = new Grid { Padding = new Thickness(12, 2, 4, 2) };
        header.Children.Add(new TextBlock { Text = language ?? "", FontSize = 12, Foreground = Theme("TextFillColorSecondaryBrush"), VerticalAlignment = VerticalAlignment.Center });
        copy.HorizontalAlignment = HorizontalAlignment.Right;
        header.Children.Add(copy);
        var body = new ScrollViewer
        {
            HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled,
            HorizontalScrollMode = ScrollMode.Auto,
            Content = new TextBlock { Text = text, FontFamily = Mono, FontSize = 13, IsTextSelectionEnabled = true, Padding = new Thickness(12, 4, 12, 12) },
        };
        var stack = new StackPanel();
        stack.Children.Add(header);
        stack.Children.Add(body);
        return new Border
        {
            Background = Theme("CardBackgroundFillColorSecondaryBrush"),
            BorderBrush = Theme("CardStrokeColorDefaultBrush"),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            Child = stack,
        };
    }

    private UIElement TableView(Table table)
    {
        var grid = new Grid { BorderBrush = Theme("CardStrokeColorDefaultBrush"), BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6) };
        var columns = table.OfType<TableRow>().Select(r => r.Count).DefaultIfEmpty(0).Max();
        for (var c = 0; c < columns; c++) grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        var r = 0;
        foreach (var row in table.OfType<TableRow>())
        {
            grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            var c = 0;
            foreach (var cell in row.OfType<TableCell>())
            {
                var inner = new StackPanel();
                foreach (var b in cell) AddBlock(inner, b);
                var border = new Border
                {
                    BorderBrush = Theme("CardStrokeColorDefaultBrush"),
                    BorderThickness = new Thickness(0, 0, 1, 1),
                    Padding = new Thickness(8, 4, 8, 4),
                    Background = row.IsHeader ? Theme("CardBackgroundFillColorSecondaryBrush") : null,
                    Child = inner,
                };
                Grid.SetRow(border, r);
                Grid.SetColumn(border, c++);
                grid.Children.Add(border);
            }
            r++;
        }
        return new ScrollViewer { HorizontalScrollBarVisibility = ScrollBarVisibility.Auto, VerticalScrollBarVisibility = ScrollBarVisibility.Disabled, HorizontalScrollMode = ScrollMode.Auto, Content = grid };
    }
}
