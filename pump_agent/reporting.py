"""Results are rendered from DWSIM data, never from model-generated numbers."""
import csv
import html
from pathlib import Path
from .core import input_summary, write_json

ROWS = [
    ("Feed mass flow", "feed_mass_flow_kg_s", 3600, "kg/h", 0),
    ("Product mass flow", "product_mass_flow_kg_s", 3600, "kg/h", 0),
    ("Inlet temperature", "inlet_temperature_K", 1, "degC", -273.15),
    ("Outlet temperature", "outlet_temperature_K", 1, "degC", -273.15),
    ("Inlet pressure", "inlet_pressure_Pa", 1e-5, "bar absolute", 0),
    ("Outlet pressure", "outlet_pressure_Pa", 1e-5, "bar absolute", 0),
    ("Pump shaft power", "shaft_power_kW", 1, "kW", 0),
    ("Inlet density", "inlet_density_kg_m3", 1, "kg/m3", 0),
]


def table_rows(report):
    data = report.get("results", {})
    return [(label, f"{data[key]*scale+offset:.8g}", unit) for label, key, scale, unit, offset in ROWS if key in data and isinstance(data[key], (int, float))]


def report_text(report):
    lines = [f"{report.get('status', 'failed').upper()} | Run {report.get('run_id', '')}",
             input_summary(report["inputs"])]
    if report.get("status") != "passed":
        lines.append("UNVERIFIED / FAILED: any diagnostic values below must not be treated as accepted results.")
    for label, value, unit in table_rows(report):
        lines.append(f"{label}: {value} {unit}")
    for check in report.get("checks", []):
        lines.append(f"{'PASS' if check.get('passed') else 'FAIL'}: {check.get('name')}")
    lines.extend(str(e) for e in report.get("errors", []))
    lines.extend("Warning: " + str(w) for w in report.get("warnings", []))
    if report.get("desktop_message"):
        lines.append(report["desktop_message"])
    lines.append("Files: " + str(report.get("files", {}).get("report_json", "")))
    return "\n".join(lines)


def save_report(report, folder: Path):
    rows = table_rows(report)
    with (folder / "results.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Status", "Quantity", "Value", "Unit"])
        writer.writerows((report["status"], *r) for r in rows)
    esc = lambda value: html.escape(str(value))
    result_rows = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>" for row in rows)
    checks = "".join(f"<li>{'PASS' if x.get('passed') else 'FAIL'}: {esc(x.get('name'))}; actual={esc(x.get('actual'))}; limit={esc(x.get('limit'))}</li>" for x in report.get("checks", []))
    errors = "".join(f"<li>{esc(x)}</li>" for x in report.get("errors", []))
    warnings = "".join(f"<li>Warning: {esc(x)}</li>" for x in report.get("warnings", []))
    page = f"""<!doctype html><html><head><meta charset='utf-8'><title>Pump simulation result</title>
<style>body{{font:16px Arial;max-width:880px;margin:40px auto;padding:0 20px;color:#162635}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #d9d9d9;padding:10px;text-align:left}}th{{background:#173b56;color:white}}h1{{font-size:28px}}p,li{{line-height:1.6}}</style></head><body>
<h1>{esc(report['status'].upper())} pump simulation</h1><p>Run {esc(report.get('run_id'))}<br>{esc(report.get('timestamp_utc'))}</p>
<p>{esc(input_summary(report['inputs']))}</p><p>{'Results passed the prototype checks. Review the requested inputs and modelling assumptions.' if report['status']=='passed' else 'FAILED OR UNVERIFIED. Diagnostic values below are not accepted simulation results.'}</p>
<table><tr><th>Quantity</th><th>Value</th><th>Unit</th></tr>{result_rows}</table><h2>Checks</h2><ul>{checks}</ul><ul>{errors}{warnings}</ul>
<p>Steady state, pure liquid water, adiabatic pump, Steam Tables. Shaft power excludes motor losses. This is not a pump selection or cavitation assessment.</p></body></html>"""
    (folder / "report.html").write_text(page, encoding="utf-8")
    report["files"].update(report_html=str(folder / "report.html"), results_csv=str(folder / "results.csv"))
    write_json(folder / "report.json", report)
