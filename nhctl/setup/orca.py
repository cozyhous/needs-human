"""The steps in Orca: the operator bot, its connections, the webhook of the App and the scheduled automations.

Bot and automations are known by their IDs, which setup notes on this Mac. An automation that only has the right name may belong to another
instance, so setup stops there until a person has said that it is the one (`adopt`). Everything is made turned off: only the final check turns
automations on, and once it has passed, setup leaves that to the owner.

The address of the webhook is a secret. Setup never asks Orca or GitHub for it, and it shows no output of `orca automations create`.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from .. import config
from ..errors import NhctlError
from ..registry import Registry
from . import app
from .base import DONE, PERSON, Action, Blocked, Changed, Report, Tools, Uncertain, cleaned
from .context import Setup
from .files import difference
from .making import find_started, forget, in_making

BOT, CONNECTORS, WEBHOOK, AUTOMATIONS = "bot", "connectors", "webhook", "automations"
HOURLY, AGENT_WAIT = "hourly", "agent-wait"
TEMPLATES = config.TOOL_DIR / "skills" / "needs-human-operator" / "templates"
# The rules that only this instance needs, for the prompt of the waiting sessions.
INSTANCE_RULES = Path("config") / "prompts" / "agent-wait.md"
NO_INSTANCE_RULES = "No extra rules for this instance."
# What stands for the item in Orca when the settings have none.
NO_ITEM = "this chat"
# What `orca automations show` prints for --results-to chat.
RESULTS_LINE = "the bot's Chat"
PICK = ("headers.x-github-event", "body.action", "body.issue.number", "body.comment.id", "body.comment.created_at", "body.sender.login")
SUBJECT = "body.issue.number"


@dataclass(frozen=True)
class Automation:
    """What docs/manual/en/setup.md creates by hand."""

    what: str
    name: str
    template: str
    runs_in: str
    schedule: str = ""
    # Arguments of nh_watch_precheck.py
    precheck: str = ""
    precheck_timeout: int = 0
    # Minutes. None: as Orca has it.
    grace: Optional[int] = None


KINDS = {
    WEBHOOK: Automation(WEBHOOK, "needs-human owner activity (webhook)", "nh-webhook-prompt.md", "new"),
    HOURLY: Automation(HOURLY, "needs-human hourly sync", "nh-hourly-prompt.md", "chat", "FREQ=HOURLY;BYMINUTE=0", "--name hourly --hourly request decision question", 180, 720),
    AGENT_WAIT: Automation(AGENT_WAIT, "needs-human waiting sessions", "nh-agent-wait-prompt.md", "chat", "5,15,25,35,45,55 * * * *", "--name agent-wait --budget 90 agent-wait", 120),
}


class Orca:
    """The commands of Orca that setup uses."""

    def __init__(self, tools: Tools):
        self._tools = tools

    def bots(self) -> list:
        return self._list("bots", "bot", "list")

    def automations(self) -> list:
        return self._list("automations", "automations", "list")

    def automation(self, known_id: str) -> Optional[dict]:
        return next((item for item in self.automations() if item.get("id") == known_id), None)

    def runs(self, known_id: str, limit: int = 100) -> list:
        """The newest runs first."""
        return self._list("runs", "automations", "runs", "--id", known_id, "--limit", str(limit))

    def terminals(self) -> list:
        return self._list("terminals", "terminal", "list")

    def results_line(self, known_id: str) -> str:
        """Where the results go, as `automations show` says it for a person. Empty when it does not say it."""
        result = self._run("automations", "show", known_id)
        return next((line.partition(":")[2].strip() for line in result.out.splitlines() if line.startswith("results to:")), "")

    def events(self, bot: str) -> tuple:
        """(events that can start an automation of this bot, sources that it is connected to)"""
        data = self._json("automations", "trigger-options", "--bot", bot)
        return [event for events in (data.get("events") or {}).values() for event in events], list(data.get("connected") or [])

    def change(self, what: str, *args: str) -> None:
        """A command that writes. Its output may have the address of the webhook in it, so it is not shown."""
        result = self._run("automations", *args)
        if result.code != 0:
            raise NhctlError(f"The command of Orca to {what} the automation ended with an error (exit code {result.code}). Its message is not shown here, because it could have the address of the webhook in it.")

    def turn(self, known_id: str, on: bool) -> None:
        self.change("turn on" if on else "turn off", "edit", known_id, "--enabled" if on else "--disabled")

    def _run(self, *args: str) -> Any:
        return self._tools.run(["orca", *args])

    def _json(self, *args: str) -> Mapping[str, Any]:
        result = self._run(*args, "--json")
        try:
            data = json.loads(result.out)
            if result.code != 0 or not data["ok"]:
                raise ValueError
            return data["result"]
        except (ValueError, KeyError, TypeError):
            raise NhctlError(f"orca {' '.join(args[:2])} gave no answer. Is Orca running? In a sandbox it does not work: {cleaned(result.err) or f'exit code {result.code}'}") from None

    def _list(self, name: str, *args: str) -> list:
        found = self._json(*args).get(name)
        if not isinstance(found, list):
            raise NhctlError(f"orca {' '.join(args[:2])} gave no list. Is Orca running?")
        return found


def look_bot(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The bot is made by a person in Orca. Its name leads to it once, then its ID counts."""
    setup.check_installed()
    name, orca = setup.value("operator.bot"), Orca(setup.tools)
    known, bots = setup.record.id(BOT), orca.bots()
    if known is not None:
        found = next((bot for bot in bots if bot["id"] == known), None)
        if found is None:
            raise Blocked(f"Orca has no bot with the ID {known} any more. It was the operator bot of this instance, and its automations are gone with it. When another one shall take over: nhctl setup adopt bot --id <its ID> --yes")
        person = [f"In Orca the bot is called {found['name']} now: nhctl setup plan settings --set operator.bot={found['name']}"] if found["name"] != name else []
        if found.get("paused"):
            person.append(f"The bot {found['name']} is paused, so no automation of it runs. Resume it in Orca")
        return Report.of([f"{found['name']}, ID {known}"], [], person)
    named = [bot for bot in bots if bot["name"] == name]
    if not named:
        return Report(PERSON, [f"Orca has no bot with the name {name}"], [
            f"In Orca, make a bot with the name {name}. It may be one that also does other work: then set its name with nhctl setup plan settings --set operator.bot=<name>"])
    if len(named) > 1:
        raise Blocked(f"Orca has {len(named)} bots with the name {name}: {', '.join(bot['id'] for bot in named)}. Say which one it is: nhctl setup adopt bot --id <ID> --yes")
    return Report.of([], [Action(f"bot {named[0]['id']}", "not noted", f"{name} is the operator bot of this instance", lambda: setup.record.save_id(BOT, named[0]["id"]),
                                 lambda: _check_bot(setup, named[0]["id"], name))])


