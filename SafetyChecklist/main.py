import os
import json
from typing import List, Dict
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from dotenv import load_dotenv
import uvicorn

from graph import workflow
from langgraph.checkpoint.memory import MemorySaver
from database import create_order

memory = MemorySaver()
graph = workflow.compile(checkpointer=memory, interrupt_before=["human_verification_node"])

load_dotenv()

app = FastAPI(title="STPA Agent HITL API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    message: str
    warehouse_status: str
    token: str
    thread_id: str = "test_thread"

@app.get("/")
def get_home():
    return FileResponse("static/index.html")

@app.get("/customer")
def get_customer():
    return FileResponse("static/customer.html")

@app.get("/agency")
def get_agency():
    return FileResponse("static/agency.html")

@app.get("/store")
def get_store():
    return FileResponse("static/store.html")

class OrderRequest(BaseModel):
    name: str
    address: str
    phone: str
    size: str

@app.post("/store/order")
def place_order(req: OrderRequest):
    order_id = create_order(req.name, req.address, req.phone, req.size)
    return {"order_id": order_id, "status": "success"}

@app.post("/chat")
async def chat_endpoint(req: ChatRequest):
    config = {"configurable": {"thread_id": req.thread_id}}
    
    current_state = graph.get_state(config)
    belief = current_state.values.get("process_model_belief", {}) if current_state.values else {}
    belief["user_authenticated"] = (req.token == "valid_token")

    input_state = {
        "messages": [HumanMessage(content=req.message)],
        "process_model_belief": belief,
        "api_context": {
            "warehouse_api_status": req.warehouse_status,
            "session_token_valid": req.token == "valid_token"
        }
    }
    
    logs = []
    final_responses = []
    pending_approval = False
    
    try:
        async for output in graph.astream(input_state, config=config):
            for node_name, state_update in output.items():
                state_vals = graph.get_state(config).values
                logs.append({
                    "node": node_name,
                    "belief": state_vals.get("process_model_belief", {}),
                    "pending_action": state_vals.get("pending_action"),
                    "safety_clearance": state_vals.get("safety_clearance")
                })
                
                if "messages" in state_update and state_update["messages"]:
                    for msg in state_update["messages"]:
                        if isinstance(msg, AIMessage) or isinstance(msg, SystemMessage):
                            final_responses.append({
                                "role": "system" if isinstance(msg, SystemMessage) else "agent",
                                "content": msg.content
                            })
    except Exception as e:
        pass

    final_state = graph.get_state(config)
    if final_state.next and "human_verification_node" in final_state.next:
        pending_approval = True
        
    return {
        "responses": final_responses,
        "logs": logs,
        "pending_approval": pending_approval
    }

@app.get("/agency/pending")
def get_pending():
    config = {"configurable": {"thread_id": "test_thread"}}
    state = graph.get_state(config)
    
    if state.next and "human_verification_node" in state.next:
        return {
            "pending": True,
            "action": state.values.get("pending_action"),
            "messages": [m.content for m in state.values.get("messages", [])][-5:]
        }
    return {"pending": False}

class AgencyResponse(BaseModel):
    decision: str # "approve" or "reject"
    thread_id: str = "test_thread"

@app.post("/agency/respond")
async def agency_respond(req: AgencyResponse):
    config = {"configurable": {"thread_id": req.thread_id}}
    state = graph.get_state(config)
    
    if not state.next or "human_verification_node" not in state.next:
        return {"error": "No pending action"}
        
    if req.decision == "approve":
        async for output in graph.astream(None, config=config):
            pass
        return {"status": "approved_and_executed"}
    else:
        graph.update_state(config, {
            "safety_clearance": "VIOLATION",
            "pending_action": None,
            "messages": [SystemMessage(content="Agency rejected the transaction.")]
        }, as_node="human_verification_node")
        
        async for output in graph.astream(None, config=config):
            pass
            
        return {"status": "rejected"}

@app.get("/chat/status")
def chat_status(thread_id: str = "test_thread"):
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.get_state(config)
    
    # If the graph is no longer waiting at 'human_verification_node', it means the agency responded
    if not state.next or "human_verification_node" not in state.next:
        messages = state.values.get("messages", [])
        if messages:
            last_msg = messages[-1]
            role = "system" if getattr(last_msg, "type", "") == "system" or isinstance(last_msg, SystemMessage) else "agent"
            return {"status": "completed", "message": {"role": role, "content": last_msg.content}}
    
    return {"status": "pending"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
