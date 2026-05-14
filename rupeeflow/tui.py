import os
import asyncio
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import Header, Footer, Button, DataTable, ProgressBar, Label, Static, Input
from textual.screen import Screen
from textual import work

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

class LoadingScreen(Screen):
    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="loading-container", classes="centered"):
            yield Label(f"{ICON_CHART} RupeeFlow AI Initialization", id="title")
            yield Input(placeholder="Enter path to CSV or PDF (e.g. data/statement.csv)", id="file-input")
            yield Button("Analyze Wealth", variant="success", id="start-btn")
            yield ProgressBar(total=100, show_eta=False, id="progress-bar")
            yield Label("Waiting for input...", id="status-label")
        yield Footer()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "start-btn":
            file_input = self.query_one("#file-input", Input).value
            if not file_input or not os.path.exists(file_input):
                self.query_one("#status-label", Label).update(f"{ICON_WARN} File not found!")
                return
            
            self.query_one("#start-btn").disabled = True
            self.run_analysis(file_input)

    @work(exclusive=True)
    async def run_analysis(self, filepath: str) -> None:
        status = self.query_one("#status-label", Label)
        progress = self.query_one("#progress-bar", ProgressBar)
        
        self.app.call_from_thread(status.update, "Parsing file...")
        self.app.call_from_thread(progress.advance, 20)
        
        transactions = await asyncio.to_thread(ingest_file, filepath)
        if not transactions:
            self.app.call_from_thread(status.update, f"{ICON_WARN} No transactions found or error parsing.")
            self.app.call_from_thread(self.query_one("#start-btn").update, disabled=False)
            return

        self.app.call_from_thread(status.update, "AI Categorization (Batching)...")
        self.app.call_from_thread(progress.advance, 30)
        
        await process_transactions(transactions)
        
        self.app.call_from_thread(status.update, "Calculating Wealth Opportunities...")
        self.app.call_from_thread(progress.advance, 40)
        
        analysis = await asyncio.to_thread(analyze_transactions, transactions)
        
        self.app.call_from_thread(progress.advance, 10)
        self.app.call_from_thread(status.update, "Done!")
        
        self.app.call_from_thread(self.app.show_dashboard, transactions, analysis)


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
    }
    #title {
        text-style: bold;
        font-size: 20;
        margin-bottom: 2;
    }
    #file-input {
        width: 60;
        margin-bottom: 1;
    }
    #start-btn {
        margin-bottom: 2;
    }
    #progress-bar {
        width: 60;
    }
    .box {
        height: 3;
        border: solid green;
        margin: 1;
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
