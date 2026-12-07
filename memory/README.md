# Investigation memory

OWE Engineering owns the local SQLite store for immutable, versioned investigation records. Trace persists each submitted run independently. History follows the employee identity, links each revision to its parent, and stores activity separately from the result. An earlier completed run remains readable after a revision. The app keeps the database in ignored local runtime state.

Trace conversations are stored by employee and run. Each turn preserves the question, reply and resolved model, skill and evidence versions. A run allows one pending turn at a time. An interrupted pending turn is marked failed on restart. Read access and model context are scoped to the same employee and run.

Trace records investigation activity in SQLite as work happens. For related work it searches up to 200 finished runs for the same employee, matches a common Pulse issue or overlapping problem terms, and surfaces up to three links. Only eligible findings with saved citations can inform the model. Historical context stays distinct from evidence gathered for the current problem.
