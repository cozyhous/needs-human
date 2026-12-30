"""What a language has to provide. Every field is required, so a text cannot be missing in one language."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Texts:
    # The English name of the language, for prompts that are written in English.
    name: str

    # -- The record of an owner's answer (nhctl decision relay). Titles, words and items in brackets are read back.
    relay_title: str
    # {where}: relay_in_comment or relay_elsewhere
    relay_intro: str
    # {repository}
    relay_in_comment: str
    relay_elsewhere: str
    relay_quote_title: str
    table_head: str
    # Row titles by key: source, at, decision, outcome, reason, applies_to, revisit, action, comment, replaces
    relay_fields: Mapping[str, str]
    # Ends with {reason}: completed, not_planned or duplicate.
    close_reason: str
    # Ends with {id}.
    comment_item: str
    edited_comment: str
    # Ends with {id}.
    record_item: str
    # {issue}. The default for where an answer in a comment came from.
    relay_source: str

    # -- The record of a withdrawn Decision or Approval (nhctl issue withdraw)
    withdraw_title: str
    withdraw_intro: str
    withdraw_duplicate: str
    withdraw_reason: str

    # -- Other comments of commands
    # {agent}
    forwarded: str
    # {reason}
    reason_line: str
    labels_changed: str
    no_value: str
    issue_edited: str
    # {old}, {new}
    title_edited: str
    body_edited: str
    before_edit: str
    # {title}
    old_title: str
    old_body: str
    request_accepted: str
    # {receiver}, {source}: one of receiver_sources
    request_routed: str
    # {reason}
    routed_reason: str
    routed_next: str
    # By key: chosen, coordinator, routed, registered, form
    receiver_sources: Mapping[str, str]
    # {issues}
    relation_added: str
    relation_removed: str
    # {owner}
    decision_requested_mention: str
    decision_requested: str
    review_requested: str
    # {mark}. The issue of the final check of an installation.
    trial_title: str
    trial_body: str

    # -- Comments of board sync
    # The form of a decision record in the two requests below: one line for each item, with examples in "<>"
    record_form: str
    record_request_after_move: str
    record_request_after_close: str
    close_request: str
    # {problem}: closed_by_other or closed_by_app
    closed_without_owner: str
    # {account}, {kind}
    closed_by_other: str
    closed_by_app: str
    unknown_account: str
    decided_refused: str
    # {status}
    request_status_refused: str
    conflict: str
    # {field}, {board}, {label}
    conflict_line: str
    empty_value: str

    # -- Titles and answers of the issue forms (templates/instance/issue-forms) that are read back
    form_project: str
    form_priority: str
    form_blocking: str
    form_blocking_yes: str
    form_blocking_no: str
    form_receiver: str

    # -- Phrases that prompts look for or tell an agent to write (config.template_values, for `nhctl config render`)
    # Starts the comment with the conclusion of a Discussion or Review.
    conclusion_line: str
    # The parts of a work request that the operator bot refined: titles of the request form, and the priority it suggests
    request_fields: str
    # The field of the forms with the agent that asked, and its value when the owner opened the issue
    form_requested_by: str
    form_requested_by_owner: str
    # A word in the title of an Approval that says that it asks for a merge (merge_word)
    merge_title: str
    # The last message of a session whose questions are registered. {issue} (scripts/nh_text_*.py, POINTER)
    waiting_line: str

    # -- Regular expressions, for reading only
    # A word that says that an issue is about merging a pull request.
    merge_word: str
    # A word that says that the merge waits for an approval or for a pull request to be ready
    approval_word: str
    # All that may stand between the word for merging and the number of what is merged
    merge_gap: str
    # A word before a number that is not a pull request
    other_object: str
    # What joins two numbers of the same kind, and what stands between the numbers of a list
    number_joint: str
    number_list: str
    # All words before the first mark that say nothing about the decision, in lower case: "Sorry, not decided yet"
    greeting: str
    # All words of a text that stands in place of a decision, in lower case: "TBD"
    undecided_words: str
    # The same for the words in front of a reason, in a sentence of any kind: "The team has not decided yet"
    undecided_sentence: str
    # The same for all words of a text with several parts, with ", " behind the first one, which may be only the subject: "PR #12 (still pending)"
    undecided_text: str
    # The same for the words behind a colon or a dash, whatever stands before it: "Approve #12: TBD after review"
    undecided_state: str
    # The same when these are all words between two marks: "OK, no decision yet"
    undecided_part: str
    # Words of a question or a request to the owner
    question_words: str

    @property
    def record_fields(self) -> dict:
        """Title -> key of the fields that the owner writes in a decision record."""
        return {self.relay_fields[key]: key for key in ("decision", "reason", "applies_to", "revisit")}
