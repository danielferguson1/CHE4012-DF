"""Command-line entry points for setup checks, reference runs and real AI chat."""
from __future__ import annotations
import argparse
import json
import platform
import sys
from pathlib import Path
from .core import ROOT, REFERENCE, load_config, write_json
from .agent import PumpAgent
from .ollama_client import OllamaClient
from .reporting import report_text


def main():
    parser = argparse.ArgumentParser(description="Custom DWSIM water-pump agent")
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="Check software paths, engine connection and local AI")
    doctor.add_argument("--engine-only", action="store_true")
    run = sub.add_parser("run-reference", help="Run real DWSIM without AI")
    run.add_argument("--case", help="Path to a fully specified case JSON; otherwise the reference case")
    run.add_argument("--no-open", action="store_true")
    chat = sub.add_parser("chat", help="Use the natural-language agent")
    chat.add_argument("--message", help="One instruction; omit for interactive chat")
    chat.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        if getattr(args, "no_open", False):
            config["auto_open_flowsheet"] = False
        if args.command == "doctor":
            checks = {"python_version": platform.python_version(), "architecture": platform.architecture()[0]}
            for key, value in (("engine launcher", config["mcp_command"][0]),
                               ("engine directory", config["mcp_cwd"]), ("DWSIM desktop", config["dwsim_exe"])):
                if not Path(value).exists():
                    raise RuntimeError(f"Missing {key}: {value}. Run setup.ps1.")
            from .dwsim_backend import check_engine
            checks["dwsim"] = check_engine(config, ROOT / "runs" / "doctor")
            if not args.engine_only:
                checks["ai"] = OllamaClient(config).info()
            write_json(ROOT / "runs" / "doctor" / "environment.json", checks)
            print(json.dumps(checks, indent=2))
            print("DOCTOR PASSED" + (" (engine only; AI not checked)" if args.engine_only else ""))
            return 0
        agent = PumpAgent(config, emit=lambda value: print(value, flush=True))
        if args.command == "run-reference":
            case = json.loads(Path(args.case).read_text(encoding="utf-8-sig")) if args.case else REFERENCE
            plan = agent.dispatch("prepare_pump_case", case)
            result = agent.dispatch("run_prepared_case", {"plan_id": plan["plan_id"]})
            print(report_text(result))
            return 0 if result["status"] == "passed" else 1
        if args.message:
            result = agent.turn(args.message)
            print(result["text"])
            for report in result["runs"]:
                print(report_text(report))
            if result.get("cached_result"):
                print(report_text(result["cached_result"]))
            print("Conversation log:", result["session_dir"])
            return 1 if any(x["status"] != "passed" for x in result["runs"]) else 0
        print("Enter an instruction. /new resets context; /quit exits. Press Ctrl+C to stop.")
        while True:
            text = input("\nYou> ").strip()
            if text == "/quit":
                break
            if text == "/new":
                agent = PumpAgent(config, emit=agent.emit)
                print("New conversation. Supply a complete new case.")
                continue
            result = agent.turn(text)
            print("\nAgent>", result["text"])
            for report in result["runs"]:
                print(report_text(report))
            if result.get("cached_result"):
                print(report_text(result["cached_result"]))
        return 0
    except KeyboardInterrupt:
        print("\nStopped. Only saved reports with status passed are accepted results.")
        return 130
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
