# Decisions and dead ends

What was tried and dropped while building the first, private version. Its measurements are not published: they were
made on data that cannot be, and nothing here rests on them.

**Similarity as a proof.** A name above 92 % similarity with the same number of words was first linked at once. A
misheard name can score that high, and a wrong link is hard to notice later. The threshold now only selects which
look-alike to ask about.

**Trusting the record name written by the model.** Given the CRM's list of names, an agent sometimes writes the
record's name instead of what it heard. The name then matches perfectly, and proves nothing. A name must be in the
source to be certain.

**Asking the model how sure it is.** A confidence score does not show whether it checked. The level shown to a person
is computed from what the agent read during the run.

**Reading the recording tool's summary.** It paraphrases, so no quote can be checked. The agent reads the transcript.

**Dates from the model.** The model copies the expression and `dates.py` computes the date, or gives none. "Dans
quinze jours" gives none, because in French it means two weeks and is not worth a guess.

**An agent framework with its own process.** The agents first ran on a framework that starts a command-line program.
The tool loop of the Anthropic SDK does the same job in process, with fewer dependencies, and every request is
visible in tests.

**Waiting for the decision inside the workflow.** A flow that polls for approvals occupies a worker for as long as a
person hesitates. The intake now ends once the proposals are written, and applying them is another flow.

**One function to decide.** The decision was a single function of 644 lines. It is now a package whose longest function
is 36 lines. Before any
of the changes below, the two were compared on 20,000 random cases and on every call the tests made then, with no
difference in the decisions. The original is private, so this comparison cannot be replayed here.

## Changes of behaviour made for publication

- Confirming a name also proposes the figure that waited on it. It was lost.
- A stage suggested in a colleague's mail survives the question about its company. It was lost.
- Creating an account stops if a look-alike was added since the proposal. A nearly identical one was silently used, and
  a less close one was ignored.
- The day a deal is lost is recorded with its stage. It was not.
- One internal mail domain, whose mails are sources. There were two, and the mails of one were ignored.
- An HTML mail is stripped of its tags before its entities are decoded, so that an escaped "&lt;b&gt;" stays text.
- A first name alone, or a full name placed in another company, is a question. The only contact who matched was linked,
  and facts were written on their company.
- An approval is refused when the stage or the figure has changed since the proposal. The correction was overwritten.
- A retry finds the note already written. It wrote a second one.
- A fact keeps its quote, the link to it, and the period of a figure. It kept none of them.
- A quote is matched on whole words, two at least behind a statement. Any three characters were enough.
- A match is "verified" on something particular to the record. A word found on every card was enough.
