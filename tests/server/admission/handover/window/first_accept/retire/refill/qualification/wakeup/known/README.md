# What if the queue observation fails?

Keep the ordinary timer after a failed observation. Only an explicit
empty queue, with a known eligible owner and no pending confirmation,
can justify listening for an earlier event. A positive result can
trigger the original demand checks. No observation lets an event
retire a peer directly. Test the decision with a synthetic unknown
outcome and the native listener with the same admission and reuse
checks. Keep the first experiment separate.
