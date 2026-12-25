"""Deterministic mock BaseLlm for offline demos, CI integration tests, and trajectory evals."""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import PrivateAttr


def _extract_last_tool_responses(llm_request: LlmRequest) -> list[types.FunctionResponse]:
    responses: list[types.FunctionResponse] = []
    for content in llm_request.contents or []:
        for part in content.parts or []:
            if part.function_response is not None:
                responses.append(part.function_response)
    return responses


def _extract_all_text(llm_request: LlmRequest) -> str:
    chunks: list[str] = []
    for content in llm_request.contents or []:
        for part in content.parts or []:
            if part.text:
                chunks.append(part.text)
    return "\n".join(chunks)


def _extract_initial_user_text(llm_request: LlmRequest) -> str:
    for content in llm_request.contents or []:
        if content.role == "user":
            texts = [p.text for p in (content.parts or []) if p.text]
            if texts:
                return "\n".join(texts)
    return ""


def _extract_latest_user_text(llm_request: LlmRequest) -> str:
    for content in reversed(llm_request.contents or []):
        if content.role == "user":
            texts = [p.text for p in (content.parts or []) if p.text]
            if texts:
                return "\n".join(texts)
    return ""


def _make_function_call_response(
    name: str,
    args: dict[str, Any],
    call_id: str,
) -> LlmResponse:
    return LlmResponse(
        content=types.Content(
            role="model",
            parts=[
                types.Part(
                    function_call=types.FunctionCall(
                        id=call_id,
                        name=name,
                        args=args,
                    )
                )
            ],
        ),
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=120,
            candidates_token_count=35,
            total_token_count=155,
        ),
    )


def _make_text_response(text: str) -> LlmResponse:
    return LlmResponse(
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=text)],
        ),
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=180,
            candidates_token_count=90,
            total_token_count=270,
        ),
    )


