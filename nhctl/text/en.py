"""English texts."""

from .texts import Texts

_RECORD_FORM = (
    "Decision: <the option you chose / approved / rejected>\nReason: ...\n"
    "Applies to: <repository, issue, pull request, environment>\nRevisit when: <what would make you reconsider>"
)
_RECORD_FORMAT = f"```text\n{_RECORD_FORM}\n```"

# Phrases with which a session asks the owner something. Any of them counts, also in "This does not need your approval.": a false hit costs
# the operator bot one look, a missed question delays the owner's answer. Between and around the words there may be line breaks and the marks
# of emphasis and code.
_GAP = r"[\s*_`]+"
# The start or the end of a word, as \b, but "_" does not belong to the word.
_EDGE = r"(?:(?<![^\W_])(?=[^\W_])|(?<=[^\W_])(?![^\W_]))"
_ANSWER = "(?:answer|approval|call|choice|confirmation|decision|feedback|go-ahead|input|opinion|permission|reply|response|review)"
_QUESTIONS = (
    r"\b(?:should|shall|can|may|could) (?:I|we)\b(?= \S)",
    r"\b(?:can|could|will|would) you\b(?= \S)",
    r"\byou (?:agree|approve|choose|confirm|decide|like|prefer|want)\b",
    rf"\byour (?:own )?{_ANSWER}\b",
    rf"\b(?:needs?|requires?) (?:an? |the )?(?:owner['’]s )?{_ANSWER}\b",
    # A request, but not one that only points at something or closes a report: "Please note that ...", "Please reach out if ...". "Let me know"
    # and "tell me" have their own patterns below.
    r"\bplease\b(?! (?:also note|ask if|be aware|be informed|bear|contact me|disregard|do (?:let me know|not)|don['’]t|feel free|find|ignore|keep (?:this )?in mind|let me know|note|reach out|refer to|see|tell me|wait)\b)",
    # Whatever follows in the same sentence may be the request: "Please see <link>, then approve it", "... and give me the go-ahead". So "Please see
    # the table and the log" counts too.
    r"\bplease (?:find|refer to|see)\b(?:(?![.!?](?:\s|$)).){0,400}?\b(?:and|before|or|so|then)\b",
    r"\b(?:need|want) you to\b",
    r"\bwait(?:ing)? (?:for|on|until) (?:you|the owner)\b",
    rf"\b(?:give|grant|send) (?:me|us) (?:a |an |the )?{_ANSWER}\b",
    # A sentence that starts with what the owner has to do: "Approve PR #12 to go on", "- Reply with A or B".
    r"(?:^|[.!?:;\n])[\s>*_`-]*(?:approve|choose|confirm|decide|pick|reply|select|sign off)\b(?= \S)",
    r"\b(?:are you|is it) (?:fine|ok|okay) (?:if|to|with)\b",
    # "Let me know", but not the end of a report: "Let me know if you have any questions."
    r"\b(?:let me know|tell me)\b(?! if you have (?:any )?(?:(?:additional|further|more|other) )?(?:concerns|feedback|questions)\s*(?:[.!]|$))",
)

# How a decision starts, even if a detail in it is still open: "Approve with the date to be confirmed". Words that are also nouns do so only
# together with what follows: "Merge it with the date to be confirmed" and "Release 1.3 even if the audit is pending", but "Merge has not been
# decided yet".
_STARTS_DECISION = (
    r"(?:(?:ok|okay|yes)\b(?! (?:awaiting|but|from|i|it|pending|t ?b ?[acd]|to be|we)\b)|"
    r"(?:accept(?:ed)?|approved?|cancel(?:ed|led)?|closed|deployed|merged|proceed|publish(?:ed)?|reject(?:ed)?|released|shipped|started|stopped|used?|"
    r"drop|hide|keep(?! (?:it|that|this))|remove|show|treat|no need|count (?:pending|undecided) (?!ci\b|legal\b|review\b|the\b)\w+)\b|"
    r"(?:close|count|deploy|go|merge|release|ship|start|stop) (?:ahead|all|although|anyway|as|both|despite|even|it|now|our|that|the|them|these|this|though|when|while|with|without|your)\b|"
    r"(?:choose|close|deploy|merge|pick|release|ship|start|stop|take) (?:(?!(?:has|is|no|not|open|pending|t ?b ?[acd]|undecided|waiting|was|will)\b)\w+ ){1,6}?(?:although|even (?:if|though)|regardless|while)\b)"
    r"(?! (?:approval|but|case|date|decision|has|is|no|not|of|plan|so|still|time|was|will|window)\b)(?! (?:\w+ ){0,2}or\b)"
)

