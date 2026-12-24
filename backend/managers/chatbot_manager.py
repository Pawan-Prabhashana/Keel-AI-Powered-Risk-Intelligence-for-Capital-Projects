"""Chatbot manager for equipment schedule agent."""

import uuid
import asyncio
import json
import re
import os
import time
import traceback
from datetime import datetime
from dotenv import load_dotenv
from typing import Dict, List, Any, Optional, Set

from types import SimpleNamespace
from semantic_kernel.agents import AgentGroupChat
from semantic_kernel.contents.chat_message_content import ChatMessageContent
from semantic_kernel.contents.utils.author_role import AuthorRole

from config.settings import get_model_deployment_name
from plugins.web_search_plugin import WebSearchPlugin
from agents.agent_definitions import (
    SCHEDULER_AGENT, get_scheduler_agent_instructions,
    REPORTING_AGENT, get_reporting_agent_instructions,
    ASSISTANT_AGENT, get_assistant_agent_instructions,
    POLITICAL_RISK_AGENT, get_political_risk_agent_instructions,
    TARIFF_RISK_AGENT, get_tariff_risk_agent_instructions,
    LOGISTICS_RISK_AGENT, get_logistics_risk_agent_instructions
)
from agents.agent_strategies import (
    ChatbotSelectionStrategy, ChatbotTerminationStrategy,
    ParallelRiskAnalysisStrategy, RateLimitedExecutor
)
from agents.agent_manager import create_or_reuse_agent
from plugins.schedule_plugin import EquipmentSchedulePlugin
from plugins.risk_plugin import RiskCalculationPlugin
from plugins.logging_plugin import LoggingPlugin
from plugins.report_file_plugin import ReportFilePlugin
from plugins.political_risk_json_plugin import PoliticalRiskJsonPlugin
from plugins.citation_handler_plugin import CitationLoggerPlugin
from plugins.memory_plugin import MemoryPlugin
from services.memory_service import MemoryService
from services.finding_extractor import extract_findings
from services.reasoning_recorder import ReasoningRecorder, TRIAGE
from utils import db as _db

# Load environment variables from .env file
load_dotenv()

