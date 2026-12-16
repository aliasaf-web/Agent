using Microsoft.UI.Xaml;

namespace AgentApp;

public sealed partial class MainWindow
{
    /// <summary>Fills the window with sample content, for checking the layout without an AI service.</summary>
    private void ShowDemo()
    {
        EmptyState.Visibility = Visibility.Collapsed;
        AddUser("Find out why the tests in this project fail and fix it.", false);
        BeginStep("run_command", "python -m pytest -x");
        _currentStep?.Append("FAILED tests/test_parse.py::test_dates - ValueError: time data '15/12/2026' does not match format\n1 failed, 24 passed\n", null);
        EndStep(false, "exit code 1");
        BeginStep("read_file", "src\\parse.py");
        EndStep(true, "84 lines");
        AppendAssistant("## What I found\n\nThe date parser only accepts the **ISO format**, but the test uses *day/month/year*. See [the docs](https://docs.python.org/3/library/datetime.html).\n\n1. Accept both formats\n2. Keep `fmt` as the first choice\n\n```python\nfor fmt in (\"%Y-%m-%d\", \"%d/%m/%Y\"):\n    try:\n        return datetime.strptime(text, fmt)\n    except ValueError:\n        pass\n```\n\n| Format | Example |\n|---|---|\n| ISO | 2026-12-15 |\n| UK | 15/12/2026 |\n\n- first point\n- second point\n");
        _currentText = null;
        BeginStep("edit_file", "src\\parse.py");
        _currentStep?.Append("- fmt = \"%Y-%m-%d\"\n", Ui.Bad(Root));
        _currentStep?.Append("+ fmt = (\"%Y-%m-%d\", \"%d/%m/%Y\")\n", Ui.Good(Root));
        EndStep(true, "edited");
        AddNote("info", "Used 4,210 tokens so far.");
        BeginStep("run_command", "python -m pytest");
        ShowApproval("run command: Remove-Item -Recurse build (risky: deletes files)\u001ftrue");
        ShowTasks("[{\"text\":\"Find the failing test\",\"status\":\"done\"},{\"text\":\"Fix the date parser\",\"status\":\"done\"},{\"text\":\"Run all tests again\",\"status\":\"doing\"},{\"text\":\"Summarise the change\",\"status\":\"todo\"}]");
        ShowChanges(Newtonsoft());
        SetState("Waiting for you", true);
        StateText.Text = "Waiting for you";
        UsageText.Text = "4,210 in / 612 out";
        SessionList.Items.Add(new Microsoft.UI.Xaml.Controls.ListViewItem { Content = "Fix the failing date tests", IsSelected = true });
        SessionList.Items.Add(new Microsoft.UI.Xaml.Controls.ListViewItem { Content = "Summarise the quarterly report" });
        SessionList.Items.Add(new Microsoft.UI.Xaml.Controls.ListViewItem { Content = "Rename holiday photos by date" });
    }

    private static System.Text.Json.Nodes.JsonArray Newtonsoft() =>
        (System.Text.Json.Nodes.JsonArray)System.Text.Json.Nodes.JsonNode.Parse("[{\"path\":\"C:\\\\Users\\\\you\\\\work\\\\src\\\\parse.py\",\"backup\":\"x\"},{\"path\":\"C:\\\\Users\\\\you\\\\work\\\\notes.txt\"}]")!;
}
