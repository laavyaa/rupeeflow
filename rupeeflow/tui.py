import os
import asyncio
from calendar import monthrange

from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    DirectoryTree,
    Footer,
    Header,
    Label,
    Markdown,
    ProgressBar,
    Static,
)

try:
    from textual_plotext import PlotextPlot
except ImportError:

    class PlotextPlot(Static):
        pass


from rupeeflow.ai_worker import generate_actionable_insights, process_transactions
from rupeeflow.database import clear_semantic_cache, init_db
from rupeeflow.ingestion import ingest_file
from rupeeflow.logic import analyze_transactions, project_wealth

ICON_RUPEE = "₹"

ASCII_LOGO = """[#00ffcc]
  [ ₹ ] RUPEEFLOW AI
[/]"""

EMPTY_LEDGER_ART = """
[dim]
    =======================
   |  Awaiting data to     |
   |  begin AI analysis.   |
    =======================
[/dim]
"""

EMPTY_CHART_ART = """
[dim]
    ^
    |   .
    |    .
    |     .
    |      .
    +-------->
  Ready to Plot
[/dim]
"""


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


class TransactionDetailModal(ModalScreen):
    def __init__(self, tx, **kwargs):
        super().__init__(**kwargs)
        self.tx = tx

    def compose(self) -> ComposeResult:
        with Vertical(id="tx-modal"):
            yield Label("TRANSACTION DETAILS", id="tx-dialog-title")

            with Container(id="tx-details-grid"):
                yield Label("Date:", classes="tx-label")
                yield Label(str(self.tx.date), classes="tx-value")

                yield Label("Amount:", classes="tx-label")
                yield Label(
                    f"{ICON_RUPEE}{self.tx.amount:,.2f}", classes="tx-value", id="tx-amount-val"
                )

                yield Label("Category:", classes="tx-label")
                yield Label(self.tx.category or "Unknown", classes="tx-value")

                yield Label("Name:", classes="tx-label")
                yield Label(self.tx.clean_name or "N/A", classes="tx-value")

            yield Label("Description:", classes="tx-label", id="raw-desc-label")
            yield Label(self.tx.raw_description, id="raw-desc-value")

            with Horizontal(id="tx-btn-container"):
                yield Button("Close", variant="primary", id="close-tx-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-tx-btn":
            self.dismiss()


class BarChart(Static):
    def update_data(self, analysis):
        if not analysis:
            self.update("")
            return

        cat_spending = analysis.get("category_spending", {})
        if not cat_spending:
            self.update("")
            return

        cleaned_spending = {k if k else "Unknown": v for k, v in cat_spending.items() if v > 0}

        if not cleaned_spending:
            self.update("")
            return

        sorted_cats = sorted(cleaned_spending.items(), key=lambda item: item[1], reverse=True)
        max_val = max(v for k, v in sorted_cats) if sorted_cats else 1

        colors = [
            "#ff3333",
            "#33ff33",
            "#3333ff",
            "#ff33ff",
            "#33ffff",
            "#ffff33",
            "#ff9933",
            "#3399ff",
            "#99ff33",
            "#33ff99",
            "#9933ff",
            "#ff3399",
        ]

        lines = []
        max_bar_width = 15

        for i, (cat, val) in enumerate(sorted_cats):
            color = colors[i % len(colors)]
            bar_len = int((val / max_val) * max_bar_width)
            if bar_len == 0 and val > 0:
                bar_len = 1

            padded_label = f"{cat[:14]:<14}"
            val_str = f"₹{val/1000:.1f}k" if val >= 1000 else f"₹{val:.0f}"
            val_str = f"{val_str:>6}"

            filled = "█" * bar_len
            empty = "░" * (max_bar_width - bar_len)
            lines.append(f"[{color}]{padded_label} {val_str} {filled}[/][#444444]{empty}[/]")

        self.update("\n".join(lines))


class LineChart(PlotextPlot):
    def update_data(self, analysis, potential_savings=0):
        if not analysis:
            self.plt.clear_figure()
            self.refresh()
            return

        savings = potential_savings

        projected = project_wealth(savings, years=10, cagr=0.12)

        if not projected:
            return

        years = [f"{i} Yr" if i % 2 == 0 else "" for i in range(1, 11)]
        y_vals = projected

        def format_inr(value):
            if value >= 10000000:
                return f"₹{value/10000000:.1f}Cr"
            elif value >= 100000:
                return f"₹{value/100000:.1f}L"
            elif value >= 1000:
                return f"₹{value/1000:.1f}k"
            return f"₹{value:.0f}"

        self.plt.clear_figure()
        self.plt.plot(y_vals, marker="braille", color="blue")
        self.plt.xticks(list(range(10)), years)

        min_y = min(y_vals)
        max_y = max(y_vals)
        num_ticks = 6
        step = (max_y - min_y) / (num_ticks - 1) if num_ticks > 1 else 0
        y_ticks = [min_y + (step * i) for i in range(num_ticks)]

        self.plt.yticks(y_ticks, [format_inr(y) for y in y_ticks])

        self.plt.theme("dark")
        self.plt.frame(True)
        self.plt.axes_color("none")
        self.refresh()


class RupeeFlowApp(App):
    CSS = """
    Screen {
        background: #1e1e1e;
    }
    
    Header {
        background: #111111;
        color: #00ffcc;
        text-style: bold;
    }

    #main-grid {
        layout: grid;
        grid-size: 3 1;
        grid-columns: 2fr 5fr 3fr;
        padding: 1;
        grid-gutter: 1;
    }
    
    .box {
        border: round #336699;
        padding: 0 1;
        background: #252525;
        height: 100%;
    }
    
    .box-title {
        width: 100%;
        content-align: center middle;
        text-style: bold;
        color: #ffffff;
        background: #336699;
        margin-bottom: 1;
    }

    /* Column Specific */
    #left-col {
        layout: grid;
        grid-size: 1 2;
        grid-rows: 4fr 6fr;
        grid-gutter: 1;
    }
    
    #right-col {
        layout: grid;
        grid-size: 1 2;
        grid-rows: 35fr 65fr;
        grid-gutter: 1;
    }
    
    #config-box, #viz-box, #wealth-box {
        height: 100%;
        overflow-x: hidden;
    }
    
    #config-box {
        overflow-y: auto;
    }
    
    #insight-text-box, #viz-box, #wealth-box {
        overflow-y: hidden;
    }
    
    /* Config UI */
    #file-path {
        color: #cccccc;
        margin-bottom: 1;
    }
    .btn-row {
        layout: grid;
        grid-size: 2 1;
        grid-gutter: 1;
        height: 3;
        margin-bottom: 1;
    }
    .btn-row Button {
        width: 100%;
        height: 100%;
        min-width: 5;
    }
    #status-label {
        color: #00ffcc;
        margin-top: 1;
        margin-bottom: 1;
    }
    
    /* Empty States */
    .empty-art {
        content-align: center middle;
        height: 100%;
        width: 100%;
    }

    /* Modal Screens */
    FilePickerModal, TransactionDetailModal {
        align: center middle;
        background: #000000 80%;
    }

    /* Modal Inner Boxes */
    #tx-modal {
        width: 50%;
        min-width: 50;
        max-width: 80;
        height: auto;
        border: thick #336699;
        background: #1e1e1e;
        padding: 1 2;
    }
    #tx-dialog-title {
        content-align: center middle;
        width: 100%;
        text-style: bold;
        color: #00ffcc;
        margin-bottom: 1;
        padding-bottom: 1;
        border-bottom: solid #336699;
    }
    #tx-details-grid {
        layout: grid;
        grid-size: 2;
        grid-columns: 1fr 3fr;
        grid-gutter: 1 2;
        height: auto;
        margin-bottom: 1;
    }
    .tx-label {
        color: #888888;
        text-align: right;
        text-style: bold;
        width: 100%;
    }
    .tx-value {
        color: #ffffff;
        width: 100%;
    }
    #tx-amount-val {
        color: #00ffcc;
        text-style: bold;
    }
    #raw-desc-label {
        text-align: left;
        margin-top: 1;
        margin-bottom: 1;
    }
    #raw-desc-value {
        color: #cccccc;
        background: #111111;
        padding: 1;
        width: 100%;
        border: round #336699;
        height: auto;
    }
    #tx-btn-container {
        align: center middle;
        height: auto;
        width: 100%;
        margin-top: 1;
    }
    #close-tx-btn {
        min-width: 16;
    }
    #picker-dialog {
        width: 60%;
        height: 80%;
        border: thick #336699;
        background: #1e1e1e;
        padding: 1;
    }
    
    #ai-scroll {
        height: 100%;
        overflow-y: auto;
        scrollbar-gutter: stable;
    }
    
    #ai-markdown {
        height: auto;
        margin-right: 1;
        padding-bottom: 2;
    }
    
    .wealth-rationale {
        display: none;
    }
    
    #line-chart {
        height: 100%;
        padding-bottom: 2;
    }
    
    #bar-chart {
        height: 100%;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("o", "open_file", "Open File"),
        ("c", "clear_data", "Clear Data"),
        ("x", "clear_cache", "Clear Cache"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main-grid"):
            # LEFT COLUMN
            with Vertical(id="left-col"):
                with Container(id="config-box", classes="box"):
                    yield Label("CONFIG & INGESTION", classes="box-title")
                    yield Static(ASCII_LOGO)
                    yield Label("File Path: [None]", id="file-path")
                    with Horizontal(classes="btn-row"):
                        yield Button("Load Data", id="btn-load", variant="primary")
                        yield Button("Clear", id="btn-clear", variant="error")
                    yield Label("Awaiting Data...", id="status-label")
                    yield ProgressBar(
                        total=100, show_eta=False, show_percentage=True, id="progress-bar"
                    )

                with Container(id="insight-text-box", classes="box"):
                    yield Label("AI FINANCIAL TIPS", classes="box-title")
                    with VerticalScroll(id="ai-scroll"):
                        yield Markdown("AI Insights will appear here.", id="ai-markdown")

            # MIDDLE COLUMN
            with Vertical(id="mid-col", classes="box"):
                yield Label("TRANSACTIONS TABLE", classes="box-title")
                yield Static(EMPTY_LEDGER_ART, id="empty-ledger-art", classes="empty-art")
                yield DataTable(id="tx-table")

            # RIGHT COLUMN
            with Vertical(id="right-col"):
                with Container(id="viz-box", classes="box"):
                    yield Label("AVERAGE MONTHLY SPEND", classes="box-title")
                    yield Static(EMPTY_CHART_ART, id="empty-viz-art", classes="empty-art")
                    yield BarChart(id="bar-chart")

                with Container(id="wealth-box", classes="box"):
                    yield Label("WEALTH PROJECTION", classes="box-title")
                    yield LineChart(id="line-chart")

        yield Footer()

    def on_mount(self) -> None:
        init_db()
        self.title = "RupeeFlowApp - Personal Finance"
        table = self.query_one(DataTable)
        table.add_columns("Date", "Name", "Category", "Amount")
        table.cursor_type = "row"
        table.display = False
        self.query_one("#bar-chart").display = False
        self.query_one("#line-chart").display = False

    def action_open_file(self):
        self.on_button_pressed(Button.Pressed(self.query_one("#btn-load")))

    def action_clear_data(self):
        self.on_button_pressed(Button.Pressed(self.query_one("#btn-clear")))

    def action_clear_cache(self):
        clear_semantic_cache()
        self.notify("Semantic AI Cache Cleared!", severity="information")

    @on(Button.Pressed)
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-clear":
            self.query_one(DataTable).clear()
            self.query_one(DataTable).display = False
            self.query_one("#empty-ledger-art").display = True

            self.query_one("#bar-chart").display = False
            self.query_one("#empty-viz-art").display = True

            self.query_one("#line-chart").display = False

            self.query_one("#ai-markdown").update("AI Insights will appear here.")
            self.query_one("#progress-bar").progress = 0
            self.query_one("#status-label").update("Awaiting Data...")
            self.query_one("#file-path").update("File Path: [None]")
            return

        if event.button.id != "btn-load":
            return

        def set_file(path: str | None) -> None:
            if path:
                display_path = path if len(path) <= 30 else "..." + path[-27:]
                self.query_one("#file-path").update(f"File Path: {display_path}")
                self.run_analysis(path)

        self.push_screen(FilePickerModal(os.path.expanduser("~")), set_file)

    @work(exclusive=True)
    async def run_analysis(self, filepath: str) -> None:
        async def update_ui(status_text: str, advance: float = 0):
            self._update_status(status_text, advance)
            await asyncio.sleep(0.1)

        await update_ui("Parsing file...", 10)

        transactions = await asyncio.to_thread(ingest_file, filepath)
        if not transactions:
            await update_ui("No transactions found or error parsing.", 0)
            return

        # Sort transactions chronologically (newest first)
        transactions.sort(key=lambda x: x.date, reverse=True)

        await update_ui("AI Categorization (Batching)...", 10)

        def batch_callback(current, total, batch_size):
            pct = 60 / total
            self._update_status(f"AI Batch {current}/{total} ({batch_size} txns)...", pct)

        await process_transactions(transactions, progress_callback=batch_callback)

        await update_ui("Calculating Wealth...", 5)
        analysis = await asyncio.to_thread(analyze_transactions, transactions)

        cat_spending = analysis.get("category_spending", {})

        # Implement Scalable Time Math
        monthly_factor = 1.0
        days_span = 30
        monthly_average_spending = cat_spending

        if transactions:
            min_date = min(tx.date for tx in transactions)
            max_date = max(tx.date for tx in transactions)
            days_span = max((max_date - min_date).days, 1)

            unique_months = set((tx.date.year, tx.date.month) for tx in transactions)
            if unique_months:
                total_days_in_months = sum(monthrange(y, m)[1] for y, m in unique_months)
                avg_month_length = total_days_in_months / len(unique_months)
            else:
                avg_month_length = 30.44

            if days_span > avg_month_length:
                monthly_factor = days_span / avg_month_length
                monthly_average_spending = {k: v / monthly_factor for k, v in cat_spending.items()}

        await update_ui("Generating AI Insights...", 10)
        insights_data = await generate_actionable_insights(
            monthly_average_spending, days_span, monthly_factor
        )

        insights_md = insights_data.get("tips_markdown", "No insights generated.")
        potential = insights_data.get("recommended_monthly_savings", 0.0)
        rationale = insights_data.get("savings_rationale", "")

        if potential > 0:
            insights_md += f"\n\n---\n\n**🎯 Target SIP:** {ICON_RUPEE}{potential:,.0f}/mo\n\n*Rationale: {rationale}*"

        self.query_one("#progress-bar").progress = 100
        await update_ui("Done!", 0)

        # Ensure the UI chart receives the normalized spending
        analysis["category_spending"] = monthly_average_spending

        self._render_dashboard(transactions, analysis, insights_md, potential)

    def _update_status(self, text: str, advance: float):
        self.query_one("#status-label").update(text)
        if advance > 0:
            self.query_one("#progress-bar").advance(advance)

    def _render_dashboard(self, transactions, analysis, insights_md, potential):
        table = self.query_one(DataTable)
        table.clear()

        # Icon mapping for visuals
        def get_icon(cat: str) -> str:
            icons = {
                "Groceries": "🛒",
                "Dining": "🍔",
                "Shopping": "🛍️",
                "Transport": "🚕",
                "Entertainment": "🍿",
                "Travel": "✈️",
                "Health": "💊",
                "Education": "📚",
                "Fees": "🏛️",
                "Transfers": "💸",
                "Gifts": "🎁",
                "Utilities": "⚡",
                "Loans": "🏦",
                "Housing": "🏠",
                "Subscriptions": "🛠️",
                "Other": "❓",
            }
            return icons.get(cat, "❓")

        self.transactions = transactions
        for i, tx in enumerate(transactions):
            icon = get_icon(tx.category or "Other")
            name_display = (tx.clean_name or tx.raw_description)[:25]
            cat_display = f"{icon} {tx.category or 'Unknown'}"
            table.add_row(
                str(tx.date),
                name_display,
                cat_display[:15],
                f"{ICON_RUPEE}{tx.amount:,.2f}",
                key=str(i),
            )

        table.display = True
        self.query_one("#empty-ledger-art").display = False

        bar_chart = self.query_one("#bar-chart", BarChart)
        bar_chart.update_data(analysis)
        bar_chart.display = True
        self.query_one("#empty-viz-art").display = False

        self.query_one("#ai-markdown").update(insights_md)

        line_chart = self.query_one("#line-chart", LineChart)
        line_chart.update_data(analysis, potential)
        line_chart.display = True

    @on(DataTable.RowSelected)
    def on_row_selected(self, event: DataTable.RowSelected):
        idx = int(event.row_key.value)
        tx = self.transactions[idx]
        self.push_screen(TransactionDetailModal(tx))


def main():
    app = RupeeFlowApp()
    app.run()


if __name__ == "__main__":
    main()
