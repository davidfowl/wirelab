# Can a full check cost the same at eight and 1,024 slots?

The [guarded Blood listener](guard_park.md) scans up to 1,024
timestamps to answer a yes or no question. For #303 an announced
handover requires a full listener. The last poll before idle retirement
also needs to know whether another room made space. Keep both checks
and both polls, the epoch comparison, reservation and the complete
oldest-first election. Only the two fullness queries should change.

Count vacancies under the same room mutex that publishes a timestamp.
A zero is vacant. Every other value including NEVER is occupied.
Initialize to the room width. Change the count only across zero.
Consult the counts under the original lock order. A negative answer
can stop at the first vacancy. A positive answer must hold every
publication lock at once. The count must agree with an independent
scan after each publication, including unchanged and unavailable
stamps. No changes to the shipping implementation.
