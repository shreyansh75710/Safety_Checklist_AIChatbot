# LangGraph Agent Architecture and Purpose

## Overview
The `graph.py` file defines an **Autonomous Customer Service Agent** for an online T-Shirt Store. Its main purpose is to interact with customers, chat about their orders or store policies, and perform specific actions on their behalf, such as checking order status, changing shipping addresses, cancelling orders, and issuing refunds. 

To ensure safety and reliability, the agent uses a **LangGraph StateGraph** architecture. This allows the system to separate the AI's decision-making process from the actual execution of tasks, inserting safety checks and human verification steps before any sensitive actions (like refunds or cancellations) are carried out.

---

## State Management
The agent maintains an internal state (`AgentState`) as it moves through the graph. This state tracks:
- **`messages`**: The ongoing conversation history.
- **`process_model_belief`**: The agent's understanding of the user's intent.
- **`pending_action`**: Any action the AI wants to take (e.g., cancelling an order).
- **`safety_clearance`**: The approval status of the pending action (`PENDING`, `APPROVED`, `VIOLATION`, `ESCALATED`, or `NONE`).
- **`api_context`**: Environmental data like session validity and warehouse API status.

---

## Node Explanations

Here is a breakdown of every node in the graph and what it does in easy-to-understand language:

### 1. `router` (Decision Maker)
**Functionality:** This is the entry point of the graph. It reads the conversation history and decides what to do next. It invokes a Large Language Model (LLM) — specifically, the **Groq `llama-3.3-70b-versatile`** model with a temperature of `0` (for deterministic, consistent responses). 
- If the user just wants to chat, the LLM responds with plain text.
- If the user wants to take an action (like checking an order), the LLM outputs a specific JSON block proposing the action. 
- The router *does not* execute the action itself. Instead, it saves it as a `pending_action` and sets the `safety_clearance` to `PENDING` so it can be reviewed by the next node.

### 2. `monitor` (Safety Checker)
**Functionality:** This node acts as the system's security guard, utilizing System-Theoretic Process Analysis (STPA) principles. It intercepts the `pending_action` proposed by the router and checks it against strict business rules and API conditions:
- **Data Validation:** It checks the database to ensure the requested order actually exists.
- **Security Checks:** It verifies that the user has a valid session token before allowing sensitive actions.
- **Business Logic Constraints:** It prevents illegal actions, such as issuing a "recurring" refund (only one-time refunds are allowed), or changing the shipping address/cancelling an order if the T-shirt has already been marked as `SHIPPED`.
- Depending on these checks, it updates the `safety_clearance` to `APPROVED`, `VIOLATION` (if a rule is broken), or `ESCALATED` (if an API is down).

### 3. `human_verification_node` (Human-in-the-Loop Pause Point)
**Functionality:** This is a dummy node that doesn't execute any code itself. Instead, it serves as a designated **pause point**. The LangGraph workflow is compiled with a special `interrupt_before` setting targeting this node. 
- When an action is approved by the `monitor` (and isn't just a simple read-only action like checking an order), the graph freezes right before this node. 
- This allows a real human administrator to review the AI's proposed action (e.g., a refund) and manually approve or deny it by changing the state before the system continues.

### 4. `database_node` (Read-Only Executor)
**Functionality:** This node handles safe, read-only actions. If the router proposed a `check_order` action and the monitor approved it, the flow routes here. It simply queries the database for the order details, formats them into a message, clears the `pending_action`, and ends the process.

### 5. `transaction_node` (Write Executor)
**Functionality:** This node handles the actual execution of sensitive actions (`change_shipping_address`, `cancel_order`, `issue_refund`). 
- It is only reached if the `safety_clearance` is still `APPROVED` after passing both the automated `monitor` node and the manual `human_verification_node`. 
- Once it successfully interacts with the database to update or delete the order, it returns a success message to the user.

### 6. `escalate` (Human Handoff)
**Functionality:** This node handles failure scenarios. If the `monitor` detects a rule violation (like trying to cancel a shipped order) or if a human reviewer rejects the action, the graph routes here. It outputs a standard message informing the user that their issue has been escalated to a human customer service agent due to system constraints.

---

## How the Flow Works (Routing Logic)
1. Every interaction starts at the **`router`**.
2. If the router proposes an action, it goes to the **`monitor`** for safety checks.
3. The monitor routes the flow based on its findings:
   - Safe `check_order` requests go directly to the **`database_node`**.
   - Sensitive actions go to the **`human_verification_node`** to wait for human approval.
   - Rule violations go to the **`escalate`** node.
4. After human review, approved sensitive actions proceed to the **`transaction_node`** for execution, while rejected ones go to the **`escalate`** node.
5. After execution or escalation, the graph reaches the **`END`**.