# What an owner writes who has not decided yet, in lower case and without punctuation ("i m" is "I'm"). A decision that starts like this ("Not
# sure about A, take B") is left to the operator bot, so the list has only words that seldom start one. Everything may follow them: "TBD after
# the review".
_AWAITED = "(?:answer|approval|confirmation|decision|go ahead|permission|sign off|verdict)"
_SUBJECT = (
    f"(?:(?:currently|now) )?(?:(?:i|we|it|this|that|there|status|(?!{_STARTS_DECISION})(?:(?!pending)\\w+ ){{0,3}}{_AWAITED}) )?"
    "(?:(?:m|am|re|are|s|is|was|ve|have|has|still|currently|now) ){0,3}"
)
_SETTLED = "(?:agreed|clarified|confirmed|decided|determined|discussed|finali[sz]ed|settled)"
_DECISION = "(?:conclusion|consensus|decisions?|verdict)"
_NOT = "(?:cannot|neither|never|no|nobody|not|nothing|(?:are|ca|could|did|does|do|had|has|have|is|was|were|wo|would)n ?t)"
_DAY = r"(?:later|next \w+|soon|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|tomorrow)"
_ABOUT_AWAITED = r"(?:as|because|he|her|his|i|if|it|my|our|she|since|that|the|these|they|this|those|till|to|until|we|what|when|where|whether|which|while|who|you|your)\b"
# "Pending" and what is awaited, but not an instruction: "Pending approvals stay open". "Pending the tests that are running" describes a wait.
_PENDING = (
    rf"pending(?!(?: (?!{_ABOUT_AWAITED})\w+){{1,3}} (?:are|can|cannot|do|get|gets|go(?! (?:ahead|live))|goes|has|have|is|keep|may|must|remain|should|stay|will)\b)"
    r"(?! (?!this\b)\w+s (?:become|belong|expire|move)\b)"
)
# Whatever is awaited, but not things that are pending themselves: "Check pending jobs", "Finish the pending reviews"
_AWAITS = (
    r"(?<!all )(?<!any )(?<!both )(?<!delete )(?<!every )(?<!finish )(?<!ignore )(?<!our )(?<!rename )(?<!skip )(?<!the )(?<!with a )(?<!without )(?<!without a )(?<!your )(?<!not )(?:(?<!no )|(?<=or no ))"
    rf"(?:awaiting|{_PENDING}) (?!(?:(?:approval|merge|pull|work) )?(?:issues|items|jobs|messages|notifications|orders|payments|prs|requests|tasks|tickets|votes)\b)\w+"
)
_UNDECIDED = "|".join((
    rf"t ?b ?[acd]|to be {_SETTLED}|(?:ll|will) be {_SETTLED}(?! (?:automatically|from|per)\b)|un(?:clear|decided|known|sure)|not (?:clear|final|known|made yet|sure)|not (?:yet )?(?:been )?{_SETTLED}",
    rf"no (?:final |firm )?{_DECISION}(?! (?:is )?(?:necessary|needed|required))|no answer (?:at (?:the|this)|for now|right now|so far|yet)|no {_AWAITED} (?:(?:has|have) been|so far|yet)|none yet|nothing yet|open question",
    r"awaiting|waiting (?:for|on)|(?:checking|considering|deciding|discussing|evaluating|reviewing|thinking)|being|in progress|leaning (?:to|towards?)",
    _PENDING,
    r"needs? (?:more |further )?(?:clarification|discussion)|needs? more (?:data|details|info|information|input|time)|more (?:data|details|info|information|input|time) (?:is |are )?(?:needed|required)",
    r"(?:don ?t|do not) know|maybe|perhaps|probably|depends|too early|ask me (?:again|later|next|tomorrow)|let me (?:check|come back|get back|look|think)|decide (?:later|next|tomorrow)",
    r"(?:ll|will|need to|want to) (?:answer|check|come back|decide|discuss|get back|let you know|think)|see (?:above|below|(?:my |the )?(?:comment|thread))",
))
# After these, only a reason or a time may follow: "Open until Friday", but not "Open the registration".
_PERHAPS_OPEN = r"open|(?:to|will) follow|(?:in|under) (?:consideration|discussion|review)|no answer|draft|later|n a|waiting|wip|work in progress"
_TAIL = "(?:at the moment|for now|(?:because|since|till|until|while) .+)"