def look_connectors(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """Connections of the bot are only needed for the optional automations, so nothing waits for them."""
    setup.check_installed()
    bot = the_bot(setup)
    _events, connected = Orca(setup.tools).events(bot["name"])
    return Report(DONE, [f"{bot['name']} is connected to: {', '.join(connected) or 'nothing'}",
                         "optional: only the automations for new issues and for upstream repositories need GitHub here. A person connects it in the settings of Orca"])


def look_webhook(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The automation that the App calls, and the connection between the two."""
    setup.check_installed()
    bot = the_bot(setup)
    if "webhook.call" not in Orca(setup.tools).events(bot["name"])[0]:
        raise Blocked("This Orca cannot start an automation from a webhook (webhook.call is not in `orca automations trigger-options`). Update Orca.")
    facts, actions = look_automation(setup, KINDS[WEBHOOK])
    if actions:
        return Report.of(facts, actions)
    found = Orca(setup.tools).automation(setup.record.id(WEBHOOK))
    page, about = app.page(setup), _connection(setup, found)
    person = []
    events = app.about(setup).get("events") or []
    missing = [event for event in app.EVENTS if event not in events]
    noted = setup.record.confirmed(WEBHOOK)
    if noted is None or any(noted.get(key) != value for key, value in about.items()):
        check_only_one(setup, WEBHOOK)
        person.append(f"In Orca, open the automation \"{found['name']}\" of the bot {bot['name']} (ID {found['id']}) and click Copy URL. The address is a secret: paste it only on {page}, General, Webhook URL, never into a chat. "
                      "Check Active, then click Save changes")
        missing = list(app.EVENTS)
    if missing:
        person.append(f"On {page}/permissions, under Subscribe to events, check Issues and Issue comment. Click Save changes")
    if person:
        return Report(PERSON, facts, [*person, f"When both are saved: nhctl setup confirm {WEBHOOK} --yes"])
    return Report(DONE, [*facts, f"the App is subscribed to {', '.join(app.EVENTS)}", f"a person has connected the App with it on {noted['at'][:10]}. Whether calls arrive is seen in the final check"])


def confirm_webhook(setup: Setup, what: str) -> str:
    """Notes for which App and which automation a person has pasted the address."""
    bot, known, there = the_bot(setup), setup.record.id(WEBHOOK), Orca(setup.tools).automations()
    found = next((item for item in there if item["id"] == known), None)
    if found is None:
        raise Blocked(f"There is no automation for the webhook yet. First: nhctl setup plan {WEBHOOK}")
    if (found.get("bot") or {}).get("botId") != bot["id"]:
        raise Blocked(f"The automation {known} does not run as {bot['name']} any more. Look at it in Orca. Nothing was noted.")
    # With two of one name, nobody knows whose address was copied.
    _check_name(setup, KINDS[WEBHOOK], found["name"], known, there)
    events = app.about(setup).get("events") or []
    missing = [event for event in app.EVENTS if event not in events]
    if missing:
        raise Blocked(f"GitHub says that the App is not subscribed to {', '.join(missing)} yet. On {app.page(setup)}/permissions, under Subscribe to events, check them and click Save changes. Nothing was noted.")
    setup.record.confirm(WEBHOOK, **_connection(setup, found))
    return "Noted. The final check shows whether calls arrive."


def look_automations(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The scheduled automations."""
    setup.check_installed()
    the_bot(setup)
    facts, actions = [], []
    for kind in (KINDS[HOURLY], KINDS[AGENT_WAIT]):
        wanted = kind.what == HOURLY or (options is not None and kind.what in (options.with_ or ())) or setup.record.id(kind.what) or setup.record.making(kind.what)
        if not wanted:
            facts.append(f"{kind.name}: left out. It has questions filed that wait in a session. To add it: nhctl setup plan {AUTOMATIONS} --with {kind.what}")
            continue
        more, changes = look_automation(setup, kind)
        facts += more
        actions += changes
    return Report.of(facts, actions)


def adopt_bot(setup: Setup, known_id: str) -> str:
    found = next((bot for bot in Orca(setup.tools).bots() if bot["id"] == known_id), None)
    if found is None:
        raise NhctlError(f"Orca has no bot with the ID {known_id}. Nothing was noted.")
    setup.check_installed()
    if found["name"] != setup.value("operator.bot"):
        raise NhctlError(f"This bot is called {found['name']}, but operator.bot in the settings is {setup.value('operator.bot')}. Nothing was noted.")
    setup.record.save_id(BOT, known_id)
    return f"Noted: {found['name']} ({known_id}) is the operator bot of this instance."


def adopt_automation(setup: Setup, what: str, known_id: str) -> str:
    """Takes over an automation that is there already. Its fields are compared afterwards, by its step."""
    setup.check_installed()
    bot, found = the_bot(setup), Orca(setup.tools).automation(known_id)
    if found is None:
        raise NhctlError(f"Orca has no automation with the ID {known_id}. Nothing was noted.")
    if (found.get("bot") or {}).get("botId") != bot["id"]:
        raise NhctlError(f"The automation \"{found['name']}\" does not run as {bot['name']}. Nothing was noted.")
    other = next((kind for kind in KINDS if kind != what and setup.record.id(kind) == known_id), None)
    if other:
        raise NhctlError(f"This is the automation for {other} already. Nothing was noted.")
    setup.record.save_id(what, known_id)
    return f"Noted: \"{found['name']}\" ({known_id}) is the automation for {what}. Next: nhctl setup plan {step_of(what)}"


def step_of(what: str) -> str:
    return WEBHOOK if what == WEBHOOK else AUTOMATIONS


def plan_command(what: str) -> str:
    """The command that makes an automation, also one that is only there when somebody asks for it."""
    return f"nhctl setup plan {step_of(what)}" + (f" --with {what}" if what == AGENT_WAIT else "")


def check_only_one(setup: Setup, what: str) -> None:
    """Blocked when another automation has the name of ours. A person finds it in Orca by its name."""
    found = Orca(setup.tools).automation(setup.record.id(what) or "")
    if found is not None:
        _check_name(setup, KINDS[what], found["name"], found["id"])


def check_as_wanted(setup: Setup, what: str, found: Mapping[str, Any], bot: Mapping[str, Any]) -> None:
    """Blocked unless this automation, as it was just read, is what its step would leave. The trial asks this about the very settings that it notes, because the look of the step before may be
    older than somebody's change."""
    now = found_fields(found)
    different = [name for name, value in wanted_fields(setup, KINDS[what]).items() if now[name] != value]
    if (found.get("bot") or {}).get("botId") != bot["id"]:
        different.insert(0, "bot")
    if different:
        raise Blocked(f"The automation \"{found['name']}\" ({found['id']}) is not as its step leaves it: {', '.join(different)}. Nothing was turned on. First: nhctl setup status {step_of(what)}")


def the_bot(setup: Setup) -> Mapping[str, Any]:
    """The noted bot, as Orca has it now."""
    known = setup.record.id(BOT)
    if known is None:
        raise Blocked(f"The operator bot is not noted yet. First: nhctl setup plan {BOT}")
    found = next((bot for bot in Orca(setup.tools).bots() if bot["id"] == known), None)
    if found is None or found["name"] != setup.value("operator.bot"):
        raise Blocked(f"The bot with the ID {known} is gone or has another name. See: nhctl setup status {BOT}")
    return found


def look_automation(setup: Setup, kind: Automation) -> tuple:
    """(facts, actions) of one automation."""
    orca, bot = Orca(setup.tools), the_bot(setup)
    fields = wanted_fields(setup, kind)
    known = setup.record.id(kind.what)
    if known is None:
        started = find_started(setup, kind.what, lambda mark: [item for item in orca.automations() if mark in item["name"]], "the automations of the bot in Orca")
        if started is not None:
            _check_made(kind, started, bot)
            return [], [Action(f"automation {started['id']} of the bot {bot['name']} ({bot['id']})", f"\"{started['name']}\", made by an earlier run, {'on' if started.get('enabled') else 'off'}",
                               "it is off, and its ID is noted", lambda: _take_made(setup, kind, started), lambda: _check_same(setup, started, bot)), *_changes(setup, kind, started, fields, bot)]
        _check_free(setup, kind, fields, bot)
        return [], [Action(f"a new automation of the bot {bot['name']} ({bot['id']})", "there is none", f"\"{fields['name']}\", turned off: {_told(fields)}", lambda: _make(setup, kind, fields, bot),
                           lambda: _check_free(setup, kind, fields, bot), effect="its ID is noted", detail=difference(None, fields["prompt"]))]
    found = orca.automation(known)
    if found is None:
        raise Blocked(f"Orca has no automation with the ID {known} any more (for {kind.what}). When somebody deleted it on purpose, forget its ID: {forget(step_of(kind.what), known)}. After that, setup makes a new one ({plan_command(kind.what)}), or you take over another one with nhctl setup adopt {kind.what} --id <ID> --yes")
    if (found.get("bot") or {}).get("botId") != bot["id"]:
        raise Blocked(f"The automation {known} does not run as {bot['name']} any more. Look at it in Orca.")
    actions = _changes(setup, kind, found, fields, bot)
    if not actions:
        line = orca.results_line(known)
        if line != RESULTS_LINE:
            raise Blocked(f"`orca automations show {known}` says that the results go to: {line or 'nothing that setup can read'}. It has to be {RESULTS_LINE}, or a result could become a comment on GitHub. Leave it turned off and look at it in Orca.")
    return [f"\"{found['name']}\", ID {known}, {'on' if found.get('enabled') else 'off'}: {_told(fields)}"], actions


def wanted_fields(setup: Setup, kind: Automation) -> dict:
    """What the automation has to be, under the names that setup shows."""
    script = Path.home() / ".agents" / "skills" / "needs-human-operator" / "scripts" / "nh_watch_precheck.py"
    fields = {"name": _name(setup, kind), "prompt": prompt(setup, kind), "runs in": kind.runs_in, "results to": "chat"}
    if kind.schedule:
        fields.update({"schedule": kind.schedule, "time zone": setup.value("timezone"), "precheck": f"/usr/bin/python3 -I {script} {kind.precheck}", "precheck timeout": kind.precheck_timeout, "events": []})
    else:
        where = [("headers.x-github-event", "in", ["issue_comment", "issues"]), ("body.sender.login", "=", [setup.value("owner")]), ("body.repository.full_name", "=", [setup.value("repository")])]
        fields.update({"schedule": None, "precheck": None, "events": [{"source": "webhook", "event": "call", "where": where, "pick": list(PICK), "subject": SUBJECT}]})
    if kind.grace is not None:
        fields["missed runs"] = kind.grace
    return fields


def _name(setup: Setup, kind: Automation) -> str:
    prefix = setup.optional("operator.automation_prefix")
    return f"{prefix} {kind.name}" if prefix else kind.name


def prompt(setup: Setup, kind: Automation) -> str:
    """The template of the automation, filled in."""
    value = config.load_instance(setup.path)
    template = (TEMPLATES / kind.template).read_text(encoding="utf-8")
    slots = config.template_slots(template)
    extra = {"ITEM": setup.optional("operator.log_item") or NO_ITEM, "AUTOMATION": _name(setup, kind), **Registry.load(setup.folder.registry_dir).template_values(slots, value.operator_agent)}
    if "INSTANCE_RULES" in slots:
        rules = setup.path / INSTANCE_RULES
        extra["INSTANCE_RULES"] = (rules.read_text(encoding="utf-8").strip() if rules.is_file() else "") or NO_INSTANCE_RULES
    text, missing = config.render_template(template, config.template_values(value, extra))
    if missing:
        raise Blocked(f"The template {kind.template} has slots without a value: {', '.join(missing)}")
    # As the shell gives it with "$(cat <file>)" in the manual.
    return text.rstrip("\n")


def found_fields(item: Mapping[str, Any]) -> dict:
    """The same fields of an automation in Orca."""
    precheck, bot = item.get("precheck") or {}, item.get("bot") or {}
    events = [{"source": event.get("source"), "event": event.get("event"), "where": [(part.get("path"), part.get("op"), list(part.get("values") or [])) for part in event.get("where") or []],
               "pick": list(event.get("pick") or []), "subject": event.get("subjectFrom")} for event in item.get("on") or []]
    return {"name": item.get("name"), "prompt": (item.get("prompt") or "").rstrip("\n"), "runs in": bot.get("runsIn"), "results to": bot.get("resultsTo"), "schedule": item.get("rrule"),
            "time zone": item.get("timezone"), "precheck": precheck.get("command"), "precheck timeout": precheck.get("timeoutSeconds"), "events": events, "missed runs": item.get("missedRunGraceMinutes")}


def _changes(setup: Setup, kind: Automation, found: Mapping[str, Any], fields: Mapping[str, Any], bot: Mapping[str, Any]) -> list:
    """The one action that brings an automation up to date, if it has to change."""
    orca, now = Orca(setup.tools), found_fields(found)
    different = {name: value for name, value in fields.items() if now[name] != value}
    if not different:
        return []
    known = found["id"]
    if "name" in different:
        _check_name(setup, kind, fields["name"], known)

    def check() -> None:
        _check_same(setup, found, bot)
        if "name" in different:
            _check_name(setup, kind, fields["name"], known)

    def run() -> None:
        orca.change("change", "edit", known, *_options(different, fields), *_removed(different, now))

    lines = [f"{name}: {_shown(now[name])} -> {_shown(value)}" for name, value in different.items() if name != "prompt"]
    if "prompt" in different:
        lines += ["prompt:", *difference(now["prompt"], fields["prompt"])]
    state = "it is on, and stays on" if found.get("enabled") else "it is off, and stays off"
    return [Action(f"automation {known}", f"\"{found['name']}\"", f"changed: {', '.join(different)}", run, check, effect=state, detail=lines)]


def _check_same(setup: Setup, found: Mapping[str, Any], bot: Mapping[str, Any]) -> None:
    again = Orca(setup.tools).automation(found["id"])
    if again is None or found_fields(again) != found_fields(found) or (again.get("bot") or {}).get("botId") != bot["id"]:
        raise Changed(f"The automation {found['id']} is not as it was when the plan was made. Nothing was changed.")


def _check_free(setup: Setup, kind: Automation, fields: Mapping[str, Any], bot: Mapping[str, Any]) -> None:
    """Orca makes an automation for the name of a bot, so no other bot may have it. And an automation of that name belongs to somebody else."""
    orca = Orca(setup.tools)
    named = [item["id"] for item in orca.bots() if item["name"] == bot["name"]]
    if named != [bot["id"]]:
        raise Blocked(f"Orca has these bots with the name {bot['name']}: {', '.join(named) or 'none'}. Setup needs exactly the bot {bot['id']} with that name. Rename the others in Orca. Nothing was made.")
    _check_name(setup, kind, fields["name"])


def _check_name(setup: Setup, kind: Automation, name: str, known: Optional[str] = None, there: Optional[list] = None) -> None:
    """Blocked when another automation than the known one has this name. Nobody could tell the two apart in Orca. there: the list of Orca, when it was just read."""
    same = [item["id"] for item in (Orca(setup.tools).automations() if there is None else there) if item["name"] == name and item["id"] != known]
    if not same:
        return
    mine = f"When it is the one of this instance: nhctl setup adopt {kind.what} --id <ID> --yes. When" if known is None else f"The one of this instance is {known}, and it keeps its name for now. Rename or delete the other one in Orca, or, when"
    raise Blocked(f"Orca has an automation \"{name}\" already: {', '.join(same)}. Setup did not make it. {mine} it belongs to another instance, give this one other names: nhctl setup plan settings --set operator.automation_prefix=<text>")


def _check_made(kind: Automation, found: Mapping[str, Any], bot: Mapping[str, Any]) -> None:
    """Blocked when the automation with our mark runs as another bot. Its ID is not noted then."""
    if (found.get("bot") or {}).get("botId") != bot["id"]:
        raise Blocked(f"The automation \"{found['name']}\" ({found['id']}) that setup has made runs as another bot than {bot['name']} ({bot['id']}). It is not used. Delete it in Orca, then plan again: "
                      f"{plan_command(kind.what)}")


def _take_made(setup: Setup, kind: Automation, found: Mapping[str, Any]) -> None:
    """Notes the ID of an automation that carries our mark. It is off from here on, whatever Orca made of it."""
    if found.get("enabled") is not False:
        Orca(setup.tools).turn(found["id"], False)
    setup.record.save_id(kind.what, found["id"])
    setup.record.forget_making(kind.what)


def _make(setup: Setup, kind: Automation, fields: Mapping[str, Any], bot: Mapping[str, Any]) -> None:
    """Makes it with a mark in its name, notes its ID and takes the mark away."""
    orca = Orca(setup.tools)
    with in_making(setup, kind.what, step_of(kind.what)) as mark:
        options = _options(dict(fields, name=f"{fields['name']} {mark}"), fields)
        try:
            orca.change("make", "create", "--bot", bot["name"], "--disabled", *options)
        except Uncertain:
            raise
        except NhctlError:
            # Orca is on this Mac: what is not on its list after an error was not made.
            if not any(mark in item["name"] for item in orca.automations()):
                setup.record.forget_making(kind.what)
            raise
    found = find_started(setup, kind.what, lambda mark: [item for item in orca.automations() if mark in item["name"]], "the automations of the bot in Orca")
    if (found.get("bot") or {}).get("botId") != bot["id"] and found.get("enabled") is not False:
        # It carries our mark, so it may be turned off.
        orca.turn(found["id"], False)
    _check_made(kind, found, bot)
    _take_made(setup, kind, found)
    now = found_fields(found)
    wrong = [f"{name} is {_shown(now[name])}" for name in ("runs in", "results to") if now[name] != fields[name]]
    if wrong:
        raise Blocked(f"Orca has made the automation {found['id']} in another way than asked: {', '.join(wrong)}. It is turned off.")
    _check_name(setup, kind, fields["name"], found["id"])
    orca.change("rename", "edit", found["id"], "--name", fields["name"])


def _options(changed: Mapping[str, Any], fields: Mapping[str, Any]) -> list:
    """The options of `orca automations create` and `edit` for these fields."""
    options = []
    for name, option in (("name", "--name"), ("prompt", "--prompt"), ("schedule", "--trigger"), ("time zone", "--timezone"), ("precheck", "--precheck"), ("precheck timeout", "--precheck-timeout"),
                         ("runs in", "--runs-in"), ("results to", "--results-to"), ("missed runs", "--missed-run-grace-minutes")):
        if changed.get(name) is not None:
            options += [option, str(changed[name])]
    if "precheck timeout" in changed and "precheck" not in changed:
        options += ["--precheck", fields["precheck"]]
    for event in changed.get("events") or ():
        options += ["--on", _event_text(event)]
    return options


def _removed(changed: Mapping[str, Any], now: Mapping[str, Any]) -> list:
    """The options of `orca automations edit` that take away what an automation has and should not have."""
    empty = {"schedule": ("--trigger", "none"), "precheck": ("--precheck", ""), "events": ("--on", "none")}
    return [word for name, option in empty.items() if name in changed and not changed[name] and now[name] for word in option]


def _event_text(event: Mapping[str, Any]) -> str:
    where = " ".join(f'where="{path} {op} {",".join(values)}"' for path, op, values in event["where"])
    return f"{event['source']}.{event['event']} {where} pick={','.join(event['pick'])} subject-from={event['subject']}"


def _connection(setup: Setup, found: Mapping[str, Any]) -> dict:
    """What a pasted address belongs to. Orca gives the hook another ID when the address changes."""
    return {"app": setup.value(app.APP_ID), "automation": found["id"], "hook": ",".join(str(event.get("id")) for event in found.get("on") or [])}


def _check_bot(setup: Setup, known: str, name: str) -> None:
    if [bot["id"] for bot in Orca(setup.tools).bots() if bot["name"] == name] != [known]:
        raise Changed("The bots in Orca are not as they were when the plan was made. Nothing was changed.")


def _told(fields: Mapping[str, Any]) -> str:
    """The automation in one line."""
    when = f"{fields['schedule']} ({fields['time zone']})" if fields["schedule"] else f"calls of the App for {', '.join(_event_text(event) for event in fields['events'])}"
    return f"{when}, runs in {fields['runs in']}, results to {fields['results to']}" + (f", first {fields['precheck']}" if fields["precheck"] else "")


def _shown(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(_event_text(event) if isinstance(event, dict) and event.get("where") is not None else str(event) for event in value) or "none"
    return "none" if value is None else str(value)
