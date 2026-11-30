"""Conservative grounding of model arguments in the user's own words.

This is a deliberately limited quantity recogniser, not a second language model.
An ambiguous instruction is rejected rather than completed with guessed values.
Only user messages (never model/tool messages) may be supplied as context.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .core import FIELDS, InputError, number, quantity


_NUMBER = r"(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?"
_PRESSURE_UNIT = r"(?:kpa|pa|bar)\s*(?:\(a\)|absolute\b|abs\b)|bara\b"
_UNITS = {
    "temperature": r"degc\b|c\b|k\b",
    "mass_flow": r"kg/h\b|kg/s\b",
    "efficiency": r"%|fraction\b",
    "pressure": _PRESSURE_UNIT,
}
_OTHER_FLUIDS = re.compile(
    r"\b(?:benzene|ethanol|methanol|acetone|toluene|ammonia|air|nitrogen|oxygen|"
    r"hydrogen|carbon dioxide|co2|methane|propane|butane|oil|diesel|petrol|gasoline|"
    r"glycol|brine|seawater|saltwater|saline|salt|chloride|slurry|mercury|refrigerant|"
    r"steam|vapou?r|mixture|blend|solution)\b"
)
_INLET = r"inlet|suction|upstream|feed\s+pressure|initial\s+pressure"
_OUTLET = r"outlet|discharge|downstream|delivery\s+pressure|final\s+pressure"
_ROLE = re.compile(r"\b(" + _INLET + "|" + _OUTLET + r")\b")
_TEMPLATE = (
    "Use explicit inputs such as: pure water; temperature 25 degC; "
    "inlet pressure 1 bar absolute; outlet pressure 5 bar absolute; "
    "mass flow 1000 kg/h; efficiency 75%."
)


def _normalise(text):
    if isinstance(text, (list, tuple)):
        text = "\n".join(str(part) for part in text)
    if not isinstance(text, str):
        raise InputError("Grounding requires the user's text.")
    text = text.casefold().replace("\u2212", "-").replace("\u00a0", " ")
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    text = re.sub(r"(?:degrees?\s*(?:celsius|c)\b|\u00b0\s*c\b|celsius\b|deg\s*c\b)", "degc", text)
    text = re.sub(r"\bkelvin\b", "k", text)
    text = re.sub(r"\bkg\s*(?:/|per\s+)\s*(?:hours?|hrs?|h)\b", "kg/h", text)
    text = re.sub(r"\bkg\s*(?:/|per\s+)\s*(?:seconds?|secs?|s)\b", "kg/s", text)
    text = re.sub(r"\bkg\s+h\s*(?:\^?\s*-1)\b", "kg/h", text)
    text = re.sub(r"\bkg\s+s\s*(?:\^?\s*-1)\b", "kg/s", text)
    text = re.sub(r"\bper\s*cent\b|\bpercent\b", "%", text)
    # A common explicit alternative: "1 absolute bar".
    text = re.sub(r"\babsolute\s+(bar|kpa|pa)\b", r"\1 absolute", text)
    return text


@dataclass(frozen=True)
class _Observed:
    start: int
    end: int
    value: float
    unit: str


def _observed(text, field):
    category = "pressure" if field.endswith("pressure") else field
    pattern = re.compile(r"(?P<value>" + _NUMBER + r")\s*(?P<unit>" + _UNITS[category] + r")", re.I)
    out = []
    for match in pattern.finditer(text):
        unit = re.sub(r"\s+", "", match["unit"])
        if category == "pressure":
            unit = "kPa(a)" if unit.startswith("kpa") else "Pa(a)" if unit.startswith("pa") else "bar(a)"
        elif category == "temperature":
            unit = "degC" if unit in ("degc", "c") else "K"
        out.append(_Observed(match.start(), match.end(), float(match["value"]), unit))
    return out


def _efficiencies(text):
    """A purity percentage must never supply a missing pump efficiency."""
    observations = _observed(text, "efficiency")
    accepted = []
    for index, item in enumerate(observations):
        previous = observations[index-1].end if index else 0
        before = text[max(previous, item.start-40):item.start]
        after = text[item.end:item.end+35]
        line_start = text.rfind("\n", 0, item.start) + 1
        line_end = text.find("\n", item.end)
        line = text[line_start:len(text) if line_end < 0 else line_end].strip(" \t.!;")
        standalone = re.fullmatch(_NUMBER + r"\s*(?:%|fraction)", line)
        labelled_before = re.search(r"\b(?:efficiency|eta)\s*(?:(?:is|of|to|=|:)\s*)?$", before)
        labelled_after = re.match(r"\s*(?:pump\s+)?(?:efficiency|eta)\b", after)
        if standalone or labelled_before or labelled_after:
            accepted.append(item)
    return accepted


def _same(field, entry, observed):
    candidate = quantity(field, entry)
    seen = quantity(field, {"value": observed.value, "unit": observed.unit})
    return math.isclose(candidate, seen, rel_tol=1e-9, abs_tol=1e-9)


def _fluid(text, require_water):
    if _OTHER_FLUIDS.search(text):
        raise InputError("The request mentions a fluid or mixture outside the pure-water scope. State a new pure-water case explicitly.")
    if re.search(r"\bwater\s+(?:and|with|mixed\s+with)\s+(?!at\b|an?\b|inlet\b|outlet\b|flow\b|mass\b|temperature\b|pressure\b|efficiency\b)[a-z]", text):
        raise InputError("A possible water mixture was requested. Version 1 accepts pure water only.")
    if require_water and not re.search(r"\b(?:water|h2o)\b", text):
        raise InputError("State the fluid explicitly as pure water before a new simulation.")
    if re.search(r"\b(?:not|no)\s+(?:pure\s+)?water\b", text):
        raise InputError("The request does not specify a supported pure-water case.")


def _pressure_roles(text, single_field=None):
    observations = _observed(text, "inlet_pressure")
    if not observations:
        return {}
    roles = {}
    unlabelled = []
    for index, item in enumerate(observations):
        # Do not attach a label from before a previous pressure value.
        preceding_end = observations[index-1].end if index else 0
        before = text[max(preceding_end, item.start - 70):item.start]
        before = before.rsplit("\n", 1)[-1]
        matches = _pressure_role_matches(before)
        role = None
        if matches:
            label = matches[-1][1]
            role = "inlet_pressure" if re.fullmatch(_INLET, label) else "outlet_pressure"
        else:
            directions = list(re.finditer(r"\b(from|to)\b", before))
            if directions and single_field is None:
                role = "inlet_pressure" if directions[-1][1] == "from" else "outlet_pressure"
            elif single_field is not None and re.search(r"\bpump(?:\s+it)?\s+to\s*$", before):
                role = "outlet_pressure"
            after = text[item.end:item.end+35]
            following = re.match(r"\s*(?:at\s+(?:the\s+)?)?(inlet|suction|outlet|discharge)\b", after)
            if following and role is None:
                role = "inlet_pressure" if following[1] in ("inlet", "suction") else "outlet_pressure"
        if role:
            roles[role] = item  # Latest explicit correction wins.
        else:
            unlabelled.append(item)
    if len(unlabelled) > 2:
        raise InputError("Several pressure values are unlabelled. State inlet pressure and outlet pressure explicitly.")
    # Natural initial request: "water at 25 degC and 1 bar absolute ... pump to 5 bar absolute".
    if len(unlabelled) == 2 and not roles:
        roles = {"inlet_pressure": unlabelled[0], "outlet_pressure": unlabelled[1]}
    elif len(unlabelled) == 1 and len(roles) == 1:
        missing = "outlet_pressure" if "inlet_pressure" in roles else "inlet_pressure"
        roles[missing] = unlabelled[0]
    elif unlabelled:
        # An unlabelled earlier pair may coexist with later labelled corrections.
        if len(unlabelled) == 2:
            initial = {"inlet_pressure": unlabelled[0], "outlet_pressure": unlabelled[1]}
            initial.update(roles)
            roles = initial
        elif single_field is not None:
            raise InputError("Specify whether this pressure is the inlet or outlet pressure, with an absolute unit.")
    return roles


def _pressure_role_matches(text):
    """An inlet temperature label does not also label an inlet pressure."""
    return [match for match in _ROLE.finditer(text)
            if not re.match(r"\s+(?:temperature|temp|(?:mass\s+)?flow)\b", text[match.end():])]


def _check_quantity(field, entry, text, pressures=None):
    if field.endswith("pressure"):
        observation = (pressures or {}).get(field)
    else:
        observations = _efficiencies(text) if field == "efficiency" else _observed(text, field)
        observation = observations[-1] if observations else None
    if observation is None:
        raise InputError(f"Cannot find an explicit {field.replace('_', ' ')} value and unit in your instruction. " + _TEMPLATE)
    if not _same(field, entry, observation):
        raise InputError(f"The model's {field.replace('_', ' ')} does not match your latest explicit value and unit. Restate that field; no simulation was run.")


def validate_new_case(data, current_request_context):
    """Require each proposed input to match explicit user-supplied quantities."""
    text = _normalise(current_request_context)
    _fluid(text, require_water=True)
    if data.get("fluid") != "Water":
        raise InputError("Only pure Water is supported.")
    pressures = _pressure_roles(text)
    for field in FIELDS:
        if field not in data:
            raise InputError(f"Missing {field}.")
        _check_quantity(field, data[field], text, pressures)


def _factor(text):
    flow = r"(?:the\s+)?(?:(?:water|mass|feed)\s+)?flow(?:\s+rate)?"
    if re.search(r"\b(?:double|twice)\s+" + flow + r"\b", text):
        return 2.0
    if re.search(r"\b(?:halve|half)\s+" + flow + r"\b", text):
        return 0.5
    if re.search(r"\b(?:reduce|cut)\s+" + flow + r"\s+(?:by|in|to)\s+half\b", text):
        return 0.5
    expressions = [
        r"\b(?:multiply|scale)\s+" + flow + r"\s+by\s+(" + _NUMBER + r")",
        r"\b" + flow + r"\s*(?:x|\*|by\s+(?:a\s+)?factor\s+of)\s*(" + _NUMBER + r")",
        r"(" + _NUMBER + r")\s+times\s+" + flow + r"\b",
    ]
    for expression in expressions:
        match = re.search(expression, text)
        if match:
            return float(match[1])
    raise InputError("Cannot verify a flow multiplier. Say 'double the flow', 'halve the flow', or 'multiply the flow by 2'.")


def validate_changes(changes, current_usertext, last_spec):
    """Ground only changed quantities; unchanged values come from the verified case."""
    if not last_spec:
        raise InputError("There is no successful case to change.")
    text = _normalise(current_usertext)
    _fluid(text, require_water=False)
    _check_requested_changes(changes, text, last_spec)
    pressure_fields = [field for field in changes if field.endswith("pressure")]
    pressures = _pressure_roles(text, pressure_fields[0] if len(pressure_fields) == 1 else None) if pressure_fields else {}
    for field, entry in changes.items():
        if field == "mass_flow_factor":
            if not math.isclose(number(entry, field), _factor(text), rel_tol=1e-12):
                raise InputError("The requested flow multiplier does not match the model's proposed factor.")
        elif field in FIELDS:
            _check_quantity(field, entry, text, pressures)
        else:
            raise InputError("Unsupported changed input: " + field)


def _check_requested_changes(changes, text, last_spec):
    """Catch explicit changed quantities that an LLM omitted from its tool call."""
    old_keys = {"temperature": "temperature_K", "inlet_pressure": "inlet_pressure_Pa",
                "outlet_pressure": "outlet_pressure_Pa", "mass_flow": "mass_flow_kg_s",
                "efficiency": "efficiency_percent"}
    observed_pressures = _pressure_roles(text)
    clauses = re.split(r"\b(?:and|but|then)\b|[;\n,]|\.(?!\d)", text)
    for clause in clauses:
        # A command to retain a setting is not a request to change it.
        if re.search(r"\b(?:keep|retain|preserve|leave)\b", clause) and re.search(r"\b(?:same|unchanged|current|existing)\b", clause):
            continue
        roles = _pressure_role_matches(clause)
        for role_match in roles:
            role_name = role_match[1]
            field = "inlet_pressure" if re.fullmatch(_INLET, role_name) else "outlet_pressure"
            tail = clause[role_match.end():]
            has_number = re.search(_NUMBER, tail)
            changing = re.search(r"\b(?:change|set|raise|lower|increase|decrease|double|halve|update)\b", clause)
            if not has_number and not changing:
                continue
            item = observed_pressures.get(field)
            if item is None:
                raise InputError(f"Your request mentions changing {field.replace('_', ' ')} without an explicit value and absolute unit. Supply that information before any change runs.")
            value = quantity(field, {"value": item.value, "unit": item.unit})
            if field not in changes and not math.isclose(value, last_spec[old_keys[field]], rel_tol=1e-9):
                raise InputError(f"The model omitted your requested {field.replace('_', ' ')} change. Restate all changes explicitly.")
        if not roles and re.search(r"\bpressure\b", clause) and re.search(r"\b(?:change|set|raise|lower|increase|decrease|double|halve|update)\b", clause):
            raise InputError("Specify whether the pressure change is at the inlet or outlet and give an absolute unit.")
        labels = {"temperature": r"temperature|temp", "mass_flow": r"(?:mass\s+)?flow(?:\s+rate)?", "efficiency": r"efficiency|eta"}
        for field, label in labels.items():
            if not re.search(r"\b(?:" + label + r")\b", clause):
                continue
            changing = re.search(r"\b(?:change|set|raise|lower|increase|decrease|double|halve|half|multiply|scale|update)\b", clause)
            if not changing and not re.search(_NUMBER, clause):
                continue
            values = _efficiencies(clause) if field == "efficiency" else _observed(clause, field)
            if values:
                continue
            if field == "mass_flow":
                try:
                    _factor(clause)
                    continue
                except InputError:
                    pass
            raise InputError(f"Your request mentions changing {field.replace('_', ' ')} without an explicit value and unit. Supply that information before any change runs.")
    for field in ("temperature", "mass_flow", "efficiency"):
        values = _efficiencies(text) if field == "efficiency" else _observed(text, field)
        if not values or field in changes:
            continue
        item = values[-1]
        value = quantity(field, {"value": item.value, "unit": item.unit})
        expected = last_spec[old_keys[field]]
        if field == "mass_flow" and "mass_flow_factor" in changes:
            expected *= number(changes["mass_flow_factor"], "mass_flow_factor")
            # "Double the flow from 1000 kg/h" gives the old value explicitly.
            if math.isclose(value, last_spec[old_keys[field]], rel_tol=1e-9):
                continue
        if not math.isclose(value, expected, rel_tol=1e-9, abs_tol=1e-9):
            raise InputError(f"The model omitted your explicit {field.replace('_', ' ')} change. Restate all changes explicitly.")
