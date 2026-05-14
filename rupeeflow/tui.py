import os
import asyncio
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import Header, Footer, Button, DataTable, ProgressBar, Label, Static, Input, DirectoryTree
from textual.screen import Screen, ModalScreen
from textual import work, on

try:
    from textual_plotext import PlotextPlot
except ImportError:
    class PlotextPlot(Static):
        pass

from rupeeflow.database import init_db
from rupeeflow.ingestion import ingest_file
from rupeeflow.ai_worker import process_transactions
from rupeeflow.logic import analyze_transactions, project_wealth

# Nerd font symbols for a premium feel
ICON_RUPEE = "₹"
ICON_CHART = "📈"
ICON_SAVE = "💎"
ICON_WARN = "⚠️"

class FilePickerModal(ModalScreen[str]):
    def __init__(self, path: str = ".", **kwargs):
        super().__init__(**kwargs)
        self.path = path

    def compose(self) -> ComposeResult:
        with Vertical(id="picker-dialog"):
            yield Label("Select a statement file (.csv or .pdf)", classes="dialog-title")
            yield DirectoryTree(self.path, id="tree")
            yield Button("Cancel", variant="error", id="cancel-btn")

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        if event.path.is_file() and event.path.suffix.lower() in [".csv", ".pdf"]:
            self.dismiss(str(event.path))
        else:
            self.app.notify("Please select a .csv or .pdf file", severity="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel-btn":
            self.dismiss(None)

class LoadingScreen(Screen):
    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="loading-container", classes="centered"):
            yield Label(f"{ICON_CHART} RupeeFlow AI Initialization", id="title")
            with Horizontal(id="file-picker-container"):
                yield Button("Browse File...", variant="primary", id="browse-btn")
                yield Label("No file selected", id="selected-file-label")
            yield Button("Analyze Wealth", variant="success", id="start-btn", disabled=True)
            yield ProgressBar(total=100, show_eta=False, id="progress-bar")
            yield Label("Waiting for input...", id="status-label")
        yield Footer()

    @on(Button.Pressed, "#browse-btn")
    def browse_file(self):
        def set_file(path: str | None) -> None:
            if path:
                self.selected_file = path
                self.query_one("#selected-file-label", Label).update(f"Selected: {os.path.basename(path)}")
                self.query_one("#start-btn", Button).disabled = False

        self.app.push_screen(FilePickerModal(os.path.expanduser("~")), set_file)

    @on(Button.Pressed, "#start-btn")
    def start_analysis(self) -> None:
        if hasattr(self, 'selected_file'):
            self.query_one("#start-btn").disabled = True
            self.query_one("#browse-btn").disabled = True
            self.run_analysis(self.selected_file)

    @work(exclusive=True)
    async def run_analysis(self, filepath: str) -> None:
        status = self.query_one("#status-label", Label)
        progress = self.query_one("#progress-bar", ProgressBar)
        
        status.update("Parsing file...")
        progress.advance(20)
        
        transactions = await asyncio.to_thread(ingest_file, filepath)
        if not transactions:
            status.update(f"{ICON_WARN} No transactions found or error parsing.")
            self.query_one("#start-btn").disabled = False
            return

        status.update("AI Categorization (Batching)...")
        progress.advance(30)
        
        await process_transactions(transactions)
        
        status.update("Calculating Wealth Opportunities...")
        progress.advance(40)
        
        analysis = await asyncio.to_thread(analyze_transactions, transactions)
        
        progress.advance(10)
        status.update("Done!")
        
        self.app.show_dashboard(transactions, analysis)


class BarChart(PlotextPlot):
    def __init__(self, analysis, **kwargs):
        super().__init__(**kwargs)
        self.analysis = analysis

    def on_mount(self) -> None:
        cat_spending = self.analysis.get('category_spending', {})
        if not cat_spending:
            return
            
        labels = list(cat_spending.keys())
        values = list(cat_spending.values())
        
        self.plt.bar(labels, values)
        self.plt.title(f"{ICON_CHART} Spending by Category")
        self.plt.theme('dark')
        self.refresh()

class LineChart(PlotextPlot):
    def __init__(self, analysis, **kwargs):
        super().__init__(**kwargs)
        self.analysis = analysis

    def on_mount(self) -> None:
        spare_change = self.analysis.get('spare_change_50', 0)
        projected = project_wealth(spare_change, years=10, cagr=0.12)
        
        if not projected:
            return
            
        years = list(range(1, 11))
        
        self.plt.plot(years, projected, marker="braille")
        self.plt.title(f"{ICON_SAVE} 10-Year Opportunity (12% CAGR)")
        self.plt.theme('dark')
        self.refresh()


class DashboardScreen(Screen):
    def __init__(self, transactions, analysis, **kwargs):
        super().__init__(**kwargs)
        self.transactions = transactions
        self.analysis = analysis

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            with Horizontal(id="top-stats", classes="box"):
                yield Static(f"{ICON_SAVE} Spare Change (₹50 roundup): {ICON_RUPEE}{self.analysis['spare_change_50']:,.2f}", classes="stat")
                traps = len(self.analysis['frequency_traps'])
                yield Static(f"{ICON_WARN} Frequency Traps: {traps}", classes="stat")
                
            with Horizontal():
                yield DataTable(id="tx-table")
                with Vertical(id="charts"):
                    yield BarChart(self.analysis, id="bar-chart", classes="chart")
                    yield LineChart(self.analysis, id="line-chart", classes="chart")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Date", "Raw Desc", "Clean Name", "Category", "Amount")
        for tx in self.transactions:
            table.add_row(str(tx.date), tx.raw_description[:20], tx.clean_name, tx.category, f"{ICON_RUPEE}{tx.amount:,.2f}")

class RupeeFlowApp(App):
    CSS = """
    Screen {
        background: $surface;
    }
    .centered {
        align: center middle;
        height: 100%;
        width: 100%;
    }
    #loading-container > * {
        width: 100%;
        content-align: center middle;
        text-align: center;
    }
    #title {
        text-style: bold;
        margin-bottom: 2;
    }
    FilePickerModal {
        align: center middle;
    }
    #picker-dialog {
        width: 60%;
        height: 80%;
        border: thick $background 80%;
        background: $surface;
        padding: 1;
        align: center top;
    }
    .dialog-title {
        text-style: bold;
        margin-bottom: 1;
        content-align: center middle;
        width: 100%;
    }
    #tree {
        width: 100%;
    }
    #cancel-btn {
        margin-top: 1;
    }
    #file-picker-container {
        height: 3;
        align: center middle;
        margin-bottom: 1;
        width: 100%;
    }
    #browse-btn {
        margin-right: 2;
    }
    #selected-file-label {
        content-align: left middle;
        height: 100%;
        width: 40;
    }
    #start-btn {
        margin-bottom: 2;
    }
    #progress-bar {
        width: 60;
    }
    #status-label {
        content-align: center middle;
        width: 100%;
    }
    .box {
        height: 3;
        border: solid green;
        margin: 1;
        align: center middle;
    }
    .stat {
        margin: 1;
        text-style: bold;
        color: $accent;
    }
    #tx-table {
        width: 60%;
        height: 100%;
        border: solid $primary;
    }
    #charts {
        width: 40%;
        height: 100%;
    }
    .chart {
        height: 50%;
        border: solid $secondary;
        padding: 1 2;
    }
    """

    def on_mount(self) -> None:
        init_db()
        self.push_screen(LoadingScreen())

    def show_dashboard(self, transactions, analysis):
        self.push_screen(DashboardScreen(transactions, analysis))

if __name__ == "__main__":
    app = RupeeFlowApp()
    app.run()
