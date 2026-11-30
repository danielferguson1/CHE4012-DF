CUSTOM DWSIM WATER-PUMP AGENT
Version 1.0 | MEng thesis project (CHE4012), Queen's University Belfast
6 November 2026

START HERE
Read Daniel_Custom_DWSIM_Agent_Complete_Guide.pdf alongside this source.
The guide is supplied as a separate deliverable. This ZIP contains all
application code, tests, pinned MCP source and setup automation.

Supported first implementation: Windows 10 22H2 / Windows 11 x64
(Intel/AMD), Python 3.12, DWSIM 10.2.14, Ollama 0.40.15 and qwen3.5:4b.
Pure-water, single-pump calculations only. It is a working bounded agent,
not an arbitrary flowsheet designer. Other combinations need acceptance tests.

INSTALLATION ORDER
Extract this folder to a permanent local location. In PowerShell, change
to the folder containing this README and setup.ps1.

1. Install the official Python install manager from python.org/downloads.
   In a fresh PowerShell window, run:
       pymanager install 3.12
       pymanager exec -V:3.12 -m venv .venv

   With an existing full Python 3.12 installation, the equivalent is:
       py -3.12 -m venv .venv

2. Check application logic:
       .\.venv\Scripts\python.exe -m unittest discover -s tests -v

3. Download DWSIM/.NET and build the included official MCP source:
       powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1

4. Verify the engine, then calculate without AI:
       .\.venv\Scripts\python.exe -m pump_agent.cli doctor --engine-only
       .\.venv\Scripts\python.exe -m pump_agent.cli run-reference --no-open

5. Install and start Ollama 0.40.15:
   https://github.com/ollama/ollama/releases/tag/v0.40.15
   In a fresh PowerShell window, return to this project folder and run:
       ollama pull qwen3.5:4b
       ollama list

6. Check the whole installation, then launch:
       .\.venv\Scripts\python.exe -m pump_agent.cli doctor
       .\.venv\Scripts\python.exe -m pump_agent.gui

Launch_Agent.cmd starts the GUI after setup. There are no third-party
Python dependencies. Do not pip-install an agent framework for this version.
The local model does not require an API key.

FIRST PROMPT
Simulate a pure water pump. Inlet temperature 25 degC; inlet pressure
1 bar absolute; outlet pressure 5 bar absolute; mass flow 1000 kg/h;
pump efficiency 75%. Run the simulation and save the results.

REFERENCE OUTPUT FROM REAL DWSIM
Shaft power:        0.14858686045113828 kW
Outlet temperature: 25.03935170235983 degC
Inlet density:      997.0474354080965 kg/m3
Required checks:    20, all passed

FOLLOW-UPS IN THE SAME CONVERSATION
Double the flow and run again. Keep all other inputs unchanged.
Change outlet pressure to 8 bar absolute and run again.
Show the last successful result without running again.

For a complete new plan without execution, include "Prepare a plan only.
Do not run the simulation." and all six inputs. Send "Run it." to
execute the unchanged displayed plan.

SUPPORTED INPUTS
Fluid: pure Water.
Temperature: degC or K, corresponding to 5-80 degC.
Pressure: bar(a), kPa(a), Pa(a); 1-20 bar absolute at each end,
with outlet greater than inlet. Natural-language "bar absolute" is accepted.
Mass flow: kg/h or kg/s, corresponding to 1-20000 kg/h.
Efficiency: % or fraction, corresponding to 10-100%.

Each case is created fresh. Follow-ups inherit the last successful inputs,
not changes made manually in a DWSIM window. New conversation clears
in-memory context; it does not delete saved files.

RESULT FILES
runs/<unique run>/report.html
runs/<unique run>/report.json
runs/<unique run>/results.csv
runs/<unique run>/simulation.dwxml
runs/<unique run>/raw_dwsim_results.json
runs/<unique run>/backend_result.json
runs/<unique run>/mcp_trace.jsonl
runs/<unique run>/mcp_stderr.log
runs/<unique run>/mcp_tools.json
runs/<unique run>/flowsheet.png (when export succeeds)
sessions/<unique session>/events.jsonl

A passed report is required. A model sentence, solver exit code or existing
old file alone is not evidence of a new successful simulation. Failed
calculations retain diagnostic information but are not accepted results.
The power check is a consistency check using DWSIM density, not independent
experimental validation.

CONFIGURATION
setup.ps1 generates config.json with local executable paths. Do not copy
another computer's config. It defaults to Ollama at 127.0.0.1:11434 and
auto_open_flowsheet=true. Set the latter to false for quiet numerical runs.
After deliberately moving this folder, regenerate paths:
    powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -ForceConfig

This resets local settings; record intentional edits first. Recreate the
virtual environment if its launcher is no longer valid after a move.
Restart the agent after editing config.json.

SOURCE MAP
pump_agent/agent.py          Four tools and bounded conversation loop
pump_agent/grounding.py      Input-to-user-text agreement
pump_agent/core.py           Units, ranges and reference input
pump_agent/dwsim_backend.py  Real DWSIM recipe and checks
pump_agent/mcp_client.py     Owned process and JSON-RPC transport
pump_agent/ollama_client.py  Local model HTTP client
pump_agent/reporting.py     Deterministic reports
pump_agent/gui.py           Desktop interface
pump_agent/cli.py           Diagnostics and terminal interface
tests/                     Automated controlled tests
examples/reference_case.json Fully specified direct input
evidence/                  Actual live-test results and qualifications
vendor/dwsim_mcp/           Pinned official bridge source and licence

VALIDATION STATUS
65 deterministic tests passed at packaging, including adversarial
plan-only execution tests, grounding, unit conversions and backend failures.
Actual local AI plus real DWSIM passed the baseline, doubled flow,
changed outlet pressure, saved-result retrieval and plan-then-run tests.
See evidence/README.txt and evidence/live_agent_tests.json.

GUI mechanics were tested with mock services. A visible DWSIM desktop
loading the saved file was not empirically verified on this test host.
Complete that explicit acceptance step on the target computer.

The tested model digest is:
d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04

DWSIM upstream commit:
2c374d3aaac00964b4abc5377257ebeee0327fbc

LIMITATIONS
The language guard recognises explicit quantities and a bounded set of
phrases. It can conservatively reject unfamiliar wording. It is not a
universal intent parser, a sandbox for arbitrary agents or an equipment
design approval system. Use the complete prompt if a request is ambiguous.
It cannot create reactors, distillation columns or arbitrary mixtures.
It does not restore old conversation memory automatically on restart.
It does not silently change specifications to repair a failed calculation.

GITHUB
Share source using the supplied .gitignore. Do not commit runtime,
downloads, .venv, .build, config.json, runs or sessions. Each collaborator
runs local setup. Retain THIRD_PARTY_NOTICES.txt, vendor licences and source.
No repository has been created or published by this package.

PROVENANCE
The bundled MCP source is from official DWSIM at the pinned commit.
setup.ps1 checks its manifest before compilation. The documented two-line
UTF-8 console patch changes message encoding only. Keep the upstream GPLv3
licence and notices with that source. DWSIM and .NET binaries are downloaded
from their official distribution URLs; they are not included in this ZIP.
