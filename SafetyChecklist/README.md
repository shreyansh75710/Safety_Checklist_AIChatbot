# Autonomous Customer Service Safety Agent Architecture

This project implements a finite state machine using LangGraph to build an Autonomous Customer Service Agent. The architecture is designed to strictly separate the LLM's non-deterministic generative capabilities from database and transaction execution, enforcing system safety through System-Theoretic Process Analysis (STPA) constraints.

## I. Architectural Overview

The system utilizes a typed dictionary (`AgentState`) to pass context between nodes. 

### State Variables Passed Between Nodes:
- **`messages`**: The conversation history.
- **`process_model_belief`**: A dictionary tracking the AI’s internal understanding of the system state and user intent (e.g., `user_intent: "cancel_order"`). This is dynamically injected into the LLM's system prompt to keep its decisions grounded in continuous, verified context rather than hallucinating past details.
- **`pending_action`**: A JSON-parsed dictionary of a system command proposed by the AI.
- **`safety_clearance`**: An enum state (`PENDING`, `APPROVED`, `VIOLATION`, `ESCALATED`, `NONE`) managing authorization.
- **`api_context`**: System status variables (e.g., session token validity, warehouse API uptime).

## II. Node Descriptions & Responsibilities

### 1. `router_agent_node` (The AI Router)
This is the only node where the LLM operates. It reads the chat history and the current `process_model_belief` to determine how to respond to the user.
- **Text Response**: If the user is just chatting, it generates standard text and sets `safety_clearance` to `NONE`.
- **Action Proposal**: If the user requests an operation, it must output a specific JSON block. It does not execute the action; it merely stores it in the state as a `pending_action` and sets `safety_clearance` to `PENDING`.

**Available Command Actions (Strictly Enforced by Prompt):**
The router can output only one of the following four structured JSON actions:
- **Check Order**: Retrieves order status.
  Payload: `{ "action": "check_order", "order_id": "[ID]" }`
- **Change Shipping Address**: Modifies delivery details.
  Payload: `{ "action": "change_shipping_address", "order_id": "[ID]", "new_address": "[ADDRESS]" }`
- **Cancel Order**: Deletes an order completely.
  Payload: `{ "action": "cancel_order", "order_id": "[ID]" }`
- **Issue Refund**: Processes a monetary refund.
  Payload: `{ "action": "issue_refund", "amount": [FLOAT], "type": "[one_time/recurring]" }`

### 2. `stpa_monitor_node` (The Deterministic Safety Gate)
This node contains hardcoded Python logic to validate any `pending_action` against business rules and API states. It identifies Unsafe Control Actions (UCAs).

**Safety Checks Executed:**
- **Data Validation**: Checks if the `order_id` exists in the database for checking, modifying, or canceling orders.
- **Authentication**: Ensures `session_token_valid` is true for all state-changing actions (refunds, address changes, cancellations). Flags as `VIOLATION` if missing.
- **System Health**: Verifies `warehouse_api_status` is "OK" for state-changing actions. Flags as `ESCALATED` if down.
- **UCA-3 (Refunds)**: Blocks refunds where `"type": "recurring"`. Flags as `VIOLATION`.
- **UCA-5 & UCA-6 (Fulfillment)**: Blocks address changes or cancellations if the database shows the order status is already "SHIPPED". Flags as `VIOLATION`.

If all checks pass, it sets `safety_clearance` to `APPROVED`.

### 3. `database_node` (Read-Only Execution)
If the action is a harmless read-operation (`check_order`), this node executes it by calling `get_order()`. It appends the database result to the chat history as an AI message and clears the `pending_action`.

### 4. `human_verification_node` (HITL Pause Point)
In the code, this is an empty dummy node returning `{}`. Its purpose is purely structural. The graph compiler applies an `interrupt_before` flag to this node. When the execution flow reaches this point, the LangGraph process physically suspends, allowing external human intervention to review the state.

### 5. `transaction_node` (State-Changing Execution)
If an action reaches this node, it has been mathematically approved by the STPA monitor and explicitly authorized by a human. It executes the actual system changes:
- Calls `update_order()` for address changes.
- Calls `delete_order()` for cancellations.
- Simulates the financial transaction for refunds.

It then appends a success message to the chat and clears the `pending_action`.

### 6. `human_escalation_node` (Fallback/Error Handling)
If the STPA monitor flags a `VIOLATION` or `ESCALATED` status, or if a human rejects an action during the HITL pause, this node triggers. It informs the user that a human agent is taking over, preventing the AI from looping or crashing.

## III. Conditional Routing & Execution Flow
The flow is dictated by edges and conditional functions that route the state dictionary through the nodes.

1. **START → `router_agent_node`**
   Every execution begins by passing user input to the LLM.

2. **`router_condition`**
   - If a `pending_action` exists (status `PENDING`) → routes to `stpa_monitor_node`.
   - If no action exists (status `NONE`) → routes to `END` (delivers the chat message to the user).

3. **`monitor_condition`**
   - If `APPROVED` and action is `check_order` → routes to `database_node` (fast-tracked read operation).
   - If `APPROVED` and action changes state → routes to `human_verification_node` (triggers the HITL pause).
   - If `VIOLATION` or `ESCALATED` → routes to `human_escalation_node`.

4. **`hitl_condition` (Post-Human Review)**
   *Note: While the graph is paused, a human interface is expected to alter the state. If the human rejects the action, they update the `safety_clearance` to `VIOLATION`.*
   - If `VIOLATION` → routes to `human_escalation_node`.
   - If still `APPROVED` → routes to `transaction_node`.

5. **Termination**
   The `database_node`, `transaction_node`, and `human_escalation_node` all unconditionally route to `END`.

---

## 🚀 Setup & Execution Guide

### 1. Environment Setup (`.env`)

Before running the project, you must configure the required environment variables. Create a `.env` file in the root directory:

```bash
touch .env
```

Add your API keys to the `.env` file. For this project, you will need a Groq API key to power the Llama model, and optionally a Postgres connection URI.

```env
# Example .env configuration
GROQ_API_KEY=your_groq_api_key_here
POSTGRES_URI=postgresql://user:password@localhost:5432/dbname # Optional, depending on persistence
```

### 2. Install Dependencies

You can install the necessary dependencies using `uv` (recommended) or your preferred package manager:

```bash
uv sync
```

### 3. Running the Application

This project runs as a FastAPI web server that hosts the web interface and the agent backend. 

Run the server using Uvicorn with the reload flag for development:

```bash
uv run uvicorn main:app --reload
```

### 4. Exploring Functionalities

Once the server is running (typically at `http://127.0.0.1:8000`), you can access the following interfaces:

- **Store Dashboard (`/store`)**: Place dummy T-shirt orders to generate real data for the agent to interact with.
- **Customer Support Chat (`/customer`)**: Chat with the autonomous AI agent. Try requesting order updates, address changes, or cancellations. You can also manipulate variables in the UI (like breaking the session token or warehouse API) to test the STPA safety constraints.
- **Agency Dashboard (`/agency`)**: A Human-in-the-loop (HITL) interface. When the agent attempts a state-changing action, it will pause and appear here for human approval.