# The same said in any other words, anywhere in a sentence: "The team has not decided yet", "I can't make a final decision", "The decision still
# needs to be made", "Test results pending". Not in one that starts with a decision.
_UNDECIDED_SENTENCE = "|".join((
    r"un(?:confirmed|decided|determined|resolved|settled)|t ?b ?[acd]|up in the air",
    rf"to be (?:{_SETTLED}|announced|answered|chosen|considered|defined|made|resolved|reviewed|seen|specified)|(?:ll|will) be (?:decided|determined|finali[sz]ed|settled)(?! (?:automatically|from|per)\b)",
    r"to (?:think|decide|determine|discuss|(?:come to|make|reach) (?:an?|any|the|this|up) (?:\w+ )?(?:choice|conclusion|decision|minds?))|needs? deciding|decided nothing",
    # Not "no merge before the decision", "nobody has decided against it", "no more decisions" and "no decision needed"
    rf"{_NOT} (?:(?!(?:about|after|against|before|change|for|more|on|until|with)\b)\w+ ){{0,4}}(?:decid(?:ed?|ing)|{_DECISION}|{_SETTLED}|(?:my|our|up) minds?)(?! (?:against|(?:(?:is|was|will be) )?(?:necessary|needed|required))\b)",
    rf"{_NOT} (?:\w+ ){{0,4}}(?:agreement|answer|call|choice) (?:for now|right now|so far|until|yet)",
    r"(?:agreement|choice|conclusion|decision) (?:\w+ ){0,3}(?:not|(?:ha[ds]|is|was)n ?t) (?:\w+ ){0,2}(?:made|reached|taken)|(?:choice|decision) to be taken",
    r"(?:answer|approval|choice|decision) (?:(?:about|for|on) (?:\w+ ){1,4}?)?(?:(?:currently|has|have|is|now|remains|s|still|was) ){0,3}(?:deferred|delayed|follows|later|open|outstanding|postponed|will (?:be (?:made|taken)|come|follow)|yet to)",
    rf"(?:not|(?:is|was)n ?t) (?:\w+ )?(?:certain|clear|final|sure)|not yet (?:been )?approved|{_NOT} (?:\w+ )?(?:approved|given|granted|signed off) (?:\w+ ){{0,2}}yet",
    rf"(?:decision|verdict) (?:comes |is )?{_DAY}|(?:board|i|legal|management|owner|team|we) decides? {_DAY}",
    r"still open(?! (?:are|become|belong|can|get|go|goes|move|moves|should|stay|will)\b)|needs? a decision(?=$| (?:by|first|from|on)\b)|(?<!no )(?<!further )decision is (?:still )?needed",
    r"(?:is|are|currently|now|still) (?:(?:all|also|both) )?(?:outstanding|pending)|(?:all|both) pending (?!(?:\w+ ){0,2}\w+s\b)\w+|(?:outstanding|pending)(?=$| (?:as|at|because|by|due|for|from|if|in|now|on|since|still|till|until|when|while|yet)\b)",
    # "Merge pending CI", "PR #12 pending verification"
    rf"{_AWAITS}|(?<!don t )(?<!not )wait for (?:the |your )?pending",
))
# An instruction that waits for something, "Approve PR #12 pending CI", or that is only the name of what is still open: "Publish to npm is still
# undecided". Not "Approve the pending PR", "Approve with the pending checks" or "Cancel all jobs still pending". The operator bot relays the
# first one with the condition.
_ACTION = (
    "(?:accept(?:ed)?|approved?|cancel(?:ed|led)?|closed?|deploy(?:ed)?|go|merged?|proceed|publish(?:ed)?|reject(?:ed)?|released?|ship(?:ped)?|"
    "start(?:ed)?|stop(?:ped)?)"
)
# The words between the verb and the state. None of them starts a detail, and only the last one may have a mark behind it. In front of a whole
# predicate ("is still undecided") "and", "with" and the like belong to the name: "Merge with main has not been decided yet".
_STARTS_DETAIL = "although|as(?! an? )|because|but|even|if|ignore|once|regardless|since|skip|so|that|though|unless|until|when|where|which|while|who"
_REST_OF_NAME = rf"(?:(?!(?:{_STARTS_DETAIL}|after|and|before|with|without)\b)\w+ )*(?!with)\w+,? "
_REST_OF_LONG_NAME = rf"(?:(?!(?:{_STARTS_DETAIL})\b)\w+ )*(?!(?:{_STARTS_DETAIL})\b)\w+,? "
_IS_OPEN = (
    r"(?:(?:is|are|has|have|remains?) (?:(?:currently|now|still) )?(?:not (?:yet )?(?:been )?decided|yet to be decided|t ?b ?[acd]|undecided|pending|to be (?:confirmed|decided|determined)|up in the air)|"
    r"(?:has|have|is|are)n ?t (?:yet )?(?:been )?decided)"
)
_NOT_AN_INSTRUCTION = (
    rf"(?:(?:ok|okay|yes),? )?(?:{_ACTION}|drop|hide|keep|remove|show|used?)(?:,? | {_REST_OF_LONG_NAME}){_IS_OPEN}\b(?: .*)?|"
    rf"(?:(?:ok|okay|yes),? )?(?:{_ACTION},? |(?:{_ACTION}|drop|hide|keep|remove|show|used?) {_REST_OF_NAME})(?:{_AWAITS}|"
    r"(?<!s )(?:currently|still) (?:not (?:yet )?decided|t ?b ?[acd]|undecided|pending|to be decided)|"
    # At the end or in front of a reason: "Publish to npm TBD", but not "Drop the status 'pending'"
    r"(?<!label )(?<!state )(?<!status )(?<!still )(?<!word )(?:not (?:yet )?decided|no (?:final )?decision (?:so far|until|yet)(?! about)|"
    r"(?:t ?b ?[acd]|undecided|pending|to be decided)(?=$| (?:after|as|because|by|for now|on|since|till|until|yet)\b)))(?: .*)?"
)