class DeterministicTravelMockLlm(BaseLlm):
    """Rule-driven BaseLlm exercising real ADK Runners, Tools, Parallel/Loop agents offline."""

    model: str = "mock-gemini-2.5-flash"
    _call_counter: int = PrivateAttr(default=0)

    def _next_call_id(self, prefix: str) -> str:
        self._call_counter += 1
        return f"{prefix}_{self._call_counter}"

    @staticmethod
    def _system_instruction_text(llm_request: LlmRequest) -> str:
        cfg = llm_request.config
        if cfg is None or cfg.system_instruction is None:
            return ""
        if isinstance(cfg.system_instruction, str):
            return cfg.system_instruction
        if isinstance(cfg.system_instruction, types.Content):
            return "\n".join(p.text or "" for p in (cfg.system_instruction.parts or []))
        return str(cfg.system_instruction)

    @staticmethod
    def _detect_destination(text: str) -> str:
        lower = text.lower()
        for city in ("kyoto", "lisbon", "singapore", "banff"):
            if city in lower:
                return city
        if "atlantis" in lower:
            return "Atlantis"
        return "kyoto"

    @staticmethod
    def _detect_budget(text: str) -> float:
        match = re.search(r"\$\s*([0-9][0-9,]*)", text)
        if match:
            return float(match.group(1).replace(",", ""))
        return 3000.0

    @staticmethod
    def _detect_nights(text: str) -> int:
        match = re.search(r"(\d+)\s*[- ]?night", text.lower())
        return int(match.group(1)) if match else 4

    @staticmethod
    def _detect_travelers(text: str) -> int:
        match = re.search(r"for\s+(\d+)", text.lower())
        return int(match.group(1)) if match else 2

    @staticmethod
    def _detect_origin(text: str) -> str:
        for airport in ("SFO", "LAX", "JFK"):
            if airport in text.upper():
                return airport
        return "SFO"

    async def generate_content_async(
        self,
        llm_request: LlmRequest,
        stream: bool = False,
    ) -> AsyncGenerator[LlmResponse, None]:
        del stream
        sys_inst = self._system_instruction_text(llm_request)
        all_text = _extract_all_text(llm_request)
        user_text = _extract_latest_user_text(llm_request)
        tool_resps = _extract_last_tool_responses(llm_request)
        called_names = [r.name for r in tool_resps]

        # 1. Flight Research Specialist
        if "Flight & FX Specialist" in sys_inst:
            dest = self._detect_destination(all_text)
            origin = self._detect_origin(all_text)
            if "search_flights" not in called_names:
                yield _make_function_call_response(
                    "search_flights",
                    {"destination": dest, "origin": origin},
                    self._next_call_id("fl"),
                )
                return
            yield _make_text_response(
                f"Flight options retrieved for {dest.title()} from {origin}. "
                "Top options: SYN-KY-101 ($780) and SYN-KY-102 ($940) for Kyoto; "
                "SYN-LI-101 ($560) for Lisbon; SYN-SG-102 ($695) for Singapore; "
                "SYN-BF-101 ($340) for Banff."
            )
            return

        # 2. Lodging & Activity Research Specialist
        if "Lodging & Experiences Specialist" in sys_inst:
            dest = self._detect_destination(all_text)
            if "search_hotels" not in called_names:
                yield _make_function_call_response(
                    "search_hotels",
                    {"destination": dest},
                    self._next_call_id("htl"),
                )
                return
            if "search_activities" not in called_names:
                yield _make_function_call_response(
                    "search_activities",
                    {"destination": dest},
                    self._next_call_id("act"),
                )
                return
            yield _make_text_response(
                f"Hotels and activities gathered for {dest.title()} with budget, midrange, "
                "and luxury tiers ready for itinerary synthesis."
            )
            return

        # 3. Itinerary Planner (Maker inside LoopAgent)
        if "Itinerary Architect" in sys_inst:
            prompt_text = _extract_initial_user_text(llm_request) or all_text
            dest = self._detect_destination(prompt_text)
            nights = self._detect_nights(prompt_text)
            travelers = self._detect_travelers(prompt_text)
            budget = self._detect_budget(prompt_text)
            needs_revision = "REVISION_REQUIRED" in sys_inst or "over budget" in sys_inst.lower()

            defaults = {
                "kyoto": (
                    "SYN-KY-102" if not needs_revision else "SYN-KY-101",
                    "HTL-KY-03" if not needs_revision else "HTL-KY-01",
                    ["ACT-KY-01", "ACT-KY-02", "ACT-KY-05"],
                    "midrange" if not needs_revision else "budget",
                ),
                "lisbon": (
                    "SYN-LI-101",
                    "HTL-LI-02" if not needs_revision else "HTL-LI-01",
                    ["ACT-LI-01", "ACT-LI-03"],
                    "midrange" if not needs_revision else "budget",
                ),
                "singapore": (
                    "SYN-SG-102",
                    "HTL-SG-02" if not needs_revision else "HTL-SG-01",
                    ["ACT-SG-01", "ACT-SG-02"],
                    "midrange" if not needs_revision else "budget",
                ),
                "banff": (
                    "SYN-BF-101",
                    "HTL-BF-02" if not needs_revision else "HTL-BF-01",
                    ["ACT-BF-01", "ACT-BF-03"],
                    "midrange" if not needs_revision else "budget",
                ),
            }
            flight_id, hotel_id, act_ids, dining = defaults.get(dest, defaults["kyoto"])
            yield _make_text_response(
                f"Draft Itinerary ({'Revised' if needs_revision else 'Initial'}):\n"
                f"destination={dest}\n"
                f"nights={nights}\n"
                f"travelers={travelers}\n"
                f"flight_id={flight_id}\n"
                f"hotel_id={hotel_id}\n"
                f"activity_ids={','.join(act_ids)}\n"
                f"dining_tier={dining}\n"
                f"budget_limit_usd={budget}"
            )
            return

        # 4. Budget Auditor (Checker inside LoopAgent)
        if "Budget & Policy Auditor" in sys_inst:
            dest_m = re.search(r"destination=([a-zA-Z]+)", sys_inst)
            nights_m = re.search(r"nights=(\d+)", sys_inst)
            trav_m = re.search(r"travelers=(\d+)", sys_inst)
            fl_m = re.search(r"flight_id=([A-Z0-9-]+)", sys_inst)
            htl_m = re.search(r"hotel_id=([A-Z0-9-]+)", sys_inst)
            act_m = re.search(r"activity_ids=([A-Z0-9-,]+)", sys_inst)
            din_m = re.search(r"dining_tier=([a-z]+)", sys_inst)
            lim_m = re.search(r"budget_limit_usd=([0-9.]+)", sys_inst)

            dest = dest_m.group(1) if dest_m else "kyoto"
            nights = int(nights_m.group(1)) if nights_m else 4
            travelers = int(trav_m.group(1)) if trav_m else 2
            flight_id = fl_m.group(1) if fl_m else "SYN-KY-101"
            hotel_id = htl_m.group(1) if htl_m else "HTL-KY-01"
            activity_ids = act_m.group(1).split(",") if act_m else ["ACT-KY-01"]
            dining_tier = din_m.group(1) if din_m else "budget"
            budget_limit = float(lim_m.group(1)) if lim_m else 3000.0

            # Inspect the immediately preceding function response for this auditor turn.
            last_content = llm_request.contents[-1] if llm_request.contents else None
            last_fn_resp = next(
                (
                    p.function_response
                    for p in (last_content.parts or [])
                    if p.function_response is not None
                ),
                None,
            ) if last_content else None

            if last_fn_resp is None or last_fn_resp.name not in {
                "calculate_trip_budget",
                "validate_and_finalize_budget",
            }:
                yield _make_function_call_response(
                    "calculate_trip_budget",
                    {
                        "destination": dest,
                        "nights": nights,
                        "travelers": travelers,
                        "flight_id": flight_id,
                        "hotel_id": hotel_id,
                        "activity_ids": activity_ids,
                        "dining_tier": dining_tier,
                        "budget_limit_usd": budget_limit,
                    },
                    self._next_call_id("calc"),
                )
                return

            if last_fn_resp.name == "calculate_trip_budget":
                budget_data = (last_fn_resp.response or {}).get("data", {})
                within_budget = bool(budget_data.get("within_budget", False))
                grand_total = budget_data.get("grand_total_usd", 0.0)
                over_by = budget_data.get("over_budget_usd", 0.0)
                yield _make_function_call_response(
                    "validate_and_finalize_budget",
                    {
                        "approved": within_budget,
                        "audit_summary": (
                            f"Approved within ${budget_limit:.2f} limit "
                            f"(grand total ${grand_total:.2f})."
                            if within_budget
                            else (
                                f"REVISION_REQUIRED: over budget by ${over_by:.2f}. "
                                "Downgrade hotel, flight, and dining tier."
                            )
                        ),
                    },
                    self._next_call_id("val"),
                )
                return

            # Last response was validate_and_finalize_budget -> emit concise turn verdict.
            val_data = (last_fn_resp.response or {}).get("data", {})
            approved = bool(val_data.get("approved", False))
            summary = val_data.get("audit_summary", "")
            if approved:
                yield _make_text_response(
                    f"APPROVED BUDGET LEDGER for {dest.title()}: "
                    f"flight={flight_id}, hotel={hotel_id}, dining={dining_tier}. {summary}"
                )
            else:
                yield _make_text_response(
                    f"REVISION_REQUIRED: {summary} Switch to budget hotel/flight/dining."
                )
            return

        # 5. Root Coordinator Agent
        lower_user = user_text.lower()

        if "remember" in lower_user or "prefer" in lower_user:
            if "save_traveler_preference" not in called_names:
                key = "home_airport" if "sfo" in lower_user else "dietary_restriction"
                val = "SFO" if key == "home_airport" else "vegetarian"
                yield _make_function_call_response(
                    "save_traveler_preference",
                    {"preference_key": key, "preference_value": val},
                    self._next_call_id("pref"),
                )
                return
            yield _make_text_response(
                "Got it! I have saved your travel preference to your persistent traveler profile."
            )
            return

        if "convert" in lower_user or "currency" in lower_user or "eur" in lower_user:
            if "convert_currency" not in called_names:
                yield _make_function_call_response(
                    "convert_currency",
                    {"amount": 500.0, "from_currency": "EUR", "to_currency": "USD"},
                    self._next_call_id("fx"),
                )
                return
            fx_data = tool_resps[-1].response.get("data", {})
            yield _make_text_response(
                f"500 EUR converts to ${fx_data.get('converted_amount', 540.0)} USD "
                f"(synthetic FX rate {fx_data.get('effective_rate')})."
            )
            return

        if "supported" in lower_user or "destinations" in lower_user or "atlantis" in lower_user:
            if "list_supported_destinations" not in called_names:
                yield _make_function_call_response(
                    "list_supported_destinations",
                    {},
                    self._next_call_id("dest"),
                )
                return
            yield _make_text_response(
                "Currently supported synthetic destinations are "
                "Banff, Kyoto, Lisbon, and Singapore."
            )
            return

        if "plan" in lower_user or "trip" in lower_user or "itinerary" in lower_user:
            if "transfer_to_agent" not in called_names:
                yield _make_function_call_response(
                    "transfer_to_agent",
                    {"agent_name": "trip_planning_pipeline"},
                    self._next_call_id("xfer"),
                )
                return
            yield _make_text_response("Trip planning pipeline completed with verified budget.")
            return

        yield _make_text_response(
            "Hello! I am your Smart Travel & Budget Concierge. Ask me to plan a budgeted "
            "trip to Kyoto, Lisbon, Singapore, or Banff, convert currencies, or save your "
            "travel preferences."
        )
