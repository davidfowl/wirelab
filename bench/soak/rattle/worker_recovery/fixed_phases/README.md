# What stays resident after fixed uploads?

## Expected behavior before measurement

Keep the [§659 concurrent fixed run](../stage_pages/) and all
of its limits. Also run the same three fixed periods per process
with the same 64 workers. Start the 20 pairs of GETs only after
all eight uploads finish. Check eight grants, the zero balance,
eight refusals followed by EOF, all eight body sums, both replies
per GET client, full credit at quiet, peak and 10% quiet growth.
Keep the original 15 s watchdog and all active clock costs. Do
this in both orders with both [§657](../fixed_stage/) executables,
under inherited and disabled listener huge page eligibility.

If reserving less memory cuts the cost of handling this upload
batch, the stage process should use less CPU from before the first
grant through the last upload reply. Report the other costs too.
If growth is due entirely to new readers of upload requests, no
newly active task should gain resident stack pages only during the
GETs and quiet probes. Test this by measuring task reads at the
phase boundary, after the GETs and at ordinary quiet. A new page
in a worker's sampled band is evidence about that address range.
The check cannot identify a particular allocation or its owner.
