VALIDATION EVIDENCE

live_agent_tests.json records real local inference and real DWSIM runs on
2026-11-06 UTC. It contains the actual user requests, agent responses, solver
outputs, input readbacks, and engineering-check results. Absolute personal
filesystem paths have been replaced with <PROJECT> or <WORKSPACE> placeholders.

Environment tested
  Windows x64; Python 3.12.14; 63.7 GiB RAM; NVIDIA RTX 4080 SUPER 16 GB.
  Ollama 0.40.15; qwen3.5:4b, Q4_K_M, 4.2B parameters.
  Model digest:
    d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04
  DWSIM 10.2.14; official DWSIM MCP server reports version 1.0.0.
  Property package: Steam Tables (IAPWS-IF97).
  Local Ollama was isolated on port 11435 for these tests; the guide's normal
  installation uses the default port 11434. This is a configuration difference.

Actual simulation tests
  1. New water-pump case: 25 degC, 1 bar absolute inlet, 5 bar absolute outlet,
     1000 kg/h, 75% efficiency. Power 0.14858686045113828 kW;
     outlet temperature 298.18935170235983 K. All recorded checks passed.
  2. Same conversation: double the flow to 2000 kg/h. Power
     0.29717372090227656 kW. All recorded checks passed.
  3. Same conversation: change outlet to 8 bar absolute, retaining 2000 kg/h.
     Power 0.5200540115789841 kW; outlet temperature 298.2188989562004 K.
     All recorded checks passed.
  4. Ask to show the previous result: no new simulation was run.
  5. Fresh conversation, plan the reference case only: no simulation was run.
  6. Follow with "Run it.": the prepared reference case ran successfully,
     reproducing the reference power above.

Each actual run created a DWSIM flowsheet, solver trace, results, and reports.
The JSON records are evidence of these engine calculations, not LLM estimates.
The timings are observations on this workstation, not performance promises.

Negative input tests with REAL inference, but NO simulation
  A backend sentinel counted attempted simulation calls; it was not DWSIM.
  Missing outlet-pressure unit, missing efficiency, negative flow, unsupported
  benzene, and a water-purity percentage mistaken for efficiency all produced
  zero backend calls. These tests demonstrate that the agent blocked those
  requests. They do not claim that DWSIM itself rejected them.
  The missing-unit request reached the eight-round planning limit before
  stopping. The model's wording was imperfect; no result was fabricated or run.

Deterministic tests and limits of the evidence
  The tests/ suite also exercises quantity grounding, range checks, agent state,
  engineering checks, and MCP transport using fixtures, mocks, and a fake test
  server. Passing those tests alone does not establish a working DWSIM install.
  Grounding regression coverage was expanded after the recorded live run to
  reject omitted mixed-change quantities and distinguish inlet temperature
  from inlet pressure. The recorded live run is a dated integration snapshot.
  Natural-language recognition is intentionally limited; unrecognised wording
  may require an explicit field=value unit restatement. This is a prototype,
  not evidence of correctness for arbitrary prompts or chemical processes.

GUI limitation
  Automatic opening of the saved flowsheet was disabled during these tests.
  Successful creation and solution of the flowsheet were verified. The DWSIM
  desktop displaying that file was not empirically verified by these records.
