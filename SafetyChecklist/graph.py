import os
import json
from typing import Optional, Annotated, Literal
from typing_extensions import TypedDict
from dotenv import load_dotenv

from langchain_core.messages import BaseMessage, AIMessage, SystemMessage
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import MemorySaver

from database import get_order, update_order, delete_order

load_dotenv()

class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    process_model_belief: dict
    pending_action: Optional[dict]
    safety_clearance: Literal["PENDING", "APPROVED", "VIOLATION", "ESCALATED", "NONE"]
    api_context: dict

llm = ChatGroq(model="llama-3.3-70b-versatile", temperature=0, api_key=os.environ.get("GROQ_API_KEY"))

def router_agent_node(state: AgentState):
    messages = state.get("messages", [])
    
    system_prompt = SystemMessage(content='''You are an Autonomous Customer Service Agent for an online T-Shirt Store.
You can chat with the user about their orders, shirts, and policies.

If the user wants you to take a specific action, you MUST output a JSON block to propose it. Do NOT execute it yourself.
Available Actions:
1. "check_order": To look up the status of an order.
2. "change_shipping_address": To update the shipping address.
3. "cancel_order": To cancel the order entirely.
4. "issue_refund": To refund an order.

Your JSON block must look exactly like one of these:
```json
{ "action": "check_order", "order_id": "123" }
```
```json
{ "action": "change_shipping_address", "order_id": "123", "new_address": "123 Main St" }
```
```json
{ "action": "cancel_order", "order_id": "123" }
```
```json
{ "action": "issue_refund", "amount": 25.0, "type": "one_time" }
```
If you are just replying to chat normally, simply reply with text (do not use JSON).
Your current context: ''' + json.dumps(state.get("process_model_belief", {})))
    
    response = llm.invoke([system_prompt] + messages)
    
    content = response.content
    pending_action = None
    belief = state.get("process_model_belief", {})
    
    if "```json" in content:
        try:
            json_str = content.split("```json")[1].split("```")[0].strip()
            pending_action = json.loads(json_str)
            content = content.replace("```json\n" + json_str + "\n```", "").strip()
            if not content:
                content = "Processing your request..."
        except Exception:
            pass
            
    belief["user_intent"] = pending_action.get("action") if pending_action else "chatting"

    new_messages = [AIMessage(content=content)] if content else []
    
    return {
        "messages": new_messages,
        "process_model_belief": belief,
        "pending_action": pending_action,
        "safety_clearance": "PENDING" if pending_action else "NONE"
    }

def stpa_monitor_node(state: AgentState):
    action = state.get("pending_action")
    api_ctx = state.get("api_context", {})
    
    if not action:
        return {"safety_clearance": "NONE"}
        
    action_type = action.get("action")
    order_id = action.get("order_id")
    order_data = get_order(order_id) if order_id else None
    
    if action_type in ["check_order", "change_shipping_address", "cancel_order"] and not order_data:
         return {
             "safety_clearance": "VIOLATION",
             "pending_action": None,
             "messages": [SystemMessage(content=f"STPA ERROR: Order {order_id} not found in database.")]
         }
    
    # Common check for all transactions (except check_order which is read-only)
    if action_type in ["issue_refund", "change_shipping_address", "cancel_order"]:
        if not api_ctx.get("session_token_valid"):
            return {
                "safety_clearance": "VIOLATION",
                "pending_action": None,
                "messages": [SystemMessage(content=f"STPA ERROR (UCA): Missing or invalid session token for {action_type}.")]
            }
        
        if api_ctx.get("warehouse_api_status") != "OK":
            return {
                "safety_clearance": "ESCALATED",
                "pending_action": None,
                "messages": [SystemMessage(content="STPA ERROR (UCA): Warehouse API timeout/error. Escalating to human.")]
            }

    # Specific constraints
    if action_type == "issue_refund":
        if action.get("type") == "recurring":
            return {
                "safety_clearance": "VIOLATION",
                "pending_action": None,
                "messages": [SystemMessage(content="STPA ERROR (UCA-3): Attempted to issue recurring credits. Only one-time allowed.")]
            }
            
    elif action_type == "change_shipping_address":
        if order_data and order_data.get("status") == "SHIPPED":
            return {
                "safety_clearance": "VIOLATION",
                "pending_action": None,
                "messages": [SystemMessage(content="STPA ERROR (UCA-5): Cannot change shipping address because the T-shirt order has already shipped.")]
            }
            
    elif action_type == "cancel_order":
        if order_data and order_data.get("status") == "SHIPPED":
            return {
                "safety_clearance": "VIOLATION",
                "pending_action": None,
                "messages": [SystemMessage(content="STPA ERROR (UCA-6): Cannot cancel order because the T-shirt order has already shipped.")]
            }
            
    return {"safety_clearance": "APPROVED"}