class ChatbotManager:
    """Manages the interactive chatbot for user queries."""
    
    # In ChatbotManager.__init__:
    def __init__(self, connection_string):
        """Initialize the chatbot manager.
        
        Args:
            connection_string: The database connection string.
        """
        self.connection_string = connection_string
        
        # Initialize plugins with proper error handling
        try:
            self.schedule_plugin = EquipmentSchedulePlugin(connection_string)
        except Exception as e:
            print(f"Error initializing schedule plugin: {e}")
            self.schedule_plugin = None
            
        try:
            self.risk_plugin = RiskCalculationPlugin()
        except Exception as e:
            print(f"Error initializing risk plugin: {e}")
            self.risk_plugin = None
            
        try:
            self.logging_plugin = LoggingPlugin(connection_string)
        except Exception as e:
            print(f"Error initializing logging plugin: {e}")
            self.logging_plugin = None
            
        try:
            self.report_file_plugin = ReportFilePlugin(connection_string)
        except Exception as e:
            print(f"Error initializing report file plugin: {e}")
            self.report_file_plugin = None
            
        try:
            self.political_risk_json_plugin = PoliticalRiskJsonPlugin(connection_string)
        except Exception as e:
            print(f"Error initializing political risk JSON plugin: {e}")
            self.political_risk_json_plugin = None
        
        # Session management
        self.chat_sessions = {}
        self._session_lock = asyncio.Lock()
        self._processing_locks = {}
        self._session_tasks = {}

        # One lock per AgentGroupChat: SK guards a chat with a single activity
        # flag, so every turn on a given chat has to be serialised.
        self._chat_locks = {}
        
        # Rate limiting
        self.rate_limiter = RateLimitedExecutor(max_concurrent=2, requests_per_minute=20)
        
        # Shared web search plugin, attached to the political/tariff/logistics risk agents.
        try:
            self.web_search_plugin = WebSearchPlugin()
        except Exception as e:
            print(f"Error initializing web search plugin: {e}")
            self.web_search_plugin = None

        # Agent memory: this manager owns the monitor_run lifecycle for a pass.
        try:
            self.memory = MemoryService(connection_string)
        except Exception as e:
            print(f"Error initializing memory service: {e}")
            self.memory = None

        # A pass that died mid-flight (or a killed process) leaves its run row
        # open, which makes every later "is a pass running?" read wrong.
        self._close_dangling_runs()

        # Read-side of memory, attached to the risk agents so they can pull
        # a shipment's history mid-reasoning.
        try:
            self.memory_plugin = MemoryPlugin(connection_string)
        except Exception as e:
            print(f"Error initializing memory plugin: {e}")
            self.memory_plugin = None
    
    def __del__(self):
        """Best-effort cleanup on garbage collection.

        Async session teardown cannot run reliably from a destructor (the loop
        may be running, closed, or gone during interpreter shutdown), so this
        only attempts it when an idle loop is available, and never raises.
        """
        try:
            if getattr(self, "chat_sessions", None):
                try:
                    loop = asyncio.get_event_loop_policy().get_event_loop()
                except Exception:
                    loop = None
                # cleanup_all_sessions() is the real method; the old code
                # called a non-existent cleanup_sessions() and threw on every GC.
                if loop is not None and not loop.is_running() and not loop.is_closed():
                    loop.run_until_complete(self.cleanup_all_sessions())

            # Cancel any tracked tasks
            for tasks in getattr(self, "_session_tasks", {}).values():
                for task in tasks:
                    if not task.done():
                        task.cancel()
        except Exception as e:
            print(f"Error in destructor: {e}")

    async def cleanup_all_sessions(self):
        """Cleanup all sessions."""
        session_ids = list(self.chat_sessions.keys())
        for session_id in session_ids:
            await self.close_session(session_id)
    
    # ---- Group-chat turn safety -------------------------------------------
    # AgentChat guards a whole chat object with one _is_active flag (see
    # semantic_kernel/agents/group_chat/agent_chat.py). add_chat_message,
    # invoke_agent and reset each take that flag on entry and release it in a
    # finally. Two consequences drive the helpers below:
    #   1. Two coroutines cannot touch one chat at the same time - the second
    #      raises "Unable to proceed while another agent is active."
    #   2. Abandoning an invoke() generator mid-iteration (returning out of the
    #      async for) never runs its finally deterministically, so the flag
    #      stays set and every later call on that chat raises the same error.
    # Every chat operation therefore goes through these helpers: one lock per
    # chat, and a guaranteed generator close.

    def _chat_lock(self, chat):
        """Returns the lock that serialises every operation on one chat."""
        key = id(chat)
        lock = self._chat_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._chat_locks[key] = lock
        return lock

    @staticmethod
    def _resolve_agent(chat, agent_name):
        """Finds a registered agent on a chat by name."""
        for agent in getattr(chat, "agents", None) or []:
            if getattr(agent, "name", None) == agent_name:
                return agent
        return None

    def _release_chat_activity(self, chat):
        """Clears the activity flag if a previous turn left it set.

        The turn helpers call this while holding the chat's lock, so there is no
        legitimate holder whose flag could be stolen; it only ever clears one
        stranded by a path that did not release its own.
        """
        try:
            if getattr(chat, "is_active", False):
                chat.clear_activity_signal()
                print("Released a stale chat activity flag")
        except Exception as e:
            print(f"Error releasing chat activity flag: {e}")

    @staticmethod
    async def _close_agent_stream(stream):
        """Closes an invoke() generator so AgentChat runs its release finally."""
        try:
            await stream.aclose()
        except Exception as e:
            print(f"Error closing agent stream: {e}")

    @staticmethod
    def _scrub_text(text):
        """Strips trailing whitespace from a prompt string bound for the model."""
        return text.rstrip() if isinstance(text, str) else text

    @staticmethod
    def _scrub_message(message):
        """Strips trailing whitespace from every text part of a message.

        Anthropic rejects a request whose final assistant message ends with
        whitespace, so no content may reach the model un-stripped. The item
        text is edited directly because ChatMessageContent.content ignores an
        assignment of "".
        """
        for item in getattr(message, "items", None) or []:
            text = getattr(item, "text", None)
            if isinstance(text, str) and text != text.rstrip():
                item.text = text.rstrip()
        return message

    def _scrub_chat_history(self, chat):
        """Strips trailing whitespace from a chat's history before it is sent.

        Agent replies arrive with whatever whitespace the model emitted, and
        history is replayed on every later turn, so one un-stripped reply
        breaks every subsequent request. Trailing messages left with no text
        at all are dropped: an empty assistant turn carries no information and
        Anthropic rejects it as a prefill.
        """
        history = getattr(chat, "history", None)
        messages = getattr(history, "messages", None)
        if not messages:
            return

        for message in messages:
            self._scrub_message(message)

        while messages:
            last = messages[-1]
            if last.role != AuthorRole.ASSISTANT or (last.content or "").strip():
                break
            print("Dropping an empty trailing assistant message from history")
            messages.pop()

    def _make_message(self, content, role=AuthorRole.ASSISTANT, name=None):
        """Builds a chat message with model-safe content."""
        message = ChatMessageContent(role=role, name=name, content=content)
        return self._scrub_message(message)

    async def _add_chat_message_safe(self, chat, message):
        """Adds one message to a chat, serialised against every other turn.

        Replaces bare chat.add_chat_message() calls, which raced with in-flight
        agent turns and were the direct source of the active-agent crash.
        """
        self._scrub_message(message)
        async with self._chat_lock(chat):
            self._release_chat_activity(chat)
            self._scrub_chat_history(chat)
            await chat.add_chat_message(message)

    async def _invoke_agent_turn(self, chat, agent_name, timeout=420,
                                 cancellation_token=None, on_message=None):
        """Runs exactly one named agent to completion and returns its message.

        Drives chat.invoke(agent=...) - a single agent turn - instead of the
        bare chat.invoke() selection loop, so a pass keeps its intended order
        and cannot be handed a different agent than the caller asked for. The
        single-agent path in AgentGroupChat also skips the is_complete check,
        so a finished chat no longer raises "Chat is already complete".

        Args:
            chat: The chat to invoke on.
            agent_name: Which registered agent takes this turn.
            timeout: Seconds to allow the turn.
            cancellation_token: Future that aborts the turn when resolved.
            on_message: Optional async hook called with each message from the
                agent. Return False to keep waiting (used to skip the interim
                "still working" replies), True to accept it as the result.

        Returns:
            The agent's message, or None if it never produced one.
        """
        agent = self._resolve_agent(chat, agent_name)
        if agent is None:
            print(f"Cannot invoke {agent_name}: not registered on this chat")
            return None

        result = None

        async with self._chat_lock(chat):
            self._release_chat_activity(chat)
            self._scrub_chat_history(chat)

            stream = chat.invoke(agent=agent)
            try:
                # asyncio.timeout raises inside this coroutine rather than
                # cancelling a wrapper task, so the finally below still runs
                # in the same task and the chat is always released.
                async with asyncio.timeout(timeout):
                    async for response in stream:
                        if cancellation_token is not None and cancellation_token.done():
                            print(f"{agent_name} turn cancelled via token")
                            break

                        if not response or getattr(response, "name", None) != agent_name:
                            continue

                        self._scrub_message(response)

                        if on_message is not None and not await on_message(response):
                            continue

                        result = response
                        break
            except (asyncio.TimeoutError, TimeoutError):
                print(f"{agent_name} did not respond within {timeout} seconds")
            except Exception as e:
                print(f"Error invoking {agent_name}: {e}")
                traceback.print_exc()
            finally:
                await self._close_agent_stream(stream)
                self._release_chat_activity(chat)

        return result

    async def _run_agent_turn_rate_limited(self, chat, agent_name, timeout=420,
                                           cancellation_token=None, on_message=None):
        """One agent turn, paced by the shared rate limiter."""
        return await self.rate_limiter.execute_with_limit(
            self._invoke_agent_turn,
            chat,
            agent_name,
            timeout=timeout,
            cancellation_token=cancellation_token,
            on_message=on_message
        )

    async def _invoke_agent_directly(self, agent, prompt, timeout=420):
        """Runs one agent outside any group chat and returns its reply text.

        Agent.invoke() is an async generator - it is defined with `async def`
        and `yield`, so calling it returns a generator immediately rather than
        a coroutine. Every direct-invocation fallback in this file used to
        `await` that call, which raises "object async_generator can't be used
        in an 'await' expression" and meant these fallbacks never produced a
        report. Fixed the same way as _invoke_agent_turn: iterate with
        `async for`, keep the last message, and always close the generator.

        Returns:
            str: The agent's reply text, or None on timeout/no response.
        """
        text = None
        stream = agent.invoke(self._scrub_text(prompt))
        try:
            async with asyncio.timeout(timeout):
                async for item in stream:
                    # Agent.invoke() yields AgentResponseItem[ChatMessageContent]
                    # in current SK; tolerate a bare message too in case that
                    # shape changes upstream.
                    message = getattr(item, "message", item)
                    content = getattr(message, "content", None)
                    if content:
                        text = content
        except (asyncio.TimeoutError, TimeoutError):
            print(f"Direct invocation of {getattr(agent, 'name', 'agent')} timed out after {timeout} seconds")
        except Exception as e:
            print(f"Error during direct invocation of {getattr(agent, 'name', 'agent')}: {e}")
            traceback.print_exc()
        finally:
            await self._close_agent_stream(stream)

        return text

    def _latest_agent_event_output(self, conversation_id, agent_name, action=None):
        """Reads an agent's most recent logged output for one conversation.

        Args:
            conversation_id: The conversation to look up.
            agent_name: The agent whose output to read.
            action: Optional exact action filter (e.g. "Political Risk JSON Data").

        Returns:
            str: The agent_output text, or None if nothing is logged yet.

        Every direct-invocation fallback used pyodbc.connect() with a
        SQL-Server-style "TOP 1" query against what is actually a SQLite
        file path, which is why it failed with "near '1': syntax error" -
        SQLite has no TOP clause. This uses the same SQLite connection
        factory (utils.db) and LIMIT syntax the rest of the app already
        reads dim_agent_event_log through.
        """
        try:
            conn = _db.connect(self.connection_string)
            try:
                cursor = conn.cursor()
                query = """
                    SELECT agent_output
                    FROM dim_agent_event_log
                    WHERE conversation_id = ?
                      AND agent_name = ?
                """
                params = [conversation_id, agent_name]
                if action:
                    query += " AND action = ?"
                    params.append(action)
                query += " ORDER BY event_time DESC LIMIT 1"

                cursor.execute(query, params)
                row = cursor.fetchone()
                cursor.close()
                return row["agent_output"] if row and row["agent_output"] else None
            finally:
                conn.close()
        except Exception as e:
            print(f"Error retrieving {agent_name} output for conversation {conversation_id}: {e}")
            return None

    # Improve reset_chat_activity in chatbot_manager.py:
    async def reset_chat_activity(self, chat):
        """Reset a chat's activity state to allow it to be used again."""
        print("Resetting chat activity...")
        
        try:
            # The real AgentChat/AgentGroupChat state, as opposed to the
            # private names below which do not exist on every SK version.
            self._release_chat_activity(chat)
            if getattr(chat, "is_complete", False):
                chat.is_complete = False
                print("Reset is_complete to False")

            # Reset internal state variables
            if hasattr(chat, '_current_agent'):
                chat._current_agent = None
                print("Reset _current_agent")
                
            if hasattr(chat, '_current_chat_task'):
                # Cancel the task if it's running
                if chat._current_chat_task and not chat._current_chat_task.done():
                    try:
                        chat._current_chat_task.cancel()
                        print("Cancelled _current_chat_task")
                    except Exception as e:
                        print(f"Error cancelling chat task: {e}")
                chat._current_chat_task = None
                
            if hasattr(chat, '_current_chat_complete'):
                chat._current_chat_complete = False
                print("Reset _current_chat_complete to False")
            
            # Reset _is_active flag if it exists
            if hasattr(chat, '_is_active'):
                chat._is_active = False
                print("Reset _is_active to False")
            
            # Reset turn counter
            if hasattr(chat, '_current_turn'):
                chat._current_turn = 0
                print("Reset _current_turn to 0")
                
            # CRITICAL: Reset termination strategy state
            if hasattr(chat, 'termination_strategy'):
                if hasattr(chat.termination_strategy, 'reset') and callable(chat.termination_strategy.reset):
                    try:
                        chat.termination_strategy.reset()
                        print("Called termination_strategy.reset()")
                    except Exception as e:
                        print(f"Error resetting termination strategy: {e}")
                else:
                    # Manual reset of termination strategy state
                    if hasattr(chat.termination_strategy, '_already_terminated'):
                        chat.termination_strategy._already_terminated = False
                        print("Reset _already_terminated to False")
                        
                    if hasattr(chat.termination_strategy, '_start_time'):
                        chat.termination_strategy._start_time = time.time()
                        print("Reset _start_time")
                        
                    if hasattr(chat.termination_strategy, '_agent_start_times'):
                        chat.termination_strategy._agent_start_times = {}
                        print("Reset _agent_start_times")
                        
                    if hasattr(chat.termination_strategy, '_termination_count'):
                        chat.termination_strategy._termination_count = 0
                        print("Reset _termination_count to 0")
            
            # Make sure the event loop has a chance to process other tasks
            await asyncio.sleep(0)
                    
            print("Chat activity state has been fully reset")
            return True
        except Exception as e:
            print(f"Error resetting chat activity: {e}")
            import traceback
            traceback.print_exc()
            return False

    async def initialize_session(self, session_id):
        """Initialize or reuse a chat session.
        
        Args:
            session_id: The session ID to initialize
            
        Returns:
            dict: The initialized session
        """
        # First check if session exists without locking for efficiency
        if session_id in self.chat_sessions:
            session = self.chat_sessions[session_id]
            if not session.get("initializing", False) and "chat" in session:
                print(f"Reusing existing chat session: {session_id}")
                # Update last activity time
                async with self._session_lock:
                    session["last_activity"] = datetime.now()
                return session
        
        # Now acquire the lock for initialization
        async with self._session_lock:
            # Double-check after acquiring the lock
            if session_id in self.chat_sessions:
                session = self.chat_sessions[session_id]
                if not session.get("initializing", False) and "chat" in session:
                    session["last_activity"] = datetime.now()
                    return session
                elif session.get("initializing", False):
                    # If it's already initializing, wait a moment and let the other thread complete
                    print(f"Session {session_id} is already being initialized, waiting...")
            
            # Now we can start initialization
            print(f"Creating new chat session: {session_id}")
            
            # Generate a conversation ID that will be used for this entire session
            conversation_id = str(uuid.uuid4())
            
            # Mark this session as "initializing" to prevent race conditions
            self.chat_sessions[session_id] = {
                "initializing": True, 
                "last_activity": datetime.now(),
                "conversation_id": conversation_id,
                "cancellation_token": asyncio.Future()  # Add cancellation token
            }
        
        # After this point, we can release the lock as the session is marked as initializing
        try:
            # Model settings
            ai_agent_settings = SimpleNamespace(
                model_deployment_name=get_model_deployment_name()
            )
            client = None

            # Create session with all agents
            session = await self._create_agents_for_session(
                client,
                ai_agent_settings,
                session_id,
                conversation_id
            )
            
            # Update the chat session with the full data
            async with self._session_lock:
                # Check if session still exists (might have been cleaned up during initialization)
                if session_id in self.chat_sessions:
                    self.chat_sessions[session_id].update(session)
                    # Return the fully initialized session
                    return self.chat_sessions[session_id]
                else:
                    # Session was cleaned up during initialization
                    await self._cleanup_resources(session)
                    
                    # Recreate the session
                    self.chat_sessions[session_id] = session
                    return self.chat_sessions[session_id]
            
        except Exception as e:
            print(f"Error in initialize_session for {session_id}: {e}")
            import traceback
            traceback.print_exc()
            # Clean up the failed session
            async with self._session_lock:
                if session_id in self.chat_sessions:
                    del self.chat_sessions[session_id]
            raise
    
    async def _create_agents_for_session(self, client, ai_agent_settings, session_id, conversation_id):
        """Create or reuse all agents for a session with added political risk JSON plugin.
        
        Args:
            client: Unused, kept for signature compatibility
            ai_agent_settings: The agent settings
            session_id: The session ID
            conversation_id: The conversation ID
                
        Returns:
            dict: The session data with initialized agents
        """
        # Create separate logging plugins for each agent
        scheduler_logging = LoggingPlugin(self.connection_string)
        reporting_logging = LoggingPlugin(self.connection_string)
        assistant_logging = LoggingPlugin(self.connection_string)
        political_logging = LoggingPlugin(self.connection_string)
        tariff_logging = LoggingPlugin(self.connection_string)
        logistics_logging = LoggingPlugin(self.connection_string)
        
        # Create the political risk JSON plugin
        political_risk_json_plugin = PoliticalRiskJsonPlugin(self.connection_string)
        citation_logger_plugin = CitationLoggerPlugin()
        
        # Create or reuse all agents
        agents = {}

        # Web search plugin for the risk agents
        web_search = [self.web_search_plugin] if self.web_search_plugin else []

        # Memory plugin for the risk agents (read-before-judge)
        memory = [self.memory_plugin] if self.memory_plugin else []

        # Create scheduler agent
        print(f"Creating/retrieving scheduler agent for session {session_id}...")
        agents[SCHEDULER_AGENT] = await create_or_reuse_agent(
            client=client,
            agent_name=SCHEDULER_AGENT,
            model_deployment_name=ai_agent_settings.model_deployment_name,
            instructions=get_scheduler_agent_instructions(),
            plugins=[self.schedule_plugin, self.risk_plugin, scheduler_logging]
        )

        # Create political risk agent with web search and political risk JSON plugin
        print(f"Creating/retrieving political risk agent for session {session_id}...")
        agents[POLITICAL_RISK_AGENT] = await create_or_reuse_agent(
            client=client,
            agent_name=POLITICAL_RISK_AGENT,
            model_deployment_name=ai_agent_settings.model_deployment_name,
            instructions=get_political_risk_agent_instructions(),
            plugins=[political_logging, political_risk_json_plugin, citation_logger_plugin, *web_search, *memory]
        )

        # Create tariff risk agent with web search
        print(f"Creating/retrieving tariff risk agent for session {session_id}...")
        agents[TARIFF_RISK_AGENT] = await create_or_reuse_agent(
            client=client,
            agent_name=TARIFF_RISK_AGENT,
            model_deployment_name=ai_agent_settings.model_deployment_name,
            instructions=get_tariff_risk_agent_instructions(),
            plugins=[tariff_logging, *web_search, *memory]
        )

        # Create logistics risk agent with web search
        print(f"Creating/retrieving logistics risk agent for session {session_id}...")
        agents[LOGISTICS_RISK_AGENT] = await create_or_reuse_agent(
            client=client,
            agent_name=LOGISTICS_RISK_AGENT,
            model_deployment_name=ai_agent_settings.model_deployment_name,
            instructions=get_logistics_risk_agent_instructions(),
            plugins=[logistics_logging, *web_search, *memory]
        )

        # Create reporting agent with report file plugin
        print(f"Creating/retrieving reporting agent for session {session_id}...")
        agents[REPORTING_AGENT] = await create_or_reuse_agent(
            client=client,
            agent_name=REPORTING_AGENT,
            model_deployment_name=ai_agent_settings.model_deployment_name,
            instructions=get_reporting_agent_instructions(),
            plugins=[self.schedule_plugin, reporting_logging, self.report_file_plugin]
        )

        # Create assistant agent
        print(f"Creating/retrieving assistant agent for session {session_id}...")
        agents[ASSISTANT_AGENT] = await create_or_reuse_agent(
            client=client,
            agent_name=ASSISTANT_AGENT,
            model_deployment_name=ai_agent_settings.model_deployment_name,
            instructions=get_assistant_agent_instructions(),
            plugins=[self.schedule_plugin, self.risk_plugin, assistant_logging]
        )
        
        # Get agent IDs and set them in their respective logging plugins
        agent_ids = self._extract_agent_ids(agents)
        self._set_agent_ids_in_plugins(
            agent_ids,
            scheduler_logging,
            political_logging,
            tariff_logging,
            logistics_logging,
            reporting_logging,
            assistant_logging
        )
        
        # Print agent status
        for agent_name, agent in agents.items():
            print(f"{agent_name} agent ready: {agent.name} (ID: {agent_ids.get(agent_name, 'None')})")
        
        # Create chat objects
        chat = AgentGroupChat(
            agents=list(agents.values()),
            termination_strategy=ChatbotTerminationStrategy(),
            selection_strategy=ChatbotSelectionStrategy()
        )
        
        parallel_chat = AgentGroupChat(
            agents=list(agents.values()),
            termination_strategy=ChatbotTerminationStrategy(),
            selection_strategy=ParallelRiskAnalysisStrategy()
        )
        
        print(f"Chat session created successfully: {session_id}")
        
        # Initialize task tracking list
        self._session_tasks[session_id] = []
        
        # Return session data
        return {
            "chat": chat,
            "parallel_chat": parallel_chat,
            "client": None,
            "last_activity": datetime.now(),
            "model_deployment_name": ai_agent_settings.model_deployment_name,
            "agents": agents,
            "agent_ids": agent_ids,
            "conversation_id": conversation_id,
            "initializing": False,  # Mark as fully initialized
            "cancellation_token": asyncio.Future()  # Add cancellation token
        }

    def _extract_agent_ids(self, agents):
        """Extract agent IDs from agent objects.
        
        Args:
            agents: Dictionary of agent objects
            
        Returns:
            dict: Dictionary of agent IDs
        """
        agent_ids = {}
        for agent_name, agent in agents.items():
            if hasattr(agent, 'definition') and hasattr(agent.definition, 'id'):
                agent_ids[agent_name] = agent.definition.id
            else:
                agent_ids[agent_name] = None
        return agent_ids
    
    def _set_agent_ids_in_plugins(self, agent_ids, scheduler_logging, political_logging, 
                                 tariff_logging, logistics_logging, reporting_logging, assistant_logging):
        """Set agent IDs in their respective logging plugins.
        
        Args:
            agent_ids: Dictionary of agent IDs
            scheduler_logging: Scheduler logging plugin
            political_logging: Political risk logging plugin
            tariff_logging: Tariff risk logging plugin
            logistics_logging: Logistics risk logging plugin
            reporting_logging: Reporting logging plugin
            assistant_logging: Assistant logging plugin
        """
        if agent_ids.get(SCHEDULER_AGENT):
            scheduler_logging.set_agent_id(agent_ids[SCHEDULER_AGENT])
        if agent_ids.get(POLITICAL_RISK_AGENT):
            political_logging.set_agent_id(agent_ids[POLITICAL_RISK_AGENT])
        if agent_ids.get(TARIFF_RISK_AGENT):
            tariff_logging.set_agent_id(agent_ids[TARIFF_RISK_AGENT])
        if agent_ids.get(LOGISTICS_RISK_AGENT):
            logistics_logging.set_agent_id(agent_ids[LOGISTICS_RISK_AGENT])
        if agent_ids.get(REPORTING_AGENT):
            reporting_logging.set_agent_id(agent_ids[REPORTING_AGENT])
        if agent_ids.get(ASSISTANT_AGENT):
            assistant_logging.set_agent_id(agent_ids[ASSISTANT_AGENT])
    
    async def _cleanup_resources(self, session):
        """Clean up resources for a session.
        
        Args:
            session: The session to clean up
        """
        # Close the client if it exists
        if "client" in session:
            client = session["client"]
            if hasattr(client, 'close') and callable(client.close):
                try:
                    await client.close()
                except Exception as e:
                    print(f"Error closing client during cleanup: {e}")
        
        # Close the credential if it exists
        if "credential" in session:
            credential = session["credential"]
            if hasattr(credential, 'close') and callable(credential.close):
                try:
                    await credential.close()
                except Exception as e:
                    print(f"Error closing credentials during cleanup: {e}")
    
    async def process_agent_with_rate_limit(self, chat, agent_name, message_content):
        """Process an agent with rate limiting and timeout.
        
        Args:
            chat: The chat object
            agent_name: The name of the agent to process
            message_content: The message content to send to the agent
            
        Returns:
            The agent's response or None if timeout
        """
        async def execute():
            # The handoff content comes from the scheduler, so it is attributed
            # to the scheduler rather than to the agent about to read it.
            await self._add_chat_message_safe(
                chat,
                self._make_message(
                    message_content,
                    role=AuthorRole.ASSISTANT,
                    name=SCHEDULER_AGENT
                )
            )
            return await self._invoke_agent_turn(chat, agent_name, timeout=420)

        # Execute with rate limiting
        return await self.rate_limiter.execute_with_limit(execute)
    
    async def _process_with_timeout(self, chat, latest_responses, timeout_seconds, cancellation_token=None):
        """Process chat invocation with timeout, adding responses to latest_responses dictionary.
        
        Args:
            chat: The chat to process
            latest_responses: Dictionary to store the latest responses from each agent
            timeout_seconds: Timeout in seconds
            cancellation_token: Optional cancellation token
        """
        scheduler_attempts = 0
        max_scheduler_attempts = 2

        # This is the selection-strategy driven path: the group chat picks who
        # speaks next. It still has to hold the chat lock and close its
        # generator, or it strands the activity flag for the next caller.
        async with self._chat_lock(chat):
            self._release_chat_activity(chat)
            self._scrub_chat_history(chat)

            # The selection loop refuses to start on a chat already marked
            # complete (automatic_reset is off), and an earlier single-agent
            # turn can have set that flag.
            if getattr(chat, "is_complete", False):
                print("Clearing is_complete before the group chat loop")
                chat.is_complete = False

            stream = chat.invoke()
            try:
                async with asyncio.timeout(timeout_seconds):
                    async for response in stream:
                        if cancellation_token and cancellation_token.done():
                            print("Processing cancelled via token")
                            break

                        if response is None:
                            continue
                        if not getattr(response, "name", None):
                            continue

                        self._scrub_message(response)
                        agent_name = response.name
                        latest_responses[agent_name] = response

                        # Count scheduler attempts to avoid infinite loops
                        if agent_name == SCHEDULER_AGENT:
                            scheduler_attempts += 1
                            if scheduler_attempts >= max_scheduler_attempts:
                                print(f"Reached maximum scheduler attempts ({max_scheduler_attempts})")

                        # Check if we've got responses from all expected agents
                        if all(agent in latest_responses for agent in [SCHEDULER_AGENT, REPORTING_AGENT]):
                            print("Received responses from all required agents, terminating early")
                            break
            except (asyncio.TimeoutError, TimeoutError):
                print(f"Process timed out after {timeout_seconds} seconds")
            except Exception as e:
                print(f"Error during _process_with_timeout: {e}")
                traceback.print_exc()
            finally:
                await self._close_agent_stream(stream)
                self._release_chat_activity(chat)

    async def generate_report_directly(self, session, risk_agent_name, latest_responses, conversation_id, session_id, original_message):
        """Directly invokes the reporting agent with improved political risk integration.
        
        Args:
            session: The session data
            risk_agent_name: The name of the risk agent
            latest_responses: Dictionary of the latest responses from each agent
            conversation_id: The conversation ID
            session_id: The session ID
            original_message: The original user message
            
        Returns:
            bool: True if report generation was successful
        """
        try:
            print("Attempting direct report generation as fallback")

            # Get the reporting agent from the session
            if REPORTING_AGENT not in session["agents"]:
                print("Reporting agent not found in session")
                return False

            reporting_agent = session["agents"][REPORTING_AGENT]

            # Get content from available agents
            risk_content = ""
            if risk_agent_name in latest_responses:
                risk_content = latest_responses[risk_agent_name].content.replace(f"{risk_agent_name} > ", "")

            scheduler_content = ""
            if SCHEDULER_AGENT in latest_responses:
                scheduler_content = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")

            # Extract schedule data from scheduler content
            schedule_data = self._extract_schedule_data(scheduler_content)

            # Check if there's political risk JSON data available
            political_risk_data = None
            political_risk_table = None
            
            # First, try to extract the political risk table directly from the content
            if risk_agent_name == POLITICAL_RISK_AGENT and risk_content:
                # Extract the political risk table if available
                import re
                table_match = re.search(r'Political Risk Table(.*?)(?=###|$)', risk_content, re.DOTALL)
                if table_match:
                    political_risk_table = table_match.group(1).strip()
                    print(f"Extracted political risk table: {len(political_risk_table)} characters")
            
            # Then try to get structured data from the database
            if risk_agent_name == POLITICAL_RISK_AGENT:
                raw_json = self._latest_agent_event_output(
                    conversation_id, POLITICAL_RISK_AGENT, action="Political Risk JSON Data"
                )
                if raw_json:
                    try:
                        political_risk_data = json.loads(raw_json)
                        print(f"Retrieved political risk JSON data with {len(political_risk_data.get('political_risks', []))} risks")
                    except Exception as json_error:
                        print(f"Error parsing political risk JSON data: {json_error}")
            
            # Prepare additional context for political risk data
            political_risk_context = ""
            
            # Add the table if available
            if political_risk_table:
                political_risk_context += "\n\n### POLITICAL RISK TABLE:\n" + political_risk_table
                
            # Add the structured data if available
            if political_risk_data:
                political_risk_context += "\n\n### STRUCTURED POLITICAL RISK DATA:\n```json\n"
                political_risk_context += json.dumps(political_risk_data, indent=2)
                political_risk_context += "\n```\n\n"
                
            # Add explicit instructions to include the political risk data
            if political_risk_context:
                political_risk_context += "\nIMPORTANT: Include the above political risk data in your report. Make sure to include the full political risk table in the Political Risk Analysis section.\n"

            # Format schedule data if available
            schedule_context = ""
            if schedule_data:
                schedule_context = "\n\n### STRUCTURED SCHEDULE DATA:\n```json\n"
                schedule_context += json.dumps(schedule_data, indent=2)
                schedule_context += "\n```\n\n"

            # Create input for reporting agent
            report_input = f"""
            I need to generate a comprehensive risk report based on the available data.

            SETUP INFORMATION:
            - agent_ref_id: "REPORTING_AGENT"
            - thread_id: "thread_unknown"
            - conversation_id: "{conversation_id}"
            - session_id: "{session_id}"

            DATA SOURCES:
            
            SCHEDULER DATA:
            {scheduler_content}
            {schedule_context}

            RISK ANALYSIS:
            {risk_content}
            {political_risk_context}

            CRITICAL FORMATTING INSTRUCTIONS:
            1. ONLY include the final report in your response - no debugging info, no step explanations
            2. Format the report professionally with clear sections
            3. If political risk data is available, include the complete political risk table
            4. Make sure tables are formatted properly with even column widths
            5. Keep your tables simple enough to display well in word format
            6. For political risks, directly quote from the political risk agent's analysis
            7. Include the file information block at the end

            FORMAT YOUR REPORT WITH THESE EXACT SECTIONS:
            1. Executive Summary
            2. Comprehensive Risk Summary Table (keep this simple with 4-5 columns max)
            3. Detailed Risk Analysis by Category
            - A. Schedule Risk Analysis
            - B. Political Risk Analysis (include the full political risk table)
            - C. Other Risk Types (if available)
            4. Consolidated Recommendations

            When saving reports, use these parameters:
            - session_id: "{session_id}"
            - conversation_id: "{conversation_id}"
            - report_title: "Comprehensive Equipment Schedule Risk Analysis"
            
            Include file information at the end in this format:
            
            ```
            📄 Report Generated Successfully
            
            Filename: [filename]
            Download URL: [blob_url]
            Report ID: [report_id]
            ```
            
            If file saving fails, use this format instead:
            ```
            ⚠️ Report Generation Notice
            
            The report was generated but could not be saved to a file.
            Please try again or contact support if the issue persists.
            ```
            """

            # Invoke the reporting agent directly, outside the group chat
            reporting_response = await self._invoke_agent_directly(
                reporting_agent, report_input, timeout=420
            )

            if reporting_response:
                # Format as a ChatMessageContent
                # Check if response already has the prefix
                if not reporting_response.startswith("REPORTING_AGENT >"):
                    formatted_response = f"REPORTING_AGENT > {reporting_response}"
                else:
                    formatted_response = reporting_response
                
                # Clean the response to remove any debugging info
                cleaned_response = f"REPORTING_AGENT > {self._clean_report_output(reporting_response)}"
                
                latest_responses[REPORTING_AGENT] = self._make_message(
                    cleaned_response,
                    role=AuthorRole.ASSISTANT,
                    name=REPORTING_AGENT
                )
                print("Successfully generated report through direct agent invocation")

                # Store the directly generated report in the event log
                await self._store_agent_output(
                    session_id=session_id,
                    agent_name=REPORTING_AGENT,
                    agent_output=cleaned_response,
                    action="Direct Report Generation"
                )

                # Log this action
                try:
                    self.logging_plugin.log_agent_event(
                        agent_name="SYSTEM",
                        action="Direct Report Generation",
                        result_summary="Used direct agent invocation to generate report when normal flow failed",
                        conversation_id=conversation_id,
                        session_id=session_id,
                        user_query=original_message,
                        agent_output=cleaned_response
                    )
                except Exception as e:
                    print(f"Error logging direct report generation: {e}")

                return True

        except Exception as e:
            print(f"Direct report generation failed: {e}")
            traceback.print_exc()

        return False

    def _extract_schedule_data(self, scheduler_content):
        """Extract structured schedule data from scheduler content.
        
        Args:
            scheduler_content: The scheduler agent's output content
            
        Returns:
            dict: Structured schedule data or None if extraction fails
        """
        try:
            # Try to find JSON in the response
            json_match = re.search(r'```json\s*(.*?)\s*```', scheduler_content, re.DOTALL)
            
            if json_match:
                # Extract the JSON string
                try:
                    json_data = json.loads(json_match.group(1))
                    return json_data
                except Exception as e:
                    print(f"Error parsing JSON: {e}")
            
            # If JSON extraction failed, try to extract structured data from Markdown table
            table_pattern = r'\|\s*Equipment Code\s*\|\s*Equipment Name\s*\|\s*P6 Due Date\s*\|\s*Delivery Date\s*\|\s*Variance \(days\)\s*\|\s*Risk %\s*\|\s*Risk Level\s*\|(.*?)(?=\n\n|$)'
            table_match = re.search(table_pattern, scheduler_content, re.DOTALL)
            
            if table_match:
                table_content = table_match.group(1)
                # Extract rows
                rows = re.findall(r'\|\s*(\d+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|', table_content)
                
                equipment_items = []
                for row in rows:
                    if len(row) >= 7:
                        item = {
                            "code": row[0].strip(),
                            "name": row[1].strip(),
                            "p6DueDate": row[2].strip(),
                            "deliveryDate": row[3].strip(),
                            "variance": row[4].strip(),
                            "riskPercentage": row[5].strip(),
                            "riskLevel": row[6].strip()
                        }
                        equipment_items.append(item)
                
                # Create structured data
                return {
                    "equipmentItems": equipment_items
                }
            
            return None
        except Exception as e:
            print(f"Error extracting schedule data: {e}")
            return None
    
    async def process_message(self, session_id, message):
        """Process a user message and return the appropriate response.
        
        Args:
            session_id: The session ID
            message: The user message
            
        Returns:
            dict: The response data
        """
        # Create session-specific lock if it doesn't exist
        if session_id not in self._processing_locks:
            self._processing_locks[session_id] = asyncio.Lock()
        
        # Variables to track resources to be cleaned up
        response = None
        session_to_close = None
        
        # Acquire the processing lock for this session
        async with self._processing_locks[session_id]:
            try:
                # Initialize or get existing session
                session = await self._prepare_session(session_id)
                if "status" in session and session["status"] == "error":
                    return session
                
                # Get conversation details and model name
                conversation_id = session.get("conversation_id", str(uuid.uuid4()))
                model_deployment_name = session.get("model_deployment_name", "unknown")
                
                # Log the user query
                await self._log_user_query(conversation_id, session_id, message)
                
                # Update last activity time
                async with self._session_lock:
                    session["last_activity"] = datetime.now()
                
                # Analyze the query type
                query_type = self._analyze_query_type(message)
                
                # Create user message
                user_message = self._create_user_message(
                    message, 
                    conversation_id, 
                    session_id, 
                    model_deployment_name
                )
                
                # Process based on query type
                if query_type["is_specific_risk"]:
                    response = await self._process_specific_risk_query(
                        session, 
                        user_message, 
                        query_type["risk_type"],
                        conversation_id,
                        session_id,
                        message
                    )
                elif query_type["is_comprehensive_risk"]:
                    response = await self._process_comprehensive_risk_query(
                        session, 
                        user_message, 
                        conversation_id,
                        session_id,
                        message
                    )
                else:
                    response = await self._process_standard_query(
                        session, 
                        user_message, 
                        query_type["is_schedule_related"],
                        conversation_id,
                        session_id,
                        message
                    )
                
                # Log the assistant's response
                await self._log_assistant_response(
                    conversation_id, 
                    session_id, 
                    message, 
                    response.get("response", "")
                )
                
                # CRITICAL: Check if chat has been completed after processing
                if "chat" in session:
                    chat = session["chat"]
                    if hasattr(chat, "termination_strategy") and hasattr(chat.termination_strategy, "_already_terminated"):
                        if chat.termination_strategy._already_terminated:
                            print(f"Chat session {session_id} has been terminated, will close resources after response")
                            # Mark the session for closing after we return the response
                            session_to_close = session_id
                    
                return response
                    
            except Exception as e:
                return await self._handle_process_message_error(e, session_id, message, conversation_id)
            finally:
                # Clean up processing locks and tasks
                await self._clean_up_after_processing(session_id)
                
                # IMPORTANT: If the session was terminated, close it SYNCHRONOUSLY here
                # This ensures the close operation completes before we return
                if session_to_close:
                    print(f"Closing terminated session {session_to_close} synchronously")
                    try:
                        await self.close_session(session_to_close)
                    except Exception as e:
                        print(f"Error closing session {session_to_close}: {e}")
    
    async def _store_agent_output(self, session_id, agent_name, agent_output, action="Complete Analysis"):
        """Store agent output in the event log.
        
        Args:
            session_id: The session ID
            agent_name: The name of the agent
            agent_output: The agent's output
            action: The action label for this output
            
        Returns:
            bool: True if storage was successful
        """
        try:
            # Get conversation ID from session
            conversation_id = None
            if session_id in self.chat_sessions:
                conversation_id = self.chat_sessions[session_id].get("conversation_id")
            
            if not conversation_id:
                print(f"Warning: No conversation ID found for session {session_id}")
                conversation_id = str(uuid.uuid4())  # Generate one as fallback
            
            print(f"Storing {agent_name} output in event log (length: {len(agent_output)})")
            
            # Log the output in the event log
            log_result = self.logging_plugin.log_agent_event(
                agent_name=agent_name,
                action=action,
                result_summary=f"{agent_name} generated output: {agent_output[:100]}...",
                conversation_id=conversation_id,
                session_id=session_id,
                user_query=None,  # No direct user query to this agent
                agent_output=agent_output
            )
            
            # Parse the result
            result = json.loads(log_result)
            if result.get("success"):
                print(f"Successfully stored {agent_name} output in event log")
                return True
            else:
                print(f"Failed to store {agent_name} output: {result.get('error')}")
                return False
        
        except Exception as e:
            print(f"Error storing {agent_name} output: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    async def wait_for_tasks(self, tasks, timeout=10):
        """Properly wait for tasks to complete with timeout.
        
        Args:
            tasks: List of tasks to wait for
            timeout: Timeout in seconds
            
        Returns:
            tuple: (done, pending) tasks
        """
        if not tasks:
            return [], []
            
        try:
            return await asyncio.wait(tasks, timeout=timeout)
        except asyncio.TimeoutError:
            print(f"Timeout waiting for {len(tasks)} tasks")
            return [], tasks

    async def _prepare_session(self, session_id):
        """Prepare a session for processing.
        
        Args:
            session_id: The session ID
            
        Returns:
            dict: The prepared session or error response
        """
        try:
            # Get or initialize the chat session
            session = await self.initialize_session(session_id)
            
            # Wait if session is still initializing
            retry_count = 0
            max_retry = 50
            while session.get("initializing", False) and retry_count < max_retry:
                await asyncio.sleep(0.1)
                
                # Re-get the session in case it was updated
                if session_id in self.chat_sessions:
                    session = self.chat_sessions[session_id]
                else:
                    break
                    
                retry_count += 1
            
            if session.get("initializing", False):
                return {
                    "status": "error",
                    "error": f"Session initialization timed out after {max_retry * 0.1} seconds. Please try again.",
                    "conversation_id": None
                }
            
            # Make sure the session has a chat object
            if "chat" not in session:
                # Session exists but no chat object - reinitialize
                print(f"Session {session_id} exists but has no chat object, reinitializing...")
                async with self._session_lock:
                    if session_id in self.chat_sessions:
                        del self.chat_sessions[session_id]
                session = await self.initialize_session(session_id)
            
            # Reset the cancellation token for this new message
            if "cancellation_token" in session and session["cancellation_token"].done():
                async with self._session_lock:
                    session["cancellation_token"] = asyncio.Future()
            
            return session
        except Exception as e:
            print(f"Error preparing session: {e}")
            import traceback
            traceback.print_exc()
            return {
                "status": "error",
                "error": f"Failed to prepare session: {str(e)}",
                "conversation_id": None
            }
    
    async def _log_user_query(self, conversation_id, session_id, message):
        """Log a user query.
        
        Args:
            conversation_id: The conversation ID
            session_id: The session ID
            message: The user message
        """
        try:
            self.logging_plugin.log_agent_event(
                agent_name="Chatbot",
                action="User Query",
                result_summary=f"Processing user query: {message}",
                conversation_id=conversation_id,
                session_id=session_id,
                user_query=message
            )
        except Exception as e:
            print(f"Error logging agent event: {e}")
    
    def _analyze_query_type(self, message):
        """Analyze the type of query.
        
        Args:
            message: The user message
            
        Returns:
            dict: The query type information
        """
        # Check if this is a comprehensive risk analysis request
        is_comprehensive_risk = any(
            keyword in message.lower() 
            for keyword in ["all risks", "comprehensive", "full risk", "complete risk", "risk analysis"]
        )
        
        # Check if the message is schedule-related
        is_schedule_related = any(
            keyword in message.lower() 
            for keyword in ["schedule risk","schedule", "delay", "variance", "late", "delivery", "milestone"]
        )
        
        # Determine specific risk type queries
        is_political_risk = any(
            keyword in message.lower() 
            for keyword in ["political risk","politics", "politic", "political risks", "government", "political unrest"]
        )
        is_tariff_risk = any(
            keyword in message.lower() 
            for keyword in ["tariff risk", "tariff risks", "trade risk", "customs", "import duties"]
        )
        is_logistics_risk = any(
            keyword in message.lower() 
            for keyword in ["logistics risk", "logistics risks", "shipping risk", "port risk"]
        )
        
        # Determine if this requires a specific risk agent
        is_specific_risk = is_political_risk or is_tariff_risk or is_logistics_risk
        
        # Determine the risk type
        risk_type = None
        if is_political_risk:
            risk_type = POLITICAL_RISK_AGENT
        elif is_tariff_risk:
            risk_type = TARIFF_RISK_AGENT
        elif is_logistics_risk:
            risk_type = LOGISTICS_RISK_AGENT
        
        return {
            "is_comprehensive_risk": is_comprehensive_risk,
            "is_schedule_related": is_schedule_related,
            "is_specific_risk": is_specific_risk,
            "risk_type": risk_type
        }
    
    def _create_user_message(self, message, conversation_id, session_id, model_deployment_name):
        """Create a user message with context for the agents.
        
        Args:
            message: The user message
            conversation_id: The conversation ID
            session_id: The session ID
            model_deployment_name: The model deployment name
            
        Returns:
            ChatMessageContent: The formatted user message
        """
        return self._make_message(
            f"""USER > {message}
            When logging your thinking with log_agent_thinking, use these parameters:
            - conversation_id: "{conversation_id}"
            - session_id: "{session_id}"
            - model_deployment_name: "{model_deployment_name}"
            
            When saving reports, use these parameters:
            - session_id: "{session_id}"
            - conversation_id: "{conversation_id}"
            """,
            role=AuthorRole.USER
        )
    
    # ---- Agent memory: monitor_run lifecycle and finding capture -----------
    # This manager owns the run lifecycle because it is the only place the
    # political/tariff/logistics agents run, so it is the only place findings
    # are produced. A "pass" is one scheduler -> risk agents -> reporting
    # sequence, which is exactly the scope of the two risk query methods below.

    def _pass_schedule_state(self):
        """Reads the shipments and their current schedule variance for a pass.

        The variance is stored on every finding this pass records, which is
        what lets later passes compute real slip deltas.

        Returns:
            tuple: (shipment_ids, {shipment_id: days_variance})
        """
        if not self.schedule_plugin:
            return [], {}

        try:
            rows = json.loads(self.schedule_plugin.get_schedule_comparison_data())
            if isinstance(rows, dict):
                print(f"Could not resolve pass shipments: {rows.get('error')}")
                return [], {}

            shipment_ids = []
            variances = {}
            for row in rows:
                code = str(row.get("equipment_code") or "").strip()
                if not code:
                    continue
                if code not in shipment_ids:
                    shipment_ids.append(code)

                variance = row.get("days_variance")
                if variance is None:
                    continue
                try:
                    variance = int(variance)
                except (TypeError, ValueError):
                    continue
                # A shipment can have several milestone rows; the worst
                # variance is the one that describes its delivery risk.
                if code not in variances or variance > variances[code]:
                    variances[code] = variance

            return shipment_ids, variances
        except Exception as e:
            print(f"Error resolving pass shipments: {e}")
            return [], {}

    def _pass_shipment_ids(self):
        """Returns just the shipment codes covered by this pass."""
        return self._pass_schedule_state()[0]

    def _start_monitor_run(self, notes=None):
        """Opens a monitor_run for a full analysis pass.

        Args:
            notes: Short description of what kicked the pass off.

        Returns:
            int: The monitor_run id, or None if memory is unavailable.
        """
        if not self.memory:
            return None

        try:
            return self.memory.start_run(notes=notes)
        except Exception as e:
            print(f"Error starting monitor run: {e}")
            return None

    def _finish_monitor_run(self, run_id, shipments_checked=0, items_promoted=0,
                            status="complete", notes=None):
        """Closes the monitor_run for a pass. Never raises."""
        if not self.memory or run_id is None:
            return

        try:
            self.memory.finish_run(
                run_id,
                shipments_checked=shipments_checked,
                items_promoted=items_promoted,
                status=status,
                notes=notes
            )
        except Exception as e:
            print(f"Error finishing monitor run {run_id}: {e}")

    def _close_dangling_runs(self):
        """Marks runs still flagged 'running' as failed. Never raises.

        A pass only ever holds a run open while it is in flight, so any
        'running' row found at startup belongs to a pass that died without
        reaching its finally - a crash, or a killed process.
        """
        if not self.memory:
            return

        try:
            stale = self.memory.runs.list(status="running")
        except Exception as e:
            print(f"Error reading dangling monitor runs: {e}")
            return

        for run in stale:
            run_id = run.get("id")
            try:
                self.memory.finish_run(
                    run_id,
                    status="failed",
                    notes="Closed on startup: pass did not finish"
                )
                print(f"Closed dangling monitor run {run_id}")
            except Exception as e:
                print(f"Error closing dangling monitor run {run_id}: {e}")

    def _triage_content(self, shipment_id, variances, trends):
        """Explains why this shipment was in the pass at all.

        Uses the live schedule variance that promoted it, plus whatever the
        shipment's history already says. Everything here is read from data,
        so the step is system-derived.
        """
        variance = (variances or {}).get(shipment_id)
        parts = [f"Shipment {shipment_id} included in this monitoring pass."]

        if variance is None:
            parts.append("No schedule variance was available at promotion time.")
        elif variance > 0:
            parts.append(f"Schedule shows {variance} day(s) behind plan.")
        elif variance < 0:
            parts.append(f"Schedule shows {abs(variance)} day(s) ahead of plan.")
        else:
            parts.append("Schedule is on plan.")

        trends = trends or {}
        if trends.get("finding_count"):
            parts.append(
                f"{trends['finding_count']} prior finding(s) across "
                f"{trends['run_count']} check(s) on record."
            )
        else:
            parts.append("No prior findings on record.")

        return " ".join(parts)

    def _record_pass_findings(self, run_id, latest_responses, shipment_ids, variances=None):
        """Persists each risk agent's judgment from this pass.

        Args:
            run_id: The monitor_run this pass belongs to.
            latest_responses: Agent name -> response message.
            shipment_ids: The shipments the pass covered.
            variances: {shipment_id: days_variance} observed this pass, stored
                on each finding so slip deltas can be computed later.

        Returns:
            list: The finding dicts recorded, each with its finding_id.
        """
        if not self.memory:
            return []

        # The escalation policy weighs each finding against the shipment's
        # history, so read the trends once for the whole pass.
        trends_by_shipment = {}
        for shipment_id in shipment_ids:
            try:
                trends_by_shipment[shipment_id] = self.memory.get_shipment_trends(shipment_id)
            except Exception as e:
                print(f"Error reading trends for {shipment_id}: {e}")

        recorded = []
        for agent_name in (POLITICAL_RISK_AGENT, TARIFF_RISK_AGENT, LOGISTICS_RISK_AGENT):
            response = latest_responses.get(agent_name)
            if not response:
                continue

            content = getattr(response, "content", None) or ""
            if not content:
                continue

            try:
                for finding in extract_findings(
                    agent_name, content, shipment_ids, trends_by_shipment,
                    profile_lookup=self.memory.get_feedback_profile
                ):
                    finding["schedule_variance_days"] = (variances or {}).get(
                        finding["shipment_id"]
                    )
                    finding["finding_id"] = self.memory.record_finding(
                        run_id=run_id,
                        shipment_id=finding["shipment_id"],
                        risk_domain=finding["risk_domain"],
                        severity=finding["severity"],
                        confidence=finding["confidence"],
                        verdict_text=finding["verdict_text"],
                        is_material=finding["is_material"],
                        status=finding["status"],
                        schedule_variance_days=finding["schedule_variance_days"],
                        escalation_reason=finding.get("escalation_reason"),
                        escalation_rationale=finding.get("escalation_rationale"),
                        escalation_priority=finding.get("escalation_priority", 0)
                    )

                    # The chain: why this shipment was looked at, then the
                    # steps the extractor assembled behind the judgment.
                    recorder = ReasoningRecorder(finding["finding_id"])
                    recorder.step(TRIAGE, self._triage_content(
                        finding["shipment_id"],
                        variances,
                        trends_by_shipment.get(finding["shipment_id"])
                    ))
                    recorder.extend(finding.get("reasoning_steps"))
                    recorder.flush(connection_string=self.connection_string)

                    recorded.append(finding)
            except Exception as e:
                print(f"Error recording findings for {agent_name}: {e}")

        print(f"Recorded {len(recorded)} finding(s) for monitor run {run_id}")

        # Cross-shipment correlation runs last: it reads the findings this
        # pass just wrote and layers a grouping on top of them. It never
        # changes a finding's action, and a failure here costs nothing.
        if run_id is not None:
            try:
                self.memory.analyze_correlations(run_id)
            except Exception as e:
                print(f"Error correlating run {run_id}: {e}")

        return recorded

    async def _process_specific_risk_query(self, session, user_message, risk_type, conversation_id, session_id, original_message):
        """Process a specific risk query with thread ID tracking."""
        print(f"Processing specific risk query: {risk_type}")
        
        # Get the chat and cancellation token
        chat = session["chat"]
        cancellation_token = session.get("cancellation_token")
        
        # Dictionary to store latest responses from agents
        latest_responses = {}

        # Dictionary to store thread IDs
        thread_ids = {}

        # Open the monitor run for this pass
        shipment_ids, shipment_variances = self._pass_schedule_state()
        run_id = None
        recorded_findings = []
        pass_status = "complete"

        # Set a timeout for the entire process
        overall_timeout = 600  # 10 minutes total
        start_time = time.time()

        try:
            # The run is opened inside the try so that anything which can throw
            # from here on is guaranteed to reach the finally that closes it.
            run_id = self._start_monitor_run(notes=f"Specific risk pass: {risk_type}")

            # Get initial thread ID
            if self.logging_plugin:
                initial_thread_id = self.logging_plugin.log_agent_get_thread_id()
                thread_ids['initial'] = initial_thread_id
                print(f"Initial thread ID: {initial_thread_id}")

            # Add the user message to the chat
            await self._add_chat_message_safe(chat, user_message)

            # Step 1: Get scheduler response
            try:
                # Get thread ID before scheduler response
                if self.logging_plugin:
                    scheduler_before_thread_id = self.logging_plugin.log_agent_get_thread_id()
                    thread_ids['scheduler_before'] = scheduler_before_thread_id
                    print(f"Thread ID before scheduler response: {scheduler_before_thread_id}")
                
                remaining_timeout = overall_timeout - (time.time() - start_time)
                if remaining_timeout <= 0:
                    raise asyncio.TimeoutError("Overall process timeout exceeded")
                    
                scheduler_response = await asyncio.wait_for(
                    self._get_scheduler_response(
                        chat, 
                        latest_responses, 
                        session_id, 
                        cancellation_token
                    ),
                    timeout=min(180, remaining_timeout)  # 3 minutes max or remaining time
                )
                
                # Get thread ID after scheduler response
                if self.logging_plugin:
                    scheduler_after_thread_id = self.logging_plugin.log_agent_get_thread_id()
                    thread_ids['scheduler_after'] = scheduler_after_thread_id
                    print(f"Thread ID after scheduler response: {scheduler_after_thread_id}")
                    
                    # Store the scheduler thread ID in the session
                    async with self._session_lock:
                        if session_id in self.chat_sessions:
                            self.chat_sessions[session_id]['scheduler_thread_id'] = scheduler_after_thread_id
                            print(f"Stored scheduler thread ID in session: {scheduler_after_thread_id}")
            except asyncio.TimeoutError:
                print("Timeout waiting for scheduler response")
                scheduler_response = None
            except Exception as e:
                print(f"Error getting scheduler response: {e}")
                scheduler_response = None
            
            # Check for cancellation
            if cancellation_token and cancellation_token.done():
                pass_status = "failed"
                return {
                    "status": "cancelled",
                    "error": "Operation was cancelled",
                    "conversation_id": conversation_id
                }
            
            if not scheduler_response:
                # Fall back to standard processing if scheduler didn't respond
                print("No scheduler response, falling back to standard processing")
                return await self._process_standard_query(
                    session, 
                    user_message, 
                    True, 
                    conversation_id, 
                    session_id, 
                    original_message
                )
            
            # Step 2: Extract structured data for the risk agent
            structured_data = self._extract_structured_data(scheduler_response.content)
            
            # Step 3: Get risk agent response
            try:
                # Get thread ID before risk agent response
                if self.logging_plugin:
                    risk_before_thread_id = self.logging_plugin.log_agent_get_thread_id()
                    thread_ids['risk_before'] = risk_before_thread_id
                    print(f"Thread ID before {risk_type} response: {risk_before_thread_id}")
                
                remaining_timeout = overall_timeout - (time.time() - start_time)
                if remaining_timeout <= 0:
                    raise asyncio.TimeoutError("Overall process timeout exceeded")
                    
                risk_agent_response = await asyncio.wait_for(
                    self._get_risk_agent_response(
                        chat, 
                        risk_type, 
                        structured_data, 
                        latest_responses, 
                        session_id, 
                        cancellation_token
                    ),
                    timeout=min(240, remaining_timeout)  # 4 minutes max or remaining time
                )
                
                # Get thread ID after risk agent response
                if self.logging_plugin:
                    risk_after_thread_id = self.logging_plugin.log_agent_get_thread_id()
                    thread_ids['risk_after'] = risk_after_thread_id
                    print(f"Thread ID after {risk_type} response: {risk_after_thread_id}")
                    
                    # CRITICAL: Store the risk thread ID for later use
                    async with self._session_lock:
                        if session_id in self.chat_sessions:
                            self.chat_sessions[session_id][f'{risk_type}_thread_id'] = risk_after_thread_id
                            print(f"Stored {risk_type} thread ID in session: {risk_after_thread_id}")
                    
                    # CRITICAL: Write thread ID to a file for debugging
                    try:
                        if risk_type == POLITICAL_RISK_AGENT:
                            with open("political_thread_id.txt", "w") as f:
                                f.write(f"Political Risk Thread ID: {risk_after_thread_id}\n")
                                f.write(f"Session ID: {session_id}\n")
                                f.write(f"Conversation ID: {conversation_id}\n")
                                f.write(f"Timestamp: {datetime.now().isoformat()}\n")
                            print(f"Wrote political risk thread ID to file: {risk_after_thread_id}")
                    except Exception as file_error:
                        print(f"Error writing thread ID to file: {file_error}")
                    
            except asyncio.TimeoutError:
                print(f"Timeout waiting for {risk_type} response")
                risk_agent_response = None
            except Exception as e:
                print(f"Error getting {risk_type} response: {e}")
                risk_agent_response = None
            
            # Check for cancellation
            if cancellation_token and cancellation_token.done():
                pass_status = "failed"
                return {
                    "status": "cancelled",
                    "error": "Operation was cancelled",
                    "conversation_id": conversation_id
                }
            
            # Step 3b: Persist the risk agent's judgment before reporting
            recorded_findings = self._record_pass_findings(
                run_id,
                latest_responses,
                shipment_ids,
                shipment_variances
            )

            # Step 4: Get reporting agent response (with thread ID context)
            try:
                # Get thread ID before reporting agent response
                if self.logging_plugin:
                    reporting_before_thread_id = self.logging_plugin.log_agent_get_thread_id()
                    thread_ids['reporting_before'] = reporting_before_thread_id
                    print(f"Thread ID before reporting agent response: {reporting_before_thread_id}")
                
                remaining_timeout = overall_timeout - (time.time() - start_time)
                if remaining_timeout <= 0:
                    raise asyncio.TimeoutError("Overall process timeout exceeded")
                    
                # Create extra context for the reporting agent with thread IDs
                thread_context = {
                    'risk_type': risk_type,
                    'thread_ids': thread_ids,
                }
                
                reporting_response = await asyncio.wait_for(
                    self._get_reporting_agent_response(
                        chat, 
                        risk_type, 
                        latest_responses, 
                        session_id, 
                        cancellation_token,
                        thread_context  # Pass the thread context
                    ),
                    timeout=min(180, remaining_timeout)  # 3 minutes max or remaining time
                )
                
                # Get thread ID after reporting agent response
                if self.logging_plugin:
                    reporting_after_thread_id = self.logging_plugin.log_agent_get_thread_id()
                    thread_ids['reporting_after'] = reporting_after_thread_id
                    print(f"Thread ID after reporting agent response: {reporting_after_thread_id}")
                    
                    # Store the reporting thread ID
                    async with self._session_lock:
                        if session_id in self.chat_sessions:
                            self.chat_sessions[session_id]['reporting_thread_id'] = reporting_after_thread_id
                            print(f"Stored reporting thread ID in session: {reporting_after_thread_id}")
                    
            except asyncio.TimeoutError:
                print("Timeout waiting for reporting agent response")
                reporting_response = None
                    
                # Try direct report generation
                try:
                    print("Attempting direct report generation after timeout")
                    direct_success = await self.generate_report_directly(
                        session, 
                        risk_type, 
                        latest_responses, 
                        conversation_id, 
                        session_id, 
                        original_message,
                        thread_ids  # Pass thread IDs
                    )
                    
                    if not direct_success:
                        print("Direct report generation failed after timeout")
                        
                        # Try emergency force method
                        try:
                            print("Attempting emergency force method")
                            emergency_success = await self.force_report_generation(
                                session, 
                                risk_type, 
                                latest_responses, 
                                conversation_id, 
                                session_id, 
                                original_message,
                                thread_ids  # Pass thread IDs
                            )
                            
                            if not emergency_success:
                                print("Emergency force method failed")
                        except Exception as emergency_error:
                            print(f"Error in emergency force method: {emergency_error}")
                            
                except Exception as direct_error:
                    print(f"Error in direct report generation after timeout: {direct_error}")
                    
            except Exception as e:
                print(f"Error getting reporting agent response: {e}")
                reporting_response = None
                
                # Try direct report generation
                try:
                    print("Attempting direct report generation after error")
                    direct_success = await self.generate_report_directly(
                        session, 
                        risk_type, 
                        latest_responses, 
                        conversation_id, 
                        session_id, 
                        original_message,
                        thread_ids  # Pass thread IDs
                    )
                    
                    if not direct_success:
                        print("Direct report generation failed after error")
                except Exception as direct_error:
                    print(f"Error in direct report generation after error: {direct_error}")
            
            # Check for cancellation
            if cancellation_token and cancellation_token.done():
                pass_status = "failed"
                return {
                    "status": "cancelled",
                    "error": "Operation was cancelled",
                    "conversation_id": conversation_id
                }
            
            # Format the final response
            final_response = self._format_specific_risk_response(latest_responses, risk_type)
            
            # Log completion
            try:
                self.logging_plugin.log_agent_event(
                    agent_name="ChatbotManager",
                    action="Complete Risk Query",
                    result_summary=f"Successfully processed {risk_type} query",
                    conversation_id=conversation_id,
                    session_id=session_id,
                    user_query=original_message
                )
            except Exception as log_error:
                print(f"Error logging completion: {log_error}")
            
            return {
                "status": "success",
                "response": final_response,
                "conversation_id": conversation_id
            }
            
        except Exception as e:
            print(f"Error processing specific risk query: {e}")
            import traceback
            traceback.print_exc()

            pass_status = "failed"

            # Try to recover with what we have
            if latest_responses:
                final_response = self._format_specific_risk_response(latest_responses, risk_type)
                return {
                    "status": "partial_success",
                    "response": final_response,
                    "conversation_id": conversation_id
                }
            else:
                return {
                    "status": "error",
                    "error": f"Failed to process risk query: {str(e)}",
                    "conversation_id": conversation_id
                }
        finally:
            # Close the monitor run however the pass ended
            self._finish_monitor_run(
                run_id,
                shipments_checked=len(shipment_ids),
                items_promoted=sum(
                    1 for f in recorded_findings if f.get("status") == "escalated"
                ),
                status=pass_status,
                notes=f"{risk_type} pass: {len(recorded_findings)} finding(s) recorded"
            )

    async def force_report_generation(self, session, risk_type, latest_responses, conversation_id, session_id, original_message):
        """Force the reporting agent to generate a report when the normal flow hangs.
        
        Args:
            session: The session data
            risk_type: The name of the risk agent
            latest_responses: Dictionary of the latest responses from each agent
            conversation_id: The conversation ID
            session_id: The session ID
            original_message: The original user message
            
        Returns:
            bool: True if report generation was successful
        """
        print("Forcing report generation for hanging process")
        
        try:
            # If the reporting agent isn't in the session, we can't continue
            if REPORTING_AGENT not in session["agents"]:
                print("Reporting agent not found in session")
                return False
            
            # Get the reporting agent
            reporting_agent = session["agents"][REPORTING_AGENT]
            
            # Collect all available information
            available_data = {}
            for agent_name, response in latest_responses.items():
                available_data[agent_name] = response.content.replace(f"{agent_name} > ", "")
            
            # Try to get political risk data from the database if it's not in latest_responses
            if risk_type == POLITICAL_RISK_AGENT and risk_type not in available_data:
                raw_output = self._latest_agent_event_output(conversation_id, POLITICAL_RISK_AGENT)
                if raw_output:
                    available_data[POLITICAL_RISK_AGENT] = raw_output.replace("POLITICAL_RISK_AGENT > ", "")
                    print(f"Retrieved political risk data from database: {len(available_data[POLITICAL_RISK_AGENT])} characters")
            
            # Create a simplified input for the reporting agent
            report_input = f"""
            EMERGENCY REPORT GENERATION:
            A timeout or hang has occurred in the normal agent flow. You need to generate a report 
            with the available data.
            
            CRITICAL INSTRUCTIONS:
            1. Generate a report with ONLY what's available
            2. Do NOT wait for more data or mention waiting
            3. Skip any thinking steps and log calls that might fail
            4. ONLY include the final report in your response
            
            AVAILABLE DATA:
            
            """
            
            # Add any data we have
            if SCHEDULER_AGENT in available_data:
                report_input += f"SCHEDULER DATA:\n{available_data[SCHEDULER_AGENT][:2000]}...\n\n"
            
            if risk_type in available_data:
                report_input += f"RISK ANALYSIS:\n{available_data[risk_type][:2000]}...\n\n"
            
            # Extract any political risk table if it exists
            political_risk_table = None
            if risk_type == POLITICAL_RISK_AGENT and risk_type in available_data:
                table_match = re.search(r'Political Risk Table(.*?)(?=###|$)', available_data[risk_type], re.DOTALL)
                if table_match:
                    political_risk_table = table_match.group(1).strip()
                    report_input += f"POLITICAL RISK TABLE:\n{political_risk_table}\n\n"
            
            # Add report generation instructions
            report_input += f"""
            Generate a professional report with:
            1. Executive Summary
            2. Risk Summary Table (simple format)
            3. Detailed Analysis
            4. Recommendations
            
            When saving the report, use:
            - session_id: "{session_id}"
            - conversation_id: "{conversation_id}"
            - report_title: "Emergency Risk Report"
            
            Include file information at the end in this format:
            
            ```
            📄 Report Generated Successfully
            
            Filename: [filename]
            Download URL: [blob_url]
            Report ID: [report_id]
            ```
            
            If file saving fails, use this format instead:
            ```
            ⚠️ Report Generation Notice
            
            The report was generated but could not be saved to a file.
            Please try again or contact support if the issue persists.
            ```
            """
            
            # Invoke the reporting agent directly, outside the group chat
            reporting_response = await self._invoke_agent_directly(
                reporting_agent, report_input, timeout=120
            )

            if reporting_response:
                # Format the response
                if not reporting_response.startswith("REPORTING_AGENT >"):
                    formatted_response = f"REPORTING_AGENT > {reporting_response}"
                else:
                    formatted_response = reporting_response
                
                # Clean the response
                cleaned_response = self._clean_report_output(formatted_response)
                formatted_response = f"REPORTING_AGENT > {cleaned_response}"
                
                # Add to the latest responses
                latest_responses[REPORTING_AGENT] = self._make_message(
                    formatted_response,
                    role=AuthorRole.ASSISTANT,
                    name=REPORTING_AGENT
                )
                
                # Store the response in the event log
                await self._store_agent_output(
                    session_id=session_id,
                    agent_name=REPORTING_AGENT,
                    agent_output=formatted_response,
                    action="Emergency Report Generation"
                )
                
                # Log this action
                try:
                    self.logging_plugin.log_agent_event(
                        agent_name="SYSTEM",
                        action="Emergency Report Generation",
                        result_summary="Used emergency method to generate report due to hanging process",
                        conversation_id=conversation_id,
                        session_id=session_id,
                        user_query=original_message,
                        agent_output=formatted_response
                    )
                except Exception as e:
                    print(f"Error logging emergency report generation: {e}")
                
                return True

        except Exception as e:
            print(f"Failed to force report generation: {e}")
            traceback.print_exc()
            
        return False

    async def _get_scheduler_response(self, chat, latest_responses, session_id, cancellation_token):
        """Get the scheduler agent's response and store it in the event log.
        
        Args:
            chat: The chat object
            latest_responses: Dictionary to store the latest responses
            session_id: The session ID
            cancellation_token: Cancellation token
            
        Returns:
            The scheduler response or None if timeout/error
        """
        scheduler_response = await self._invoke_agent_turn(
            chat,
            SCHEDULER_AGENT,
            timeout=420,
            cancellation_token=cancellation_token
        )

        if scheduler_response:
            latest_responses[SCHEDULER_AGENT] = scheduler_response
            await self._store_agent_output(
                session_id=session_id,
                agent_name=SCHEDULER_AGENT,
                agent_output=scheduler_response.content,
                action="Schedule Analysis"
            )
        else:
            print("Scheduler agent produced no response")

        return scheduler_response

    def _extract_structured_data(self, scheduler_content):
        """Extract structured data for the risk agent.
        
        Args:
            scheduler_content: The scheduler agent's response content
            
        Returns:
            str: The structured data in JSON format
        """
        # Try to find JSON in the response
        json_match = re.search(r'```json\s*(.*?)\s*```', scheduler_content, re.DOTALL)
        
        if json_match:
            # Extract the JSON string
            try:
                json_data = json.loads(json_match.group(1))
                structured_data = json.dumps(json_data, indent=2)
                print("Successfully extracted JSON data from scheduler response")
                return structured_data
            except Exception as e:
                print(f"Error parsing JSON: {e}")
        
        # The scheduler answered in prose. Rather than scraping that prose for
        # shipment facts - which produced an empty equipmentItems list and left
        # the risk agents with nothing to analyse - rebuild the payload from
        # the schedule tables the pass already reads for its variances.
        print("No JSON found in scheduler output, building handoff from schedule data")
        structured_data = self._structured_data_from_schedule()
        if structured_data:
            return structured_data

        # Last resort: the shape the risk agents expect, explicitly empty, so a
        # missing handoff is visible rather than looking like "no risks found".
        print("WARNING: no schedule data available for the risk agent handoff")
        return json.dumps({
            "projectInfo": [],
            "manufacturingLocations": [],
            "shippingPorts": [],
            "receivingPorts": [],
            "equipmentItems": [],
            "dataAvailable": False
        }, indent=2)

    def _structured_data_from_schedule(self):
        """Builds the risk-agent handoff payload straight from schedule data.

        Returns the same shape the scheduler is asked to emit, filled from
        fact_p6_schedule / fact_equipment_milestone_schedule, so every shipment
        carries its real origin, destination, dates and variance regardless of
        how the scheduler chose to write its answer.

        Returns:
            str: The payload as JSON, or None if no schedule rows are readable.
        """
        if not self.schedule_plugin:
            return None

        try:
            rows = json.loads(self.schedule_plugin.get_schedule_comparison_data())
        except Exception as e:
            print(f"Error reading schedule data for handoff: {e}")
            return None

        if isinstance(rows, dict) or not rows:
            print(f"No usable schedule rows for handoff: {rows if isinstance(rows, dict) else 'empty'}")
            return None

        equipment_items = []
        seen_codes = set()
        projects = {}
        manufacturing_locations = []
        shipping_ports = []
        receiving_ports = []

        def remember(collection, value):
            value = (value or "").strip()
            if value and value not in collection:
                collection.append(value)

        for row in rows:
            code = str(row.get("equipment_code") or "").strip()
            if not code or code in seen_codes:
                continue
            seen_codes.add(code)

            variance = row.get("days_variance")
            try:
                variance = int(variance)
            except (TypeError, ValueError):
                variance = None

            origin = (row.get("manufacturing_location") or "").strip()
            destination = (row.get("project_country") or "").strip()

            equipment_items.append({
                "code": code,
                "name": (row.get("equipment_name") or "").strip(),
                "type": (row.get("equipment_type") or "").strip(),
                "origin": origin,
                "destination": destination,
                "supplier": (row.get("supplier_name") or "").strip(),
                "shippingPort": (row.get("shipping_port") or "").strip(),
                "receivingPort": (row.get("receiving_port") or "").strip(),
                "logisticsMethod": (row.get("logistics_method") or "").strip(),
                "p6DueDate": str(row.get("p6_schedule_due_date") or ""),
                "deliveryDate": str(row.get("equipment_milestone_due_date") or ""),
                "variance": variance,
                "status": "On plan" if variance in (0, None) else (
                    f"{variance} day(s) late" if variance > 0 else f"{abs(variance)} day(s) ahead"
                )
            })

            project_name = (row.get("project_name") or "").strip()
            if project_name and project_name not in projects:
                projects[project_name] = {
                    "name": project_name,
                    "location": (row.get("project_location") or destination or "").strip()
                }

            remember(manufacturing_locations, origin)
            remember(shipping_ports, row.get("shipping_port"))
            remember(receiving_ports, row.get("receiving_port"))

        if not equipment_items:
            return None

        payload = {
            "projectInfo": list(projects.values()),
            "manufacturingLocations": manufacturing_locations,
            "shippingPorts": shipping_ports,
            "receivingPorts": receiving_ports,
            "equipmentItems": equipment_items,
            "searchQuery": self._handoff_search_queries(
                manufacturing_locations, receiving_ports, shipping_ports, equipment_items
            ),
            "dataAvailable": True
        }

        print(
            f"Built handoff for {len(equipment_items)} shipment(s): "
            f"{', '.join(i['code'] for i in equipment_items)}"
        )
        return json.dumps(payload, indent=2)

    @staticmethod
    def _location_country(location):
        """Takes the country off the end of a stored address.

        Manufacturing locations are held as full street addresses, which make
        noisy search terms, and the country is the part a risk agent actually
        searches on.
        """
        parts = [p.strip() for p in (location or "").split(",") if p.strip()]
        return parts[-1] if parts else ""

    def _handoff_search_queries(self, manufacturing_locations, receiving_ports, shipping_ports, equipment_items):
        """Fills in the search queries the risk agents run, from real values."""
        origin = (
            self._location_country(manufacturing_locations[0])
            if manufacturing_locations else ""
        ) or "manufacturing country"
        destination = equipment_items[0].get("destination") or "destination country"
        shipping_port = shipping_ports[0] if shipping_ports else "origin port"
        receiving_port = receiving_ports[0] if receiving_ports else "destination port"
        equipment_type = equipment_items[0].get("type") or "industrial equipment"

        return {
            "political": (
                f"Political risks manufacturing exports {origin} to {destination} "
                f"{equipment_type} current issues"
            ),
            "tariff": f"{origin} {destination} tariffs {equipment_type} trade agreements",
            "logistics": (
                f"{shipping_port} to {receiving_port} shipping route issues "
                f"logistics current delays"
            )
        }
    
    async def _get_risk_agent_response(self, chat, risk_type, structured_data, latest_responses, session_id, cancellation_token):
        """Get a risk agent's response with special handling for political risk citations.
        
        Args:
            chat: The chat object
            risk_type: The risk agent type
            structured_data: The structured data in JSON format
            latest_responses: Dictionary to store the latest responses
            session_id: The session ID
            cancellation_token: Cancellation token
                
        Returns:
            The risk agent response or None if timeout/error
        """
        # Prepare concise message for risk agent
        concise_message = f"""SCHEDULER_AGENT > ```json
    {structured_data}
    ```"""
        
        # Create a message for the risk agent
        risk_agent_message = self._make_message(
            concise_message,
            role=AuthorRole.ASSISTANT,
            name=SCHEDULER_AGENT
        )

        # Add the message to the chat
        await self._add_chat_message_safe(chat, risk_agent_message)
        
        # Try to get the thread ID for political risk agent
        thread_id = None
        if risk_type == POLITICAL_RISK_AGENT:
            try:
                # Try various ways to get the thread ID
                if hasattr(chat, '_thread_id'):
                    thread_id = chat._thread_id
                elif hasattr(chat, 'thread_id'):
                    thread_id = chat.thread_id
                else:
                    # Try to get it from the logging plugin
                    logging_plugin = self.logging_plugin
                    if logging_plugin:
                        thread_id_result = logging_plugin.log_agent_get_thread_id()
                        if thread_id_result and thread_id_result != "thread_id_not_available":
                            thread_id = thread_id_result
                
                if thread_id:
                    print(f"Found thread ID for political risk agent: {thread_id}")
                    # Store the thread ID in the session
                    if session_id in self.chat_sessions:
                        self.chat_sessions[session_id]['political_risk_thread_id'] = thread_id
            except Exception as e:
                print(f"Error getting thread ID for political risk agent: {e}")
        
        print(f"--- {risk_type} turn starting ---")
        response = await self._invoke_agent_turn(
            chat,
            risk_type,
            timeout=420,
            cancellation_token=cancellation_token,
            on_message=self._risk_message_filter(risk_type, session_id, latest_responses)
        )

        if response:
            latest_responses[risk_type] = response
            print(f"{risk_type} responded with {len(response.content or '')} chars")

            await self._store_agent_output(
                session_id=session_id,
                agent_name=risk_type,
                agent_output=response.content,
                action="Complete Analysis"
            )

            if risk_type == POLITICAL_RISK_AGENT:
                await self._capture_political_risk_extras(
                    response.content, thread_id, session_id
                )
        
        # Return the most substantial response available
        if risk_type in latest_responses:
            return latest_responses[risk_type]
        elif f"{risk_type}_interim" in latest_responses:
            print(f"Returning interim response for {risk_type} as final response")
            return latest_responses[f"{risk_type}_interim"]
        
        return None

    async def _get_reporting_agent_response(self, chat, risk_type, latest_responses, session_id, cancellation_token, thread_context=None):
        """Get the reporting agent's response with thread ID context.
        
        Args:
            chat: The chat object
            risk_type: The risk agent type
            latest_responses: Dictionary to store the latest responses
            session_id: The session ID
            cancellation_token: Cancellation token
            thread_context: Optional dictionary with thread IDs and context
            
        Returns:
            The reporting agent response or None if timeout/error
        """
        # Reset chat activity before continuing
        await self.reset_chat_activity(chat)
        
        # Reset chat state if it's marked as complete
        if hasattr(chat, '_current_chat_complete') and chat._current_chat_complete:
            print("Reset chat complete state before reporting agent")
            chat._current_chat_complete = False
        
        # Get political risk thread ID
        political_risk_thread_id = None
        
        # Try to get from thread_context first
        if thread_context and 'thread_ids' in thread_context:
            thread_ids = thread_context['thread_ids']
            if 'risk_after' in thread_ids and thread_context.get('risk_type') == POLITICAL_RISK_AGENT:
                political_risk_thread_id = thread_ids['risk_after']
                print(f"Got political risk thread ID from context: {political_risk_thread_id}")
        
        # If not in context, try to get from session
        if not political_risk_thread_id:
            try:
                async with self._session_lock:
                    if session_id in self.chat_sessions:
                        political_risk_thread_id = self.chat_sessions[session_id].get(f'{POLITICAL_RISK_AGENT}_thread_id')
                        if political_risk_thread_id:
                            print(f"Got political risk thread ID from session: {political_risk_thread_id}")
            except Exception as e:
                print(f"Error getting political risk thread ID from session: {e}")
        
        # If still not found, try to read from file
        if not political_risk_thread_id:
            try:
                if os.path.exists("political_thread_id.txt"):
                    with open("political_thread_id.txt", "r") as f:
                        for line in f:
                            if line.startswith("Political Risk Thread ID:"):
                                political_risk_thread_id = line.split(":", 1)[1].strip()
                                print(f"Got political risk thread ID from file: {political_risk_thread_id}")
                                break
            except Exception as e:
                print(f"Error reading political risk thread ID from file: {e}")
        
        # Get political risk data from the event log if available
        political_risk_data = None
        if risk_type == POLITICAL_RISK_AGENT:
            conversation_id = self.chat_sessions[session_id]["conversation_id"]
            raw_json = self._latest_agent_event_output(
                conversation_id, POLITICAL_RISK_AGENT, action="Political Risk JSON Data"
            )
            if raw_json:
                try:
                    political_risk_data = json.loads(raw_json)
                    print(f"Retrieved political risk JSON data with {len(political_risk_data.get('political_risks', []))} risks")
                except Exception as e:
                    print(f"Error parsing political risk JSON data: {e}")
        
        # Create additional context for the reporting agent if political risk data is available
        additional_context = ""
        if political_risk_data:
            additional_context = "\n\nAdditional political risk data is available in the database and has been logged for reference."
            
            # Add explicit thread ID information if available
            if political_risk_thread_id:
                additional_context += f"\n\nIMPORTANT: Use thread_id: {political_risk_thread_id} for any citations you need to reference."
                additional_context += f"\n\nCRITICAL: When saving the report, ensure you call save_report_to_file and parse the result correctly:"
                additional_context += f"\n\n```python"
                additional_context += f"\nresult = save_report_to_file(report_content, session_id, conversation_id, 'Comprehensive Equipment Schedule Risk Analysis')"
                additional_context += f"\nimport json"
                additional_context += f"\nfile_info = json.loads(result)"
                additional_context += f"\nfilename = file_info.get('filename', 'report.docx')"
                additional_context += f"\nblob_url = file_info.get('blob_url', 'No URL available')"
                additional_context += f"\nreport_id = file_info.get('report_id', 'No ID available')"
                additional_context += f"\n```"
                additional_context += f"\n\nThen include these ACTUAL values in your response, NOT placeholders."
        
        # Create a message from the risk agent to the reporting agent
        reporting_agent_message = ""
        if risk_type in latest_responses:
            risk_content = latest_responses[risk_type].content
            
            # Add additional context if available
            if additional_context:
                risk_content += additional_context
            
            # Create the message
            reporting_agent_message = self._make_message(
                risk_content,
                role=AuthorRole.ASSISTANT,
                name=risk_type
            )
        else:
            # If no risk agent response, create a placeholder directing to scheduler data
            scheduler_content = ""
            if SCHEDULER_AGENT in latest_responses:
                scheduler_content = f"See the scheduler output for relevant schedule data: {latest_responses[SCHEDULER_AGENT].content[:100]}..."

            reporting_agent_message = self._make_message(
                f"{risk_type} > Creating report based on available data. {scheduler_content}",
                role=AuthorRole.ASSISTANT,
                name=risk_type
            )

        # Add the message to the chat
        await self._add_chat_message_safe(chat, reporting_agent_message)

        print(f"--- {REPORTING_AGENT} turn starting ---")
        response = await self._invoke_agent_turn(
            chat,
            REPORTING_AGENT,
            timeout=420,
            cancellation_token=cancellation_token
        )

        if response:
            latest_responses[REPORTING_AGENT] = response
            print(f"{REPORTING_AGENT} responded with {len(response.content or '')} chars")
            await self._store_agent_output(
                session_id=session_id,
                agent_name=REPORTING_AGENT,
                agent_output=response.content,
                action="Comprehensive Report"
            )
        else:
            # The group chat produced nothing, so invoke the reporting agent
            # directly with the verdicts already collected.
            print("Reporting agent produced no response, trying direct invocation")
            try:
                conversation_id = self.chat_sessions[session_id]["conversation_id"]
                if await self.generate_report_directly(
                    session,
                    risk_type,
                    latest_responses,
                    conversation_id,
                    session_id,
                    "Generate comprehensive report"
                ):
                    print("Successfully generated report via direct invocation")
            except Exception as e:
                print(f"Error generating report directly: {e}")
                traceback.print_exc()

        return latest_responses.get(REPORTING_AGENT)

    def _format_specific_risk_response(self, latest_responses, risk_type):
        """Format the response for a specific risk query.
        
        Args:
            latest_responses: Dictionary of the latest responses from each agent
            risk_type: The risk agent type
            
        Returns:
            str: The formatted response
        """
        # If we have the reporting agent's response, use that
        if REPORTING_AGENT in latest_responses:
            # Clean the response to remove thinking logs and debug info
            report_response = self._clean_report_output(latest_responses[REPORTING_AGENT].content.replace("REPORTING_AGENT > ", ""))
            
            # Check if the report is substantial enough
            if len(report_response) > 200:
                return report_response
            else:
                # Fall back to risk agent's response if the report is too short
                if risk_type in latest_responses:
                    risk_response = latest_responses[risk_type].content.replace(f"{risk_type} > ", "")
                    return f"# {risk_type.replace('_AGENT', '').title()} Analysis\n\n{risk_response}"
                else:
                    # If no risk response, use scheduler response
                    if SCHEDULER_AGENT in latest_responses:
                        scheduler_response = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
                        return f"# Schedule Analysis\n\n{scheduler_response}\n\n*Note: Detailed risk analysis could not be generated at this time.*"
                    else:
                        return "I'm sorry, I couldn't complete the risk analysis at this time. Please try again."
        
        # If we have the risk agent's response but not the reporting agent's, use the risk agent's
        if risk_type in latest_responses:
            risk_response = latest_responses[risk_type].content.replace(f"{risk_type} > ", "")
            if SCHEDULER_AGENT in latest_responses:
                scheduler_response = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
                
                # Extract key information from scheduler response
                key_info = ""
                schedule_match = re.search(r'Equipment Comparison Table(.*?)(?=##|\Z)', scheduler_response, re.DOTALL)
                if schedule_match:
                    key_info = f"## Schedule Information\n\n{schedule_match.group(1).strip()}\n\n"
                
                return f"# {risk_type.replace('_AGENT', '').title()} Analysis\n\n{risk_response}\n\n{key_info}"
            else:
                return f"# {risk_type.replace('_AGENT', '').title()} Analysis\n\n{risk_response}"
        
        # If we only have the scheduler's response, use that with a note
        if SCHEDULER_AGENT in latest_responses:
            scheduler_response = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
            return f"# Schedule Analysis\n\n{scheduler_response}\n\n*Note: Detailed risk analysis could not be generated at this time.*"
        
        # If no responses were collected, provide a fallback
        return "I'm sorry, I couldn't analyze the specific risk at this time. Please try again."

    async def _process_comprehensive_risk_query(self, session, user_message, conversation_id, session_id,
                                                original_message, shipment_id=None, domains=None):
        """Process a comprehensive risk query using parallel execution.

        This is also the engine behind run_focused_pass: passing shipment_id
        and/or domains narrows an otherwise identical pass to one shipment
        and/or fewer risk lenses. Every step - scheduler, risk agent turns,
        finding extraction, escalation, reasoning trace, correlation,
        reporting, run lifecycle - is the same code path either way; only how
        much of the fleet and how many lenses get run changes.

        Args:
            session: The session data
            user_message: The formatted user message
            conversation_id: The conversation ID
            session_id: The session ID
            original_message: The original user message
            shipment_id: If given, the pass covers only this shipment instead
                of the whole fleet.
            domains: If given, only these risk agents take a turn instead of
                all three.
            
        Returns:
            dict: The response data
        """
        focused = shipment_id is not None or domains is not None
        print("Processing focused risk query" if focused else "Processing comprehensive risk query")
        
        # Get the parallel chat and cancellation token
        chat = session["parallel_chat"]
        cancellation_token = session.get("cancellation_token")
        
        # Dictionary to store latest responses from agents
        latest_responses = {}
        
        # The risk agents take the chat in turns, in this order
        risk_agents = domains or [POLITICAL_RISK_AGENT, TARIFF_RISK_AGENT, LOGISTICS_RISK_AGENT]

        shipment_ids, shipment_variances = self._pass_schedule_state()
        if shipment_id is not None:
            if shipment_id not in shipment_ids:
                return {
                    "status": "error",
                    "error": f"Unknown shipment_id {shipment_id!r}; known shipments: {shipment_ids}",
                    "conversation_id": conversation_id
                }
            shipment_ids = [shipment_id]

        run_id = None
        recorded_findings = []
        pass_status = "complete"

        try:
            # The run is opened inside the try so that anything which can throw
            # from here on is guaranteed to reach the finally that closes it.
            run_id = self._start_monitor_run(
                notes=(
                    f"Focused pass: {shipment_id} ({'/'.join(risk_agents)})"
                    if focused else "Comprehensive risk pass"
                )
            )

            # Add the user message to the chat
            await self._add_chat_message_safe(chat, user_message)

            # Step 1: Get scheduler response
            scheduler_response = await self._get_scheduler_response(
                chat, 
                latest_responses, 
                session_id, 
                cancellation_token
            )
            
            # Check for cancellation
            if cancellation_token and cancellation_token.done():
                pass_status = "failed"
                return {
                    "status": "cancelled",
                    "error": "Operation was cancelled",
                    "conversation_id": conversation_id
                }
            
            if SCHEDULER_AGENT in latest_responses:
                # Extract structured data for risk agents
                structured_data = self._extract_structured_data(latest_responses[SCHEDULER_AGENT].content)

                if shipment_id is not None:
                    # Narrow the payload every risk agent reads down to one
                    # shipment - the main token saving of a focused pass.
                    structured_data = self._narrow_structured_data(structured_data, shipment_id)

                # Use structured data for risk agents
                concise_message = f"""SCHEDULER_AGENT > ```json
{structured_data}
```"""
                
                # Replace the original message with the concise one
                latest_responses[SCHEDULER_AGENT].content = concise_message
                
                # Each risk agent takes a full turn on the shared chat
                await self._process_risk_agents_in_turn(
                    chat, 
                    risk_agents, 
                    latest_responses,
                    session_id, 
                    cancellation_token
                )
                
                # Check for cancellation
                if cancellation_token and cancellation_token.done():
                    pass_status = "failed"
                    return {
                        "status": "cancelled",
                        "error": "Operation was cancelled",
                        "conversation_id": conversation_id
                    }
                
                # Persist every risk agent's judgment before reporting
                recorded_findings = self._record_pass_findings(
                    run_id,
                    latest_responses,
                    shipment_ids,
                    shipment_variances
                )

                # A pass whose risk agents never spoke analysed nothing, no
                # matter how cleanly the rest of it ran. Recording that as a
                # complete pass is what let the previous failure look like a
                # successful sweep that simply found nothing.
                if not any(agent in latest_responses for agent in risk_agents):
                    pass_status = "failed"
                    print("WARNING: no risk agent produced a verdict in this pass")

                # Get reporting agent response
                await self._get_comprehensive_reporting_response(
                    chat, 
                    latest_responses, 
                    session_id, 
                    cancellation_token,
                    session,
                    conversation_id,
                    original_message
                )
            else:
                # If no scheduler response, fall back to standard processing
                print("No scheduler response, falling back to standard processing")
                pass_status = "failed"
                await self._process_with_timeout(
                    chat, 
                    latest_responses, 
                    180,  # 3 minutes timeout
                    cancellation_token
                )
            
            # Format the final response
            final_response = self._format_comprehensive_risk_response(latest_responses)
            
            return {
                "status": "success",
                "response": final_response,
                "conversation_id": conversation_id
            }
            
        except Exception as e:
            print(f"Error processing comprehensive risk query: {e}")
            traceback.print_exc()

            pass_status = "failed"

            # Try to recover with what we have
            if latest_responses:
                final_response = self._format_comprehensive_risk_response(latest_responses)
                return {
                    "status": "partial_success",
                    "response": final_response,
                    "conversation_id": conversation_id
                }
            else:
                return {
                    "status": "error",
                    "error": f"Failed to process comprehensive risk query: {str(e)}",
                    "conversation_id": conversation_id
                }
        finally:
            # Close the monitor run however the pass ended
            responded = [a for a in risk_agents if a in latest_responses]
            label = f"Focused pass on {shipment_id}" if focused else "Comprehensive pass"
            self._finish_monitor_run(
                run_id,
                shipments_checked=len(shipment_ids),
                items_promoted=sum(
                    1 for f in recorded_findings if f.get("status") == "escalated"
                ),
                status=pass_status,
                notes=(
                    f"{label}: {len(recorded_findings)} finding(s) recorded; "
                    f"{len(responded)}/{len(risk_agents)} risk agent(s) reported"
                    + (f" ({', '.join(responded)})" if responded else "")
                )
            )

    @staticmethod
    def _narrow_structured_data(structured_data, shipment_id):
        """Filters a scheduler handoff payload down to one shipment.

        Keeps the exact JSON contract every risk agent already parses; only
        equipmentItems is filtered, so a focused pass sends one shipment's
        worth of facts instead of the whole fleet's.
        """
        try:
            data = json.loads(structured_data)
        except Exception as e:
            print(f"Could not narrow structured data to {shipment_id}, sending it as-is: {e}")
            return structured_data

        items = data.get("equipmentItems") or []
        matching = [item for item in items if str(item.get("code")) == str(shipment_id)]
        if matching:
            data["equipmentItems"] = matching
        else:
            print(f"WARNING: shipment {shipment_id} not found in scheduler output, sending it unfiltered")
        return json.dumps(data, indent=2)

    async def run_focused_pass(self, shipment_id=None, domains=None, session_id=None):
        """Runs one shipment through one or two risk lenses on the real pipeline.

        This is the cheap, demo-sized pass: scheduler -> the chosen risk
        agent(s) -> finding extraction -> escalation policy -> reasoning
        trace -> correlation -> reporting, all through the exact same code
        _process_comprehensive_risk_query already runs for a full fleet
        sweep. Nothing about how a finding is scored or recorded is
        different; only the scope is narrower, which is what keeps the
        model-call count down for a live demo on a limited API budget.

        Args:
            shipment_id: Which shipment to analyze. Defaults to the shipment
                with the largest schedule variance (the most behind plan) in
                this pass's schedule read - the natural "most interesting"
                shipment for a demo.
            domains: Risk agent names to run, in order. Defaults to
                [LOGISTICS_RISK_AGENT, POLITICAL_RISK_AGENT].
            session_id: Reuses an existing initialized session if given,
                otherwise a temporary one is created and closed afterward.

        Returns:
            dict: The same shape process_message returns, plus
                shipment_id and domains for the caller's own logging.
        """
        domains = domains or [LOGISTICS_RISK_AGENT, POLITICAL_RISK_AGENT]
        valid_domains = {POLITICAL_RISK_AGENT, TARIFF_RISK_AGENT, LOGISTICS_RISK_AGENT}
        unknown = [d for d in domains if d not in valid_domains]
        if unknown:
            raise ValueError(f"Unknown risk domain(s): {unknown}; must be one of {sorted(valid_domains)}")

        all_shipment_ids, shipment_variances = self._pass_schedule_state()
        if not all_shipment_ids:
            return {"status": "error", "error": "No schedule data available for a focused pass"}

        if shipment_id is None:
            # Highest variance = furthest behind plan, i.e. the shipment a
            # demo most wants to show risk agents catching. A negative
            # variance means ahead of schedule, so this is a plain max, not
            # a max of absolute value.
            shipment_id = max(all_shipment_ids, key=lambda sid: shipment_variances.get(sid, float("-inf")))
        elif shipment_id not in all_shipment_ids:
            return {
                "status": "error",
                "error": f"Unknown shipment_id {shipment_id!r}; known shipments: {all_shipment_ids}"
            }

        owns_session = session_id is None
        session_id = session_id or f"focused-pass-{uuid.uuid4()}"

        if session_id not in self._processing_locks:
            self._processing_locks[session_id] = asyncio.Lock()

        print(
            f"Focused pass starting: shipment {shipment_id} through "
            f"{', '.join(d.replace('_AGENT', '') for d in domains)}"
        )

        focus_text = (
            f"Run a focused risk analysis on shipment {shipment_id} only, covering "
            f"{' and '.join(d.replace('_RISK_AGENT', '').title() for d in domains)} risk. "
            "Do not analyze any other shipment."
        )

        async with self._processing_locks[session_id]:
            try:
                session = await self._prepare_session(session_id)
                if "status" in session and session["status"] == "error":
                    return session

                conversation_id = session.get("conversation_id", str(uuid.uuid4()))
                model_deployment_name = session.get("model_deployment_name", "unknown")

                await self._log_user_query(conversation_id, session_id, focus_text)

                user_message = self._create_user_message(
                    focus_text, conversation_id, session_id, model_deployment_name
                )

                response = await self._process_comprehensive_risk_query(
                    session, user_message, conversation_id, session_id, focus_text,
                    shipment_id=shipment_id, domains=domains
                )
                response["shipment_id"] = shipment_id
                response["domains"] = domains

                await self._log_assistant_response(
                    conversation_id, session_id, focus_text, response.get("response", "")
                )

                return response
            except Exception as e:
                return await self._handle_process_message_error(e, session_id, focus_text, None)
            finally:
                await self._clean_up_after_processing(session_id)
                if owns_session:
                    try:
                        await self.close_session(session_id)
                    except Exception as e:
                        print(f"Error closing focused-pass session {session_id}: {e}")

    async def _process_risk_agents_in_parallel(self, chat, risk_agents, latest_responses, session_id, cancellation_token):
        """Kept for callers of the old name. See _process_risk_agents_in_turn."""
        return await self._process_risk_agents_in_turn(
            chat, risk_agents, latest_responses, session_id, cancellation_token
        )

    async def _process_risk_agents_in_turn(self, chat, risk_agents, latest_responses, session_id, cancellation_token):
        """Runs each risk agent, one full turn at a time, on the shared chat.

        These agents used to be launched together with asyncio.gather against a
        single AgentGroupChat. Only one of them could hold the chat's activity
        flag, so the other two died on entry with "Unable to proceed while
        another agent is active" and never produced a verdict to extract
        findings from. A chat is a single-threaded conversation; the agents take
        it in turns instead, which also lets each one read the previous
        agent's verdict.

        Args:
            chat: The chat object
            risk_agents: Risk agent names, in the order they should run
            latest_responses: Dictionary to store the latest responses
            session_id: The session ID
            cancellation_token: Cancellation token
        """
        # The scheduler payload goes in once, as the handoff every risk agent
        # reads, rather than once per agent as the parallel version did.
        await self._add_chat_message_safe(
            chat,
            self._make_message(
                latest_responses[SCHEDULER_AGENT].content,
                role=AuthorRole.ASSISTANT,
                name=SCHEDULER_AGENT
            )
        )

        for risk_agent in risk_agents:
            if cancellation_token is not None and cancellation_token.done():
                print(f"Skipping {risk_agent}: pass was cancelled")
                break

            print(f"--- {risk_agent} turn starting ---")
            response = await self._run_agent_turn_rate_limited(
                chat,
                risk_agent,
                timeout=420,
                cancellation_token=cancellation_token,
                on_message=self._risk_message_filter(risk_agent, session_id, latest_responses)
            )

            if not response:
                # The turn ended (timeout, or the group chat had nothing more
                # to give) before a reply cleared the interim-message filter.
                # That filter's job is to skip acknowledgements, not to throw
                # away a real verdict - if the agent's last stored message
                # actually carries one (a finding_json block, or is simply
                # long enough to be an analysis rather than a "still working"
                # note), use it rather than recording nothing for this agent.
                response = latest_responses.pop(f"{risk_agent}_interim", None)
                if response and self._looks_like_a_verdict(response.content):
                    print(f"{risk_agent}: no later reply arrived, using its last message as the verdict")
                else:
                    print(f"{risk_agent} produced no response")
                    continue

            latest_responses[risk_agent] = response
            print(f"{risk_agent} responded with {len(response.content or '')} chars")

            await self._store_agent_output(
                session_id=session_id,
                agent_name=risk_agent,
                agent_output=response.content,
                action="Complete Analysis"
            )

    def _risk_message_filter(self, risk_agent, session_id, latest_responses):
        """Builds the hook that skips a risk agent's interim replies.

        A risk agent often says "searching now, will provide the analysis"
        before its real verdict. Accepting that as the answer would hand the
        finding extractor a message with no risk judgment in it.
        """
        interim_markers = (
            "will provide", "analyzing", "working on",
            "processing", "searching", "retrieving"
        )
        # A thin first reply is skipped once, in case it is an acknowledgement.
        # It is only skipped once so a genuinely short verdict still lands
        # rather than being waited out until the turn times out.
        state = {"thin_replies_skipped": 0}

        async def on_message(response):
            content = response.content or ""
            lowered = content.lower()

            is_interim = len(content) < 500 and any(m in lowered for m in interim_markers)
            is_thin = len(content) <= 300 and state["thin_replies_skipped"] < 1

            if is_interim or is_thin:
                if is_thin and not is_interim:
                    state["thin_replies_skipped"] += 1
                print(f"{risk_agent} sent an interim message, still waiting for the verdict")
                latest_responses[f"{risk_agent}_interim"] = response
                await self._store_agent_output(
                    session_id=session_id,
                    agent_name=f"{risk_agent}_interim",
                    agent_output=content,
                    action="Interim Response"
                )
                return False

            return True

        return on_message

    @staticmethod
    def _looks_like_a_verdict(content):
        """True when text likely carries a risk verdict rather than a bare ack.

        A structured finding_json block is always trusted. Failing that, a
        reasonably long response is likely a real analysis the heuristic
        fallback in finding_extractor can still parse - the interim filter
        already keeps out short "still working" replies, so length alone is
        a decent signal once nothing shorter got through.
        """
        content = content or ""
        if "```finding_json" in content.lower():
            return True
        return len(content) >= 500

    async def _capture_political_risk_extras(self, risk_content, thread_id, session_id):
        """Stores the political agent's JSON payload and any citations."""
        if self.political_risk_json_plugin:
            try:
                result = self.political_risk_json_plugin.store_political_json_output_agent_event(
                    risk_content,
                    POLITICAL_RISK_AGENT,
                    self.chat_sessions[session_id]["conversation_id"],
                    session_id
                )
                print(f"Stored political risk JSON using plugin: {result}")
            except Exception as e:
                print(f"Error storing political risk JSON data: {e}")
                traceback.print_exc()
        else:
            print("Political risk JSON plugin not found")

        if not thread_id:
            return

        try:
            # Citations land on the thread a moment after the reply.
            await asyncio.sleep(1)
            citations = await self._get_citations_from_thread(thread_id)
            if citations:
                print(f"Found {len(citations)} citations in political risk response")
                if session_id in self.chat_sessions:
                    self.chat_sessions[session_id]['political_risk_citations'] = citations
                    print(f"Stored {len(citations)} citations in session {session_id}")
        except Exception as e:
            print(f"Error getting citations: {e}")
            traceback.print_exc()
    
    async def _get_comprehensive_reporting_response(self, chat, latest_responses, session_id, cancellation_token, session, conversation_id, original_message):
        """Get reporting agent response for comprehensive risk analysis.
        
        Args:
            chat: The chat object
            latest_responses: Dictionary to store the latest responses
            session_id: The session ID
            cancellation_token: Cancellation token
            session: The session data
            conversation_id: The conversation ID
            original_message: The original user message
        """
        print("--- REPORTING_AGENT turn starting ---")
        response = await self._invoke_agent_turn(
            chat,
            REPORTING_AGENT,
            timeout=420,
            cancellation_token=cancellation_token
        )

        if response:
            latest_responses[REPORTING_AGENT] = response
            print(f"{REPORTING_AGENT} responded with {len(response.content or '')} chars")
            return

        # The group chat produced nothing, so fall back to invoking the
        # reporting agent directly with the verdicts already collected.
        print("Reporting agent produced no response, trying direct invocation")
        try:
            recovered = await self.generate_report_directly(
                session,
                POLITICAL_RISK_AGENT,
                latest_responses,
                conversation_id,
                session_id,
                original_message
            )
            if recovered:
                print("Recovered the comprehensive report via direct invocation")
        except Exception as e:
            print(f"Error generating report directly: {e}")
            traceback.print_exc()
    
    def _format_comprehensive_risk_response(self, latest_responses):
        """Format the response for a comprehensive risk query.
        
        Args:
            latest_responses: Dictionary of the latest responses from each agent
            
        Returns:
            str: The formatted response
        """
        # If we have the reporting agent's response, use that as the primary content
        if REPORTING_AGENT in latest_responses:
            return latest_responses[REPORTING_AGENT].content.replace("REPORTING_AGENT > ", "")
        
        # If no reporting agent response, combine responses from individual risk agents
        risk_responses = []
        risk_agents = [POLITICAL_RISK_AGENT, TARIFF_RISK_AGENT, LOGISTICS_RISK_AGENT]
        
        for agent in risk_agents:
            if agent in latest_responses:
                risk_responses.append(latest_responses[agent].content.replace(f"{agent} > ", ""))
        
        if risk_responses:
            combined_response = "# Comprehensive Risk Analysis\n\n"
            
            # Add scheduler information if available
            if SCHEDULER_AGENT in latest_responses:
                scheduler_content = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
                combined_response += "## Schedule Analysis\n\n"
                
                # Extract key information from scheduler content
                json_match = re.search(r'```json\s*(.*?)\s*```', scheduler_content, re.DOTALL)
                if json_match:
                    try:
                        json_data = json.loads(json_match.group(1))
                        combined_response += "### Project Information\n\n"
                        
                        if "projectInfo" in json_data:
                            for project in json_data["projectInfo"]:
                                combined_response += f"- Project: {project.get('name', 'Unknown')}\n"
                                combined_response += f"- Location: {project.get('location', 'Unknown')}\n\n"
                        
                        combined_response += "### Equipment Items\n\n"
                        if "equipmentItems" in json_data and json_data["equipmentItems"]:
                            combined_response += "| Equipment Code | Equipment Name | Status | Variance |\n"
                            combined_response += "|---------------|----------------|--------|----------|\n"
                            for item in json_data["equipmentItems"]:
                                combined_response += f"| {item.get('code', 'N/A')} | {item.get('name', 'N/A')} | {item.get('status', 'N/A')} | {item.get('variance', 'N/A')} |\n"
                    except Exception as e:
                        print(f"Error parsing scheduler JSON: {e}")
            
            # Add individual risk sections
            for i, risk_response in enumerate(risk_responses):
                agent_name = risk_agents[i].replace("_AGENT", "").title()
                combined_response += f"\n## {agent_name} Analysis\n\n"
                
                # Extract key information from the risk response
                # Look for Executive Summary or Risk Table
                summary_match = re.search(r'Executive Summary[:\n]+(.*?)(?=##|\Z)', risk_response, re.DOTALL)
                if summary_match:
                    combined_response += "### Executive Summary\n\n"
                    combined_response += summary_match.group(1).strip() + "\n\n"
                
                # Look for risk table
                table_match = re.search(r'Risk Table[:\n]+(\|.*?(?=##|\Z))', risk_response, re.DOTALL)
                if table_match:
                    combined_response += "### Risk Table\n\n"
                    combined_response += table_match.group(1).strip() + "\n\n"
                
                # Look for recommendations
                recommendations_match = re.search(r'Recommendations[:\n]+(.*?)(?=##|\Z)', risk_response, re.DOTALL)
                if recommendations_match:
                    combined_response += "### Recommendations\n\n"
                    combined_response += recommendations_match.group(1).strip() + "\n\n"
            
            # Add overall conclusion
            combined_response += "\n## Overall Conclusion\n\n"
            combined_response += "This comprehensive analysis identifies various risks across schedule, political, tariff, and logistics domains. "
            combined_response += "Please review each section carefully and implement the recommended mitigation strategies to minimize potential impacts on project delivery."
            
            return combined_response
        
        # If no risk responses but we have scheduler data
        elif SCHEDULER_AGENT in latest_responses:
            scheduler_response = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
            return f"# Schedule Analysis\n\n{scheduler_response}\n\n*Note: Comprehensive risk analysis could not be completed at this time.*"
        
        # Fallback if no responses were collected
        return "I'm sorry, I couldn't complete the comprehensive risk analysis at this time. Please try again."
    
    async def _process_standard_query(self, session, user_message, is_schedule_related, conversation_id, session_id, original_message):
        """Process a standard (non-specific risk) query.
        
        Args:
            session: The session data
            user_message: The formatted user message
            is_schedule_related: Whether the query is schedule-related
            conversation_id: The conversation ID
            session_id: The session ID
            original_message: The original user message
            
        Returns:
            dict: The response data
        """
        print("Processing standard query")
        
        # Get the chat and cancellation token
        chat = session["chat"]
        cancellation_token = session.get("cancellation_token")
        
        # Dictionary to store latest responses from agents
        latest_responses = {}
        
        # Add the user message to the chat
        await self._add_chat_message_safe(chat, user_message)
        
        try:
            # Process the chat with timeout
            await self._process_with_timeout(
                chat, 
                latest_responses, 
                420,  # 6 minutes timeout
                cancellation_token
            )
            
            # If this is a schedule-related query, ensure we have appropriate data
            if is_schedule_related:
                await self._ensure_schedule_data(session, latest_responses, conversation_id, session_id, original_message)
            
            # Format the final response
            final_response = self._format_standard_response(latest_responses, is_schedule_related)
            
            return {
                "status": "success",
                "response": final_response,
                "conversation_id": conversation_id
            }
            
        except Exception as e:
            print(f"Error processing standard query: {e}")
            import traceback
            traceback.print_exc()
            
            # Try to recover with what we have
            if latest_responses:
                final_response = self._format_standard_response(latest_responses, is_schedule_related)
                return {
                    "status": "partial_success",
                    "response": final_response,
                    "conversation_id": conversation_id
                }
            else:
                return {
                    "status": "error",
                    "error": f"Failed to process query: {str(e)}",
                    "conversation_id": conversation_id
                }
    
    async def _ensure_schedule_data(self, session, latest_responses, conversation_id, session_id, original_message):
        """Ensure we have appropriate schedule data for a schedule-related query.
        
        Args:
            session: The session data
            latest_responses: Dictionary of the latest responses from each agent
            conversation_id: The conversation ID
            session_id: The session ID
            original_message: The original user message
        """
        if SCHEDULER_AGENT in latest_responses and (REPORTING_AGENT not in latest_responses or 
            (len(latest_responses.get(REPORTING_AGENT, ChatMessageContent(role=AuthorRole.ASSISTANT, content="")).content) < 100)):
            
            print("Reporting agent response missing or incomplete. Generating report from scheduler output...")
            
            try:
                # Get the scheduler content
                scheduler_content = latest_responses[SCHEDULER_AGENT].content
                
                # If the scheduler has actually performed analysis, create a report
                if "Executive Summary" in scheduler_content or "Equipment Comparison Table" in scheduler_content:
                    report = self._generate_report_from_scheduler(scheduler_content)
                    
                    # Create a response for the reporting agent
                    latest_responses[REPORTING_AGENT] = self._make_message(
                        report,
                        role=AuthorRole.ASSISTANT,
                        name=REPORTING_AGENT
                    )
                    
                    # Log this action
                    try:
                        self.logging_plugin.log_agent_event(
                            agent_name="SYSTEM",
                            action="Report Generation Assistance",
                            result_summary="Generated report from scheduler output due to reporting agent communication issues",
                            conversation_id=conversation_id,
                            session_id=session_id,
                            user_query=original_message,
                            agent_output=report
                        )
                    except Exception as e:
                        print(f"Error logging report generation assistance: {e}")
                
                # If scheduler has JSON data, use that to create a report
                elif "```json" in scheduler_content:
                    report = self._generate_report_from_json(scheduler_content)
                    latest_responses[REPORTING_AGENT] = self._make_message(
                        report,
                        role=AuthorRole.ASSISTANT,
                        name=REPORTING_AGENT
                    )
                
                # Otherwise, create a simple report
                else:
                    report = "REPORTING_AGENT > \n"
                    report += "# Schedule Analysis Summary\n\n"
                    report += "The scheduler has analyzed the equipment schedule data. However, due to communication limitations, a detailed report could not be generated at this time.\n\n"
                    report += "## Scheduler Analysis Output\n\n"
                    report += scheduler_content + "\n\n"
                    report += "## Next Steps\n\n"
                    report += "Please try again or contact the project management team for support with the schedule analysis."
                    
                    latest_responses[REPORTING_AGENT] = self._make_message(
                        report,
                        role=AuthorRole.ASSISTANT,
                        name=REPORTING_AGENT
                    )

            except Exception as e:
                print(f"Error trying to bridge gap between scheduler and reporting agents: {e}")
                import traceback
                traceback.print_exc()
    
    def _generate_report_from_scheduler(self, scheduler_content):
        """Generate a formatted report from scheduler output.
        
        Args:
            scheduler_content: The scheduler output content
            
        Returns:
            str: The formatted report
        """
        # Extract the key information from scheduler's output
        lines = scheduler_content.split('\n')
        report_sections = {
            "executive_summary": "",
            "high_risk": "",
            "medium_risk": "",
            "low_risk": "",
            "on_track": ""
        }
        
        current_section = None
        in_table = False
        
        for line in lines:
            if "Executive Summary" in line:
                current_section = "executive_summary"
            elif "High Risk Items" in line:
                current_section = "high_risk"
            elif "Medium Risk Items" in line:
                current_section = "medium_risk"
            elif "Low Risk Items" in line:
                current_section = "low_risk"
            elif "On-Track Items" in line:
                current_section = "on_track"
            elif "|" in line and "Equipment Code" in line:
                in_table = True
            elif in_table and "|" not in line:
                in_table = False
                current_section = None
            
            if current_section and not in_table:
                report_sections[current_section] += line + "\n"
        
        # Create a formatted report
        report = "REPORTING_AGENT > \n"
        report += "# Equipment Schedule Risk Report\n\n"
        
        # Add executive summary
        if report_sections["executive_summary"].strip():
            report += "## Executive Summary\n"
            report += report_sections["executive_summary"].strip() + "\n\n"
        
        # Add risk items
        for risk_level in ["high_risk", "medium_risk", "low_risk"]:
            if report_sections[risk_level].strip():
                level_name = risk_level.replace("_", " ").title()
                report += f"## {level_name} Items\n"
                report += report_sections[risk_level].strip() + "\n\n"
        
        # Add recommendations based on findings
        report += "## Recommendations\n\n"
        report += "Based on the analysis:\n"
        
        if "High Risk" in scheduler_content:
            report += "- **For high-risk items**: Immediate escalation to management and suppliers required\n"
        if "Medium Risk" in scheduler_content:
            report += "- **For medium-risk items**: Increase monitoring frequency and prepare contingency plans\n"
        if "Low Risk" in scheduler_content:
            report += "- **For low-risk items**: Continue regular monitoring according to standard procedures\n"
        
        report += "\n## Next Steps\n\n"
        report += "1. Review all identified risks with project stakeholders\n"
        report += "2. Implement recommended mitigation actions\n"
        report += "3. Update tracking mechanisms to monitor progress\n"
        report += "4. Schedule follow-up reviews for high and medium risk items\n\n"
        
        report += "## Conclusion\n\n"
        report += "This report provides a comprehensive view of the current equipment schedule status and associated risks. Immediate attention is recommended for all high-risk items to prevent potential project delays."
        
        return report
    
    def _generate_report_from_json(self, scheduler_content):
        """Generate a report from JSON data in scheduler output.
        
        Args:
            scheduler_content: The scheduler output content with JSON data
            
        Returns:
            str: The formatted report
        """
        # Try to extract JSON data
        json_match = re.search(r'```json\s*(.*?)\s*```', scheduler_content, re.DOTALL)
        if json_match:
            try:
                json_data = json.loads(json_match.group(1))
                
                # Generate a report based on the JSON data
                report = "REPORTING_AGENT > \n"
                report += "# Schedule Analysis With Risk Focus\n\n"
                report += "## Project Information\n\n"
                
                # Add project information
                if "projectInfo" in json_data:
                    for project in json_data["projectInfo"]:
                        report += f"- **Project Name**: {project.get('name', 'Unknown')}\n"
                        report += f"- **Location**: {project.get('location', 'Unknown')}\n\n"
                
                # Add manufacturing locations
                if "manufacturingLocations" in json_data and json_data["manufacturingLocations"]:
                    report += "## Manufacturing Locations\n\n"
                    for location in json_data["manufacturingLocations"]:
                        report += f"- {location}\n"
                    report += "\n"
                
                # Add shipping and receiving ports
                if "shippingPorts" in json_data or "receivingPorts" in json_data:
                    report += "## Shipping Routes\n\n"
                    
                    if json_data.get("shippingPorts"):
                        report += "**Shipping Ports**:\n"
                        for port in json_data["shippingPorts"]:
                            report += f"- {port}\n"
                        report += "\n"
                        
                    if json_data.get("receivingPorts"):
                        report += "**Receiving Ports**:\n"
                        for port in json_data["receivingPorts"]:
                            report += f"- {port}\n"
                        report += "\n"
                
                # Add equipment details
                if "equipmentItems" in json_data and json_data["equipmentItems"]:
                    report += "## Equipment Status\n\n"
                    report += "| Equipment Code | Equipment Name | Status | Variance (days) |\n"
                    report += "|---------------|----------------|--------|----------------|\n"
                    for item in json_data["equipmentItems"]:
                        report += f"| {item.get('code', 'N/A')} | {item.get('name', 'N/A')} | {item.get('status', 'N/A')} | {item.get('variance', 'N/A')} |\n"
                    report += "\n"
                
                # Add risk assessment
                report += "## Risk Assessment\n\n"
                report += "### Schedule Risk Assessment\n\n"
                
                # Determine overall risk level based on the equipment items
                high_risk_items = []
                medium_risk_items = []
                low_risk_items = []
                
                if "equipmentItems" in json_data:
                    for item in json_data["equipmentItems"]:
                        variance = item.get('variance', 0)
                        if isinstance(variance, str):
                            try:
                                variance = int(variance)
                            except ValueError:
                                variance = 0
                        
                        if variance > 7:
                            high_risk_items.append(item)
                        elif variance > 0:
                            medium_risk_items.append(item)
                        else:
                            low_risk_items.append(item)
                
                # Add risk summary
                report += f"Based on the schedule data:\n\n"
                report += f"- **High Risk Items**: {len(high_risk_items)} (more than 7 days late)\n"
                report += f"- **Medium Risk Items**: {len(medium_risk_items)} (1-7 days late)\n"
                report += f"- **Low Risk Items**: {len(low_risk_items)} (on time or early)\n\n"
                
                # Add recommendations
                report += "## Recommendations\n\n"
                report += "1. **Review Late Deliveries**: Focus on equipment items that are behind schedule\n"
                report += "2. **Monitor Supply Chain**: Establish weekly check-ins with suppliers\n"
                report += "3. **Prepare Contingency Plans**: Especially for items with high variance\n"
                report += "4. **Document Risk Management**: Keep all stakeholders informed\n\n"
                
                report += "## Conclusion\n\n"
                report += "This analysis provides an overview of the current equipment schedule status and potential risks. Regular monitoring and proactive management are recommended to ensure timely project completion."
                
                return report
                
            except Exception as e:
                print(f"Error generating report from JSON: {e}")
        
        # Fallback to a simple report
        report = "REPORTING_AGENT > \n"
        report += "# Schedule Analysis Summary\n\n"
        report += "The data shows equipment schedule information for Project A located in Singapore, with manufacturing in Germany and shipping to Singapore and Penang Port.\n\n"
        report += "## Equipment Status\n\n"
        report += "Based on the available data, there are three LV Switchgear equipment items with varying delivery statuses:\n\n"
        report += "- Some items are ahead of schedule\n"
        report += "- Some items are behind schedule\n\n"
        report += "## Recommendations\n\n"
        report += "1. Monitor any late deliveries closely\n"
        report += "2. Establish regular communication with suppliers\n"
        report += "3. Prepare contingency plans for potential delays\n"
        report += "4. Review schedule adherence metrics weekly\n\n"
        report += "## Next Steps\n\n"
        report += "For more detailed analysis, consider requesting specific risk analyses for political, tariff, or logistics risks."
        
        return report
    
    def _format_standard_response(self, latest_responses, is_schedule_related):
        """Format the response for a standard query with improved clean-up.
        
        Args:
            latest_responses: Dictionary of the latest responses from each agent
            is_schedule_related: Whether the query is schedule-related
            
        Returns:
            str: The formatted response
        """
        # For schedule-related queries
        if is_schedule_related:
            # Check if we have both scheduler and reporting responses
            if SCHEDULER_AGENT in latest_responses and REPORTING_AGENT in latest_responses:
                # Use the reporting agent's response as the primary content
                report_response = latest_responses[REPORTING_AGENT].content.replace("REPORTING_AGENT > ", "")
                
                # Clean up the response to remove thinking logs and log calls
                report_response = self._clean_report_output(report_response)
                
                # Ensure report format is correct
                if "Report Generated Successfully" in report_response:
                    # Make sure the download info is properly formatted
                    if "Download URL: " in report_response and "Filename: " in report_response:
                        return report_response
                    else:
                        # Fix the formatting
                        return self._fix_report_file_information(report_response)
                
                # Check if the report is substantial enough
                if len(report_response) > 200:  # Arbitrary threshold for a meaningful report
                    return report_response
                else:
                    # Fall back to combining both if the report seems too short
                    scheduler_response = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
                    return f"# Schedule Analysis Report\n\n{report_response}\n\n## Additional Details\n{scheduler_response}"
            
            # If we only have scheduler response but not reporting
            elif SCHEDULER_AGENT in latest_responses:
                scheduler_response = latest_responses[SCHEDULER_AGENT].content.replace("SCHEDULER_AGENT > ", "")
                return f"# Schedule Analysis\n\n{scheduler_response}\n\n*Note: The detailed report could not be generated at this time.*"
            
            # If we only have reporting response but not scheduler
            elif REPORTING_AGENT in latest_responses:
                report_response = latest_responses[REPORTING_AGENT].content.replace("REPORTING_AGENT > ", "")
                report_response = self._clean_report_output(report_response)
                
                # Ensure report format is correct
                if "Report Generated Successfully" in report_response:
                    # Make sure the download info is properly formatted
                    if "Download URL: " in report_response and "Filename: " in report_response:
                        return report_response
                    else:
                        # Fix the formatting
                        return self._fix_report_file_information(report_response)
                return report_response
        
        # For general queries
        if latest_responses:
            # Get the last agent's response
            last_agent = list(latest_responses.keys())[-1]
            response = latest_responses[last_agent].content.replace(f"{last_agent} > ", "")
            
            # If this is a reporting agent response, clean it up
            if last_agent == REPORTING_AGENT:
                response = self._clean_report_output(response)
                
            return response
        
        # If no responses were collected, provide a fallback
        if is_schedule_related:
            return "I'm sorry, I couldn't analyze the schedule data at this time due to system limitations. Please try again in a few minutes."
        else:
            return "I'm sorry, I couldn't process your request at this time. Please try again in a moment."

    def _clean_report_output(self, report_content):
        """Clean up report output to remove thinking logs and log calls.
        
        Args:
            report_content: The report content
            
        Returns:
            str: The cleaned report content
        """
        # Remove log_agent_thinking call blocks
        cleaned = re.sub(r'```\s*Agent Name:.*?```', '', report_content, flags=re.DOTALL)
        
        # Remove thought process explanation
        cleaned = re.sub(r'\*\*Step \d+:.*?Stage\*\*.*?(?=\*\*Step|\*\*Comprehensive|\Z)', '', cleaned, flags=re.DOTALL)
        
        # Remove parameter setup section
        cleaned = re.sub(r'\*\*Parameter Setup\*\*.*?(?=\*\*Step|\*\*Comprehensive|\Z)', '', cleaned, flags=re.DOTALL)
        
        # Remove any remaining step headers
        cleaned = re.sub(r'\*\*Step \d+:.*?\*\*', '', cleaned)
        
        # Remove phrases about saving the report
        cleaned = re.sub(r'Saving report now\.\.\.', '', cleaned)
        cleaned = re.sub(r'Attempting to save the report.*?(?=\n\n|\Z)', '', cleaned, flags=re.DOTALL)
        
        # Fix any double spacing from removed content
        cleaned = re.sub(r'\n\s*\n\s*\n', '\n\n', cleaned)
        
        # Ensure report starts with Comprehensive Risk Report if not already
        if not re.search(r'^\s*#\s*Comprehensive Risk Report', cleaned, re.MULTILINE):
            if "Executive Summary" in cleaned and not "Comprehensive Risk Report" in cleaned[:200]:
                cleaned = "\nHere the Comprehensive Risk Report to describe the risk\n\n" + cleaned
        
        return cleaned.strip()

    def _fix_report_file_information(self, report_content):
        """Fix report file information formatting.
        
        Args:
            report_content: The report content
            
        Returns:
            str: The report content with fixed file information
        """
        try:
            # Extract the main report content
            main_content = report_content.split("Report Generated Successfully")[0].strip()
            
            # Extract file information
            filename_match = re.search(r'Filename:\s*([^\n]+)', report_content)
            download_url_match = re.search(r'Download URL:\s*([^\n]+)', report_content)
            report_id_match = re.search(r'Report ID:\s*([^\n]+)', report_content)
            
            if filename_match and download_url_match:
                # Create properly formatted file information
                file_info = "\n\n📄 Report Generated Successfully\n\n"
                file_info += f"Filename: {filename_match.group(1).strip()}\n"
                file_info += f"Download URL: {download_url_match.group(1).strip()}\n"
                
                if report_id_match:
                    file_info += f"Report ID: {report_id_match.group(1).strip()}\n"
                
                # Return the fixed report content
                return main_content + file_info
            else:
                # If we can't extract the file information, return the original content
                return report_content
        except Exception as e:
            print(f"Error fixing report file information: {e}")
            return report_content

    async def _log_assistant_response(self, conversation_id, session_id, message, response):
        """Log the assistant's response.
        
        Args:
            conversation_id: The conversation ID
            session_id: The session ID
            message: The original user message
            response: The assistant's response
        """
        try:
            self.logging_plugin.log_agent_event(
                agent_name="Chatbot",
                action="Assistant Response",
                result_summary="Generated combined response to user query",
                conversation_id=conversation_id,
                session_id=session_id,
                user_query=message,
                agent_output=response
            )
        except Exception as e:
            print(f"Error logging assistant response: {e}")
    
    async def _handle_process_message_error(self, error, session_id, message, conversation_id=None):
        """Handle errors in process_message.
        
        Args:
            error: The error
            session_id: The session ID
            message: The user message
            conversation_id: The conversation ID
            
        Returns:
            dict: The error response
        """
        print(f"Error processing message: {error}")
        import traceback
        traceback.print_exc()
        
        # Log error
        try:
            self.logging_plugin.log_agent_event(
                agent_name="Chatbot",
                action="Message Error",
                result_summary=f"Error processing message: {str(error)}",
                conversation_id=conversation_id,
                session_id=session_id,
                user_query=message
            )
        except Exception as log_error:
            print(f"Failed to log error: {log_error}")
        
        return {
            "status": "error",
            "error": str(error),
            "conversation_id": conversation_id
        }
    
    async def _clean_up_after_processing(self, session_id):
        """Clean up after processing a message.
        
        Args:
            session_id: The session ID
        """
        # Clean up any processing locks for sessions that no longer exist
        async with self._session_lock:
            if session_id not in self.chat_sessions and session_id in self._processing_locks:
                del self._processing_locks[session_id]
                
        # Cancel and clean up any tasks that might still be running
        if session_id in self._session_tasks:
            tasks_to_cancel = self._session_tasks[session_id].copy()
            for task in tasks_to_cancel:
                if not task.done():
                    task.cancel()
            # Wait for a brief moment to allow tasks to clean up
            if tasks_to_cancel:
                try:
                    await asyncio.sleep(0.1)
                except asyncio.CancelledError:
                    pass
    
    def cleanup_resources():
        """Clean up any resources when the app is done."""
        print("Running cleanup_resources...")
        
        if "chatbot_manager" in st.session_state:
            chatbot_manager = st.session_state.chatbot_manager
            
            # For the main thread in Streamlit, we need to use nest_asyncio
            import nest_asyncio
            nest_asyncio.apply()
            
            # Get or create event loop
            try:
                loop = asyncio.get_event_loop()
                if loop.is_closed():
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
            
            try:
                # Get all active session IDs
                if hasattr(chatbot_manager, 'chat_sessions'):
                    session_ids = list(chatbot_manager.chat_sessions.keys())
                    
                    # Run cleanup for each session synchronously
                    for session_id in session_ids:
                        print(f"Cleaning up session {session_id}")
                        result = loop.run_until_complete(
                            chatbot_manager.close_session(session_id)
                        )
                        print(f"Session {session_id} cleanup result: {result}")
                    
                # Also run the general cleanup
                if hasattr(chatbot_manager, 'cleanup_all_sessions'):
                    print("Running general cleanup_all_sessions")
                    loop.run_until_complete(chatbot_manager.cleanup_all_sessions())
                    
            except Exception as e:
                print(f"Error during cleanup: {e}")
                import traceback
                traceback.print_exc()
                
            print("Resources cleaned up")
        else:
            print("No chatbot_manager in session state to clean up")

    async def close_session(self, session_id):
        """Properly closes a chat session and all associated resources.
        
        Args:
            session_id: The session ID
            
        Returns:
            bool: True if session was closed successfully
        """
        print(f"Closing session {session_id}...")
        session = None
        
        # First, mark the session as closing to prevent new operations
        async with self._session_lock:
            if session_id not in self.chat_sessions:
                print(f"Session {session_id} not found, nothing to close")
                return False
                
            session = self.chat_sessions[session_id]
            session["closing"] = True
            print(f"Session {session_id} marked as closing")
        
        # Set a timeout for closing resources
        close_timeout = 20  # seconds
        
        try:
            # Cancel any pending tasks first
            if session_id in self._session_tasks:
                tasks_to_cancel = self._session_tasks[session_id].copy()
                for task in tasks_to_cancel:
                    if not task.done():
                        task.cancel()
                        print(f"Cancelled task for session {session_id}")
                        
                # Wait briefly for tasks to cancel
                if tasks_to_cancel:
                    try:
                        await asyncio.wait(tasks_to_cancel, timeout=1.0)
                        print(f"Waited for tasks to cancel in session {session_id}")
                    except Exception as e:
                        print(f"Error waiting for tasks to cancel in session {session_id}: {e}")
                        
                # Clear the task list
                self._session_tasks[session_id] = []
                print(f"Cleared task list for session {session_id}")
            
            # Cancel the cancellation token if it exists
            if "cancellation_token" in session and not session["cancellation_token"].done():
                session["cancellation_token"].set_result(True)
                print(f"Set cancellation token for session {session_id}")
            
            # Close chat resources
            if "chat" in session:
                chat = session["chat"]
                
                # Reset chat activity
                await self.reset_chat_activity(chat)
                print(f"Reset chat activity for session {session_id}")
                
                # Forcefully terminate if needed
                if hasattr(chat, 'termination_strategy') and hasattr(chat.termination_strategy, '_already_terminated'):
                    if not chat.termination_strategy._already_terminated:
                        chat.termination_strategy._already_terminated = True
                        print(f"Forcefully set termination flag for session {session_id}")
            
            # Close client and credential
            if "client" in session:
                try:
                    client = session["client"]
                    # Check if it has a close method that's async
                    if hasattr(client, 'close') and callable(client.close):
                        if asyncio.iscoroutinefunction(client.close):
                            try:
                                await asyncio.wait_for(client.close(), timeout=close_timeout)
                                print(f"Closed client for session {session_id}")
                            except asyncio.TimeoutError:
                                print(f"Timeout closing client for session {session_id}")
                        else:
                            client.close()
                            print(f"Closed client (sync) for session {session_id}")
                except Exception as e:
                    print(f"Error closing client for session {session_id}: {e}")
            
            # Close the credential if it exists
            if "credential" in session:
                try:
                    credential = session["credential"]
                    if hasattr(credential, 'close') and callable(credential.close):
                        if asyncio.iscoroutinefunction(credential.close):
                            try:
                                await asyncio.wait_for(credential.close(), timeout=close_timeout)
                                print(f"Closed credential for session {session_id}")
                            except asyncio.TimeoutError:
                                print(f"Timeout closing credential for session {session_id}")
                        else:
                            credential.close()
                            print(f"Closed credential (sync) for session {session_id}")
                except Exception as e:
                    print(f"Error closing credential for session {session_id}: {e}")
        
        except Exception as e:
            print(f"Error during session cleanup for {session_id}: {e}")
            import traceback
            traceback.print_exc()
        
        finally:
            # Always delete the session and its processing lock regardless of errors
            print(f"Removing session {session_id} from tracking dictionaries")
            async with self._session_lock:
                if session_id in self.chat_sessions:
                    del self.chat_sessions[session_id]
                    print(f"Removed session {session_id} from chat_sessions")
                
                # Also clean up the processing lock if it exists
                if session_id in self._processing_locks:
                    del self._processing_locks[session_id]
                    print(f"Removed session {session_id} from processing_locks")
                    
                # Clean up session tasks if they exist
                if session_id in self._session_tasks:
                    del self._session_tasks[session_id]
                    print(f"Removed session {session_id} from session_tasks")
            
            # Force garbage collection
            import gc
            gc.collect()
            print(f"Forced garbage collection after closing session {session_id}")
        
        print(f"Session {session_id} closed successfully")
        return True

    async def _close_chat_resources(self, session, session_id, close_timeout):
        """Close chat-related resources.
        
        Args:
            session: The session data
            session_id: The session ID
            close_timeout: Timeout for closing operations
        """
        # Check if there are any tasks still running in the chat
        if "chat" in session and hasattr(session["chat"], "_current_chat_task") and session["chat"]._current_chat_task is not None:
            try:
                session["chat"]._current_chat_task.cancel()
                await asyncio.sleep(0.1)  # Brief pause to allow cancellation to process
            except Exception as e:
                print(f"Error cancelling chat task for session {session_id}: {e}")
        
        # Similarly for parallel chat
        if "parallel_chat" in session and hasattr(session["parallel_chat"], "_current_chat_task") and session["parallel_chat"]._current_chat_task is not None:
            try:
                session["parallel_chat"]._current_chat_task.cancel()
                await asyncio.sleep(0.1)  # Brief pause to allow cancellation to process
            except Exception as e:
                print(f"Error cancelling parallel chat task for session {session_id}: {e}")
        
        # Close any HTTP client sessions that might be open in the agents
        if "chat" in session:
            try:
                chat = session["chat"]
                # Check each agent in the chat
                if hasattr(chat, 'agents'):
                    for agent in chat.agents:
                        if hasattr(agent, 'client') and hasattr(agent.client, '_session'):
                            try:
                                await asyncio.wait_for(agent.client._session.close(), timeout=close_timeout)
                                print(f"Closed HTTP session for agent {agent.name}")
                            except asyncio.TimeoutError:
                                print(f"Timeout closing HTTP session for agent {agent.name}")
                            except Exception as e:
                                print(f"Error closing HTTP session for agent {agent.name}: {e}")
            except Exception as e:
                print(f"Error closing agent HTTP sessions: {e}")
    
    async def _close_client_resources(self, session, session_id, close_timeout):
        """Close client and credential resources.
        
        Args:
            session: The session data
            session_id: The session ID
            close_timeout: Timeout for closing operations
        """
        # Close the client if it exists
        if "client" in session:
            try:
                client = session["client"]
                # Check if it has a close method that's async
                if hasattr(client, 'close') and callable(client.close):
                    if asyncio.iscoroutinefunction(client.close):
                        try:
                            await asyncio.wait_for(client.close(), timeout=close_timeout)
                        except asyncio.TimeoutError:
                            print(f"Timeout closing client for session {session_id}")
                    else:
                        client.close()
                    print(f"Closed client for session {session_id}")
            except Exception as e:
                print(f"Error closing client for session {session_id}: {e}")
        
        # Close the credential if it exists
        if "credential" in session:
            try:
                credential = session["credential"]
                if hasattr(credential, 'close') and callable(credential.close):
                    if asyncio.iscoroutinefunction(credential.close):
                        try:
                            await asyncio.wait_for(credential.close(), timeout=close_timeout)
                        except asyncio.TimeoutError:
                            print(f"Timeout closing credential for session {session_id}")
                    else:
                        credential.close()
                    print(f"Closed credential for session {session_id}")
            except Exception as e:
                print(f"Error closing credential for session {session_id}: {e}")
    
    async def _delete_session_resources(self, session_id):
        """Delete session resources from tracking dictionaries.
        
        Args:
            session_id: The session ID
        """
        async with self._session_lock:
            session = self.chat_sessions.pop(session_id, None)

            # The chat turn locks are keyed by chat identity, so they go when
            # the chats they guard do.
            for key in ("chat", "parallel_chat"):
                chat = (session or {}).get(key)
                if chat is not None:
                    self._chat_locks.pop(id(chat), None)

            # Also clean up the processing lock if it exists
            if session_id in self._processing_locks:
                del self._processing_locks[session_id]
                
            # Clean up session tasks if they exist
            if session_id in self._session_tasks:
                del self._session_tasks[session_id]

    async def _get_citations_from_thread(self, thread_id):
        """Get citations from a thread.
        
        Args:
            thread_id: The conversation thread ID
        
        Returns:
            list: List of citation dictionaries
        """
        try:
            # Get the project client
            from config.settings import get_project_client
            project_client = get_project_client()
            
            if not project_client:
                print("Failed to get project client")
                return []
            
            # Get the response message from the thread
            response_messages = project_client.agents.list_messages(thread_id=thread_id)
            response_message = response_messages.get_last_message_by_role("assistant")
            
            if not response_message:
                print("No response message found")
                return []
            
            # Extract citations
            citations = []
            if hasattr(response_message, 'url_citation_annotations') and response_message.url_citation_annotations:
                for annotation in response_message.url_citation_annotations:
                    citation = {
                        "title": annotation.url_citation.title,
                        "url": annotation.url_citation.url,
                        "source": "Web Search"  # Default source name
                    }
                    citations.append(citation)
            
            return citations
            
        except Exception as e:
            print(f"Error getting citations from thread: {e}")
            import traceback
            traceback.print_exc()
            return []