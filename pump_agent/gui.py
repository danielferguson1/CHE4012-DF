"""Local desktop chat window. No web hosting, account or API key is required."""
from __future__ import annotations
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk, messagebox
from .core import load_config
from .agent import PumpAgent, open_flowsheet
from .reporting import table_rows, report_text

BASE_PROMPT = "Simulate pure water at 25 degC and 1 bar absolute, flowing at 1000 kg/h. Pump it to 5 bar absolute with 75% efficiency. Run the simulation and show the results."


class Window:
    def __init__(self, root):
        self.root = root
        self.config = load_config()
        self.events = queue.Queue()
        self.agent = self.new_agent()
        self.busy = False
        self.report = None
        root.title("Daniel's DWSIM Pump Agent")
        root.geometry("1050x820")
        root.minsize(820, 640)
        outer = ttk.Frame(root, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="DWSIM water pump agent", font=("Segoe UI", 19, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Pure water | Steam Tables | One pump | Results from the DWSIM engine").pack(anchor="w", pady=(3, 10))
        self.transcript = tk.Text(outer, height=15, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.transcript.pack(fill="both", expand=True)
        ttk.Label(outer, text="Instruction", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 4))
        self.entry = tk.Text(outer, height=3, wrap="word", font=("Segoe UI", 10))
        self.entry.pack(fill="x")
        self.entry.insert("1.0", BASE_PROMPT)
        bar = ttk.Frame(outer)
        bar.pack(fill="x", pady=8)
        self.send = ttk.Button(bar, text="Send instruction", command=self.submit)
        self.send.pack(side="left")
        self.reset = ttk.Button(bar, text="New conversation", command=self.reset_chat)
        self.reset.pack(side="left", padx=8)
        self.open_model = ttk.Button(bar, text="Open saved flowsheet", command=self.view_model, state="disabled")
        self.open_model.pack(side="left")
        self.open_report = ttk.Button(bar, text="Open report", command=self.view_report, state="disabled")
        self.open_report.pack(side="left", padx=8)
        self.status = tk.StringVar(value="Ready. The example above contains all required inputs.")
        ttk.Label(outer, textvariable=self.status, wraplength=990).pack(anchor="w", pady=(0, 8))
        self.table = ttk.Treeview(outer, columns=("quantity", "value", "unit"), show="headings", height=8)
        for key, title, width in (("quantity", "Quantity", 300), ("value", "Value", 180), ("unit", "Unit", 200)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w")
        self.table.pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def new_agent(self):
        return PumpAgent(self.config, emit=lambda text: self.events.put(("progress", text)))

    def append(self, text):
        self.transcript.configure(state="normal")
        self.transcript.insert("end", text + "\n\n")
        self.transcript.see("end")
        self.transcript.configure(state="disabled")

    def submit(self):
        if self.busy:
            return
        text = self.entry.get("1.0", "end").strip()
        if not text:
            return
        self.busy = True
        self.report = None
        for row in self.table.get_children():
            self.table.delete(row)
        for widget in (self.send, self.reset, self.open_model, self.open_report):
            widget.configure(state="disabled")
        self.append("YOU\n" + text)
        self.entry.delete("1.0", "end")
        self.status.set("Working. The plan and execution steps appear above.")
        def worker():
            try:
                self.events.put(("done", self.agent.turn(text)))
            except Exception as exc:
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress":
                    self.append(value)
                elif kind == "done":
                    self.append("AGENT\n" + value["text"])
                    if value["runs"] or value.get("cached_result"):
                        self.report = value["runs"][-1] if value["runs"] else value["cached_result"]
                        self.append(report_text(self.report))
                        if self.report["status"] == "passed":
                            for row in table_rows(self.report):
                                self.table.insert("", "end", values=row)
                            self.open_model.configure(state="normal")
                        self.open_report.configure(state="normal")
                        prefix = "PREVIOUS SAVED RESULT " if value.get("cached_result") else "DWSIM "
                        self.status.set(prefix + self.report["status"].upper() + " | " + self.report["run_id"])
                    else:
                        self.status.set("No new simulation was run. Read the agent's question or explanation.")
                    self.finish()
                else:
                    self.append("ERROR\n" + value)
                    self.status.set("Request failed. No new verified result is shown.")
                    self.finish()
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def finish(self):
        self.busy = False
        self.send.configure(state="normal")
        self.reset.configure(state="normal")

    def reset_chat(self):
        if not self.busy:
            self.agent = self.new_agent()
            self.report = None
            for row in self.table.get_children():
                self.table.delete(row)
            self.open_model.configure(state="disabled")
            self.open_report.configure(state="disabled")
            self.append("NEW CONVERSATION\nThe previous files remain saved. Supply all inputs for a new case.")

    def view_model(self):
        if self.report:
            try:
                self.append(open_flowsheet(self.report, self.config))
            except OSError as exc:
                messagebox.showerror("Cannot open DWSIM", str(exc))

    def view_report(self):
        if self.report:
            webbrowser.open(Path(self.report["files"]["report_html"]).as_uri())

    def close(self):
        if self.busy:
            messagebox.showinfo("Request in progress", "Wait for this request to finish or time out before closing. Solver and AI requests have time limits.")
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    try:
        Window(root)
    except Exception as exc:
        messagebox.showerror("Pump agent setup", str(exc))
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