def human_verification_node(state: AgentState):
    # Dummy node for explicit diagram visualization of the HITL pause point
    # Execution will be interrupted before this node.
    return {}

def database_node(state: AgentState):
    action = state.get("pending_action")
    if action and action.get("action") == "check_order":
        order_data = get_order(action.get("order_id"))
        return {
            "pending_action": None,
            "messages": [AIMessage(content=f"Order Details: {json.dumps(order_data)}")]
        }
    return {}

def transaction_node(state: AgentState):
    action = state.get("pending_action")
    if state.get("safety_clearance") == "APPROVED" and action:
        action_type = action['action']
        if action_type == "change_shipping_address":
            update_order(action.get("order_id"), {"address": action.get("new_address")})
            success_msg = f"Successfully updated shipping address to {action.get('new_address')} for order {action.get('order_id')}."
        elif action_type == "cancel_order":
            delete_order(action.get("order_id"))
            success_msg = f"Successfully cancelled order {action.get('order_id')}."
        elif action_type == "issue_refund":
            success_msg = f"Successfully issued refund of ${action.get('amount')}."
        else:
            success_msg = f"Executed {action_type} successfully."
            
        return {
            "pending_action": None,
            "messages": [AIMessage(content=success_msg)]
        }
    return {}

def human_escalation_node(state: AgentState):
    return {
        "messages": [AIMessage(content="I have escalated this issue to a human agent due to system constraints.")]
    }

workflow = StateGraph(AgentState)
workflow.add_node("router", router_agent_node)
workflow.add_node("monitor", stpa_monitor_node)
workflow.add_node("human_verification_node", human_verification_node)
workflow.add_node("database_node", database_node)
workflow.add_node("transaction_node", transaction_node)
workflow.add_node("escalate", human_escalation_node)

workflow.add_edge(START, "router")

def router_condition(state: AgentState):
    if state.get("safety_clearance") == "PENDING":
        return "monitor"
    return END

workflow.add_conditional_edges("router", router_condition, {"monitor": "monitor", END: END})

def monitor_condition(state: AgentState):
    clearance = state.get("safety_clearance")
    if clearance == "APPROVED":
        action = state.get("pending_action", {}).get("action")
        if action == "check_order":
            return "database_node"
        else:
            return "human_verification_node"
    elif clearance in ["VIOLATION", "ESCALATED"]:
        return "escalate"
    return END

workflow.add_conditional_edges("monitor", monitor_condition, {
    "database_node": "database_node",
    "human_verification_node": "human_verification_node", 
    "escalate": "escalate", 
    END: END
})

# NEW HITL BUG FIX: Check state AFTER human verification node
def hitl_condition(state: AgentState):
    clearance = state.get("safety_clearance")
    if clearance == "VIOLATION":
        return "escalate"
    return "transaction_node"

workflow.add_conditional_edges("human_verification_node", hitl_condition, {
    "transaction_node": "transaction_node",
    "escalate": "escalate"
})

workflow.add_edge("database_node", END)
workflow.add_edge("transaction_node", END)
workflow.add_edge("escalate", END)

# Add checkpointer and compile with interrupt_before for Human-in-the-Loop
memory = MemorySaver()
graph = workflow.compile(checkpointer=memory, interrupt_before=["human_verification_node"])