TEXTS = Texts(
    name="English",
    relay_title="## Answer from the owner",
    relay_intro=(
        "The owner gave this answer {where}. An agent recorded it on the owner's explicit instruction, with the owner's words "
        "unchanged. This record has the same effect as a decision record from the owner's own account."
    ),
    relay_in_comment="in a comment in {repository}",
    relay_elsewhere="directly, outside GitHub",
    relay_quote_title="**Owner's words**",
    table_head="| Item | Content |",
    relay_fields={
        "source": "Source",
        "at": "Answered at",
        "decision": "Decision",
        "outcome": "Outcome",
        "reason": "Reason",
        "applies_to": "Applies to",
        "revisit": "Revisit when",
        "action": "Next step for the agent",
        "comment": "Owner's comment",
        "replaces": "Corrected record",
    },
    close_reason="closed as {reason}",
    comment_item="comment {id}",
    edited_comment="edited",
    record_item="record {id}",
    relay_source="the owner's comment in {issue}",
    withdraw_title="## Withdrawn",
    withdraw_intro="Withdrawn before the owner was asked to decide. This is not a decision of the owner.",
    withdraw_duplicate="Duplicate of",
    withdraw_reason="Reason",
    forwarded="Forwarded to {agent}",
    reason_line="Reason: {reason}",
    labels_changed="Labels changed.",
    no_value="(none)",
    issue_edited="Issue edited.",
    title_edited="- Title: {old} → {new}",
    body_edited="- Body: the text was changed. The header and the recorded relations are the same as before.",
    before_edit="Title and body before the edit",
    old_title="Title: {title}",
    old_body="Body (without the header):",
    request_accepted=(
        "I have accepted this work request. I will follow the rules of the project and post the pull requests and the "
        "result in this issue."
    ),
    request_routed="This work request was sent to {receiver} ({source}).",
    routed_reason="Why this agent: {reason}",
    routed_next="The agent accepts it with `nhctl request accept` and posts progress, questions and the result in this issue.",
    receiver_sources={
        "chosen": "specified with --to",
        "coordinator": "the project's coordinator session",
        "routed": "from the last routing record",
        "registered": "named when the issue was filed",
        "form": "named in the issue form",
    },
    relation_added="Relation added (does not block): {issues}",
    relation_removed="Relation removed: {issues}",
    decision_requested_mention="@{owner} This needs your decision.",
    decision_requested="This needs the owner's decision.",
    trial_title="Trial: does an answer reach the agent? ({mark})",
    trial_body=(
        "This is the trial decision of a new installation (progress: `nhctl setup status trial`). Nothing depends on it.\n\n"
        "**Options**\n\n- A: the trial goes on with the text \"blue\"\n- B: the trial goes on with the text \"green\"\n\n"
        "**How to answer:** write a comment on this issue in your own words, for example \"A, please\". Do not close the issue and do not move its card. "
        "The operator bot records the answer, closes the issue and tells the agent.\n\n"
        "**For the agent that gets the answer:** there is nothing to carry out. Say in your session which option it was.\n\nMark of this trial: `{mark}`"
    ),
    review_requested="Please review this.",
    record_form=_RECORD_FORM,
    record_request_after_move=(
        "The card was moved to Decided on the board, and the status label now says the same. The issue stays open because "
        "there is no decision record from the owner yet.\n"
        "Please add one as a comment in the format below, with one line for each item and nothing else in the comment. The next sync closes "
        "the issue once it finds the record, unless a later comment from you still waits for an answer.\n\n" + _RECORD_FORMAT
    ),
    record_request_after_close=(
        "The issue was closed as completed, so its status is now Decided. There is no decision record from the owner yet.\n"
        "Please add one as a comment in the format below, with one line for each item and nothing else in the comment.\n\n" + _RECORD_FORMAT
    ),
    close_request=(
        "The card was moved to Resolved on the board. A move does not say why the issue should be closed, so the issue "
        "stays open and its status label is unchanged.\n"
        "Please close the issue yourself and choose the reason (not planned or duplicate). The next sync then sets the "
        "status to Resolved."
    ),
    closed_without_owner=(
        "{problem}. A Decision or an Approval is closed by the owner, or by an agent that records the owner's own answer with "
        "`nhctl decision relay`. The status label was not changed. Owner, please check this."
    ),
    closed_by_other="{account} closed this {kind} but is not the owner",
    closed_by_app="{account} closed this {kind} without a record of the owner's answer",
    unknown_account="An unknown account",
    decided_refused=(
        "Only a Decision or an Approval can be Decided. The Status on the board was set back to the value of the label. "
        "If the discussion or review is finished, move the card to Resolved."
    ),
    request_status_refused=(
        "Only a work request (Request) can be {status}. The Status on the board was set back to the value of the label."
    ),
    conflict="Labels and board changed at the same time. Labels take precedence, so the board was set back to them.",
    conflict_line="- {field}: board {board} → label {label}",
    empty_value="(empty)",
    form_project="Project",
    form_priority="Priority",
    form_blocking="Blocking",
    form_blocking_yes="Blocks work",
    form_blocking_no="Does not block",
    form_receiver="Receiving agent",
    conclusion_line="Conclusion:",
    request_fields="Task, Background, Done when, Scope and limits, Related issues and PRs, Suggested priority",
    form_requested_by="Requested by",
    form_requested_by_owner="owner",
    merge_title="merge",
    waiting_line="Waiting for an answer in {issue}.",
    merge_word=r"(?ai:(?<![\w/.])merg(?:e|es|ed|ing)\b(?![/.-]\w))",
    approval_word=r"(?ai:\b(?:approv(?:al|e|ed|ing)|ready)\b)",
    merge_gap=(
        r"(?ai:(?:[\s:(`'\"*-]|\b(?:all|approval|approved|are|be|been|being|both|can|first|for|has|have|is|may|must|now|of|please|PRs?|"
        r"pull requests?|ready|request|shall|should|the|to|we|will)\b|\b(?:nos?|numbers?)\b\.?)*)"
    ),
    other_object=(
        r"(?ai:\b(?:account|batch|case|comment|customer|discussion|issue|item|option|order|part|phase|question|record|row|stage|step|task|"
        r"ticket|user|work request)s?\b)"
    ),
    number_joint=r"(?ai:\s*(?:[&/+]|,?\s*\b(?:and|from|into|or|to|with)\b|,)\s*)",
    number_list=r"(?ai:\s*(?:[&/+]|,?\s*\b(?:and|or)\b|,)\s*)",
    greeting=(
        r"(?:good (?:afternoon|evening|morning)|hello|hey|hi|thank you|thanks|thx)(?: (?!no\b|not\b|pending\b|still\b|tbd\b|undecided\b)\w+)?|hmm|"
        r"sorry(?: for (?:my |the )?(?:delay|late (?:answer|reply)|wait))?"
    ),
    undecided_words=rf"{_SUBJECT}(?:(?:{_UNDECIDED})(?: .*)?|(?:{_PERHAPS_OPEN})(?: {_TAIL})?)",
    undecided_sentence=rf"(?!{_STARTS_DECISION})(?:.* )?(?:{_UNDECIDED_SENTENCE})(?: .*)?|{_NOT_AN_INSTRUCTION}",
    undecided_text=(
        # "Merge, date TBD" and "Take A, the name is still open" are decisions. "Merge, review pending" and "OK, will check first" leave it open.
        rf"(?!(?!(?:ok|okay|yes), {_SUBJECT}(?:{_UNDECIDED})\b){_STARTS_DECISION}|(?![^,]*, {_SUBJECT}(?:{_UNDECIDED})\b)"
        r"(?:(?:build|buy|choose|delete|do|finish|go(?! live)|pick|ship(?! date)|start(?! date)|take|wait|write) [^,]*|(?:close|deploy|go|merge|release|ship|start|stop)(?=, (?:the )?(?:date|day|details|rest|time|window)\b)),)"
        rf"(?:[^,]*, {_SUBJECT}(?:{_UNDECIDED})|(?:.* )?(?:{_UNDECIDED_SENTENCE}))(?: .*)?|{_NOT_AN_INSTRUCTION}"
    ),
    undecided_state=rf"{_SUBJECT}(?:{_UNDECIDED})(?: .*)?|(?!{_STARTS_DECISION})(?:.* )?(?:{_UNDECIDED_SENTENCE})(?: .*)?",
    undecided_part=(
        rf"(?:(?:actually|and|but|honestly|i|i m|it (?:is|s)|just|so|sorry|still|we|we re|yet) )*"
        rf"(?:no (?:final )?decision|(?:(?:final|my|owner|the) )*(?:approval|decision) (?:is )?(?:still )?pending|(?:have not|{_NOT}) (?:yet )?(?:decided|sure)|undecided|t ?b ?[acd]|to be (?:confirmed|decided|determined)|pending|thinking|can ?t decide|(?:have|need) to decide)(?: (?:for now|yet))?|"
        rf"{_AWAITS}(?: .*)?|(?:t ?b ?[acd]|to be (?:confirmed|decided|determined)) .*"
    ),
    question_words=f"(?i:{'|'.join(_QUESTIONS)})".replace(" ", _GAP).replace(r"\b", _EDGE),
)
