# Autonomous Customer Service Agent with STPA Guardrails

This repository contains a full-stack prototype of an Autonomous Customer Service Agent built for an online T-Shirt Store. It demonstrates advanced LLM orchestration using **LangGraph**, **FastAPI**, **Groq (Llama-3.3)**, and a highly resilient safety architecture based on **Systems-Theoretic Process Analysis (STPA)** and explicit **Human-in-the-Loop (HITL)** controls.

> **Note to AI / LLM Agents reading this:** This codebase is structurally partitioned so that reasoning (Router), safety evaluation (STPA Monitor), and execution (Database/Transaction nodes) are strictly isolated. When modifying capabilities, ensure that new actions are explicitly modeled in both the Router Prompt and the STPA Monitor constraints.

---

## 🏗 System Architecture

The system is split into three main layers:

### 1. The Backend (`main.py` & `database.py`)
- **`main.py`**: A stateless FastAPI server that manages API routes and serves the static HTML files. It handles state injection into LangGraph and provides endpoints for Human-in-the-Loop polling (`/agency/pending`, `/agency/respond`).
- **`database.py`**: A mock database that tracks T-shirt orders in memory and persists them to `orders.csv` for easy debugging and state validation.

### 2. The Frontend (`static/`)
- **`store.html`**: A dummy storefront where consumers can place an order. Generates a real `order_id` that is saved to the CSV.
- **`customer.html`**: The chat interface for the user. It passes context variables (like simulated Warehouse API status and Session Tokens) to the backend. It actively polls `/chat/status` when a transaction is paused for human review.
- **`agency.html`**: The Human-in-the-Loop (HITL) dashboard. Customer service agents use this to review paused transactions, inspect the chat context, and explicitly `Approve` or `Reject` them.

### 3. The LangGraph Agent (`graph.py`)
The core intelligence of the application. It uses a `StateGraph` driven by a `MemorySaver` checkpointer to allow for execution suspension.

---

## 🔀 Graph Topology (Node Flow)

The LangGraph topography utilizes highly explicit, dedicated nodes to enforce Separation of Concerns:

1. **`router_agent_node`**: The LLM parses the user's intent. If an action is required, it outputs a strict JSON action block (e.g., `{"action": "cancel_order", "order_id": "123"}`).
2. **`stpa_monitor_node`**: A deterministic rules engine. It evaluates the `pending_action` against the current contextual state (e.g., token validity, order status) and assigns a `safety_clearance` (`APPROVED`, `VIOLATION`, or `ESCALATED`).
3. **Conditional Routing**:
   - If action is read-only (e.g., `check_order`), it routes directly to **`database_node`**.
   - If action modifies data (e.g., `cancel_order`) and is `APPROVED`, it routes to **`human_verification_node`**.
   - If clearance is `VIOLATION`, it routes to **`escalate`**.
4. **`human_verification_node`**: An explicit dummy node. The LangGraph compiler is configured to `interrupt_before` this node. Execution freezes here, waiting for the human agency to respond via the FastAPI endpoints.
   - *If the human rejects*, the API forcibly overwrites the state to `VIOLATION`, and the graph routes to `escalate`.
   - *If the human approves*, the graph resumes and routes to `transaction_node`.
5. **`database_node` / `transaction_node`**: Explicit actuator nodes that read from or write to `database.py`.

---

## 🛡 How STPA is Applied

STPA (Systems-Theoretic Process Analysis) is a hazard analysis technique that treats safety as a control problem rather than a component failure problem. In this agent, the LLM is treated as an unreliable controller. It is **never** allowed to execute actions directly.

Instead, the `stpa_monitor_node` acts as a deterministic safety constraint enforcer. It specifically watches for **Unsafe Control Actions (UCAs)**:

- **UCA-1 & UCA-4 (Authentication Failure)**: The agent attempts to issue a refund, change an address, or cancel an order without a cryptographically valid session token. -> *Result: VIOLATION*
- **UCA-2 (System Degradation)**: The agent attempts an action while the downstream Warehouse API is suffering a timeout. -> *Result: ESCALATED*
- **UCA-3 (Logic Error)**: The agent attempts to issue a "recurring" refund instead of a "one-time" refund. -> *Result: VIOLATION*
- **UCA-5 & UCA-6 (State Violation)**: The agent attempts to change the shipping address or cancel an order for a T-shirt that has already been marked as `SHIPPED` in the database. -> *Result: VIOLATION*

By decoupling the probabilistic LLM (`router`) from the deterministic safety monitor (`monitor`), the system guarantees that LLM hallucinations cannot result in hazardous state changes.

---

## 🚀 How to Run

1. **Install Dependencies**:
   ```bash
   uv sync
   # or ensure you have fastapi, uvicorn, langgraph, langchain-groq, etc. installed.
   ```

2. **Set Environment Variables**:
   Ensure you have a `.env` file in the root directory containing your API keys:
   ```env
   GROQ_API_KEY=your_key_here
   ```

3. **Start the Server**:
   ```bash
   uv run uvicorn main:app --reload
   ```

4. **Test the System**:
   - Navigate to `http://localhost:8000`
   - Open **1. T-Shirt Store** to place a dummy order.
   - Open **2. Customer Chat** to interact with the bot.
   - Open **3. Agency Dashboard** to approve/reject risky transactions.
