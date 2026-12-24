"""Live monitor-pass runner. Exercises the REAL ChatbotManager path.
With a valid key this runs a full comprehensive risk pass over the 3 shipments.
With a placeholder key it stops at the first real model call (auth 401),
after proving how far the non-LLM path gets."""
import asyncio, os, sys, sqlite3, traceback
from dotenv import load_dotenv
load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DB = os.getenv("DB_PATH", "keel.db")

def snapshot():
    c = sqlite3.connect(DB)
    d = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
         for t in ["monitor_run","finding_history","reasoning_trace","correlation_group"]}
    latest = c.execute("SELECT id,status,started_at,finished_at,shipments_checked,items_promoted FROM monitor_run ORDER BY id DESC LIMIT 1").fetchone()
    c.close(); return d, latest

async def main():
    from managers.chatbot_manager import ChatbotManager
    from config.settings import get_database_connection_string, get_model_deployment_name
    print("model:", get_model_deployment_name())
    print("key prefix:", (os.getenv("ANTHROPIC_API_KEY") or "NONE")[:18])
    before, before_run = snapshot()
    print("DB before:", before, "| latest run:", before_run)

    cm = ChatbotManager(get_database_connection_string())
    print("ChatbotManager constructed OK")
    try:
        resp = await cm.process_message("live-session-1",
            "Please run a comprehensive risk analysis across all shipments and escalate anything material.")
        print("=== process_message returned ===")
        print("status:", resp.get("status"))
        print("response head:", (resp.get("response") or resp.get("error") or "")[:500])
    except Exception as e:
        print("=== process_message RAISED ===", type(e).__name__)
        traceback.print_exc()
    finally:
        after, after_run = snapshot()
        print("DB after:", after, "| latest run:", after_run)

asyncio.run(main())
