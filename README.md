# RupeeFlow AI

Transform the "noise" of high-frequency Indian UPI transactions into actionable wealth insights directly from your terminal.

### Demo
https://github.com/user-attachments/assets/7a13e1ec-2dd4-4263-9711-9bc501d0d8ce

### Demo Data
https://github.com/user-attachments/assets/805c4e31-d733-48c8-b734-9abc6541bdeb

---

## 🏗️ High-Level Design (HLD)

RupeeFlow AI utilizes a streamlined architecture, passing raw bank data through a robust Python ingestion layer before leveraging Google Vertex AI for strict categorization and financial analysis.

```mermaid
graph TD
    User([User]) -->|Loads CSV / PDF| UI[Textual TUI Dashboard]
    
    subgraph Data Ingestion
        UI -->|Extract Data| Parser[File Parser]
        Parser -->|Raw Transactions| Batcher[Batch Processor]
    end
    
    subgraph AI & Analysis Engine
        Batcher -->|Uncategorized Data| Model1[Vertex AI: Categorization]
        Model1 -->|Structured Data| Math[Normalization & Projection Math]
        Math -->|Scaled Averages| Model2[Vertex AI: Financial Insights]
    end
    
    Math -.->|Chart Metrics| UI
    Model2 -.->|Target SIP & Tips| UI
```

---

## ✨ Features

- **60fps Terminal UI**: Built entirely for the CLI using `textual`. Features responsive grid layouts, custom ASCII bar charts, and plotext line charts—all entirely navigable by keyboard.
- **Intelligent Parsing**: Seamlessly handles messy bank CSV exports and multi-page PDF statements.
- **AI Categorization**: Leverages Vertex AI (`gemini-2.5-flash-lite`) to map chaotic UPI strings into 16 strict, predefined categories.
- **Dynamic Normalization**: Automatically scales your spending data based on the exact calendar days your statement spans, preventing AI hallucinations.
- **Actionable Insights**: AI-generated financial tips that focus on cutting "wants" over "needs", alongside a dynamically calculated Target SIP.

---

## 🚀 Quick Start

This project uses `uv` for lightning-fast package management.

### Prerequisites
1. Ensure `uv` is installed on your machine.
2. Authenticate with Google Cloud (for Vertex AI access):
```bash
gcloud auth application-default login
```

### Run the Application
Start the TUI dashboard directly using the configured entrypoint:

```bash
uv run rupeeflow
```

---

## 🛠️ Tech Stack
*   **UI Framework:** [Textual](https://github.com/Textualize/textual)
*   **LLM Provider:** Google Vertex AI (`google-cloud-aiplatform`)
*   **Data Processing:** Pandas
*   **PDF Extraction:** PyMuPDF4LLM
*   **Visualizations:** Plotext & Custom ASCII rendering
