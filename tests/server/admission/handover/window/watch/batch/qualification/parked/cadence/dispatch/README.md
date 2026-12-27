# What if no worker is waiting for the first GET?

The [first-reply experiment](../first/) dispatched work directly
without reserving a waiting worker. On a disposable Blood server,
offer a readable inline replacement only against a positive count
of waiting workers minus queued jobs. Make at most one reservation
attempt. Keep ordinary polling responsible for silent clients, a failed
probe or reservation and saturation. Keep the connection charged until
teardown. A partial head must keep its bytes and deadline, while a
client that sent a complete GET must still get its entire reply in
under a second. Require the next GET on each surviving connection.

Compare the guarded schedule with this change at eight workers.
Also configure just one worker so that when it owns the watch no
second worker can take a job. Keep the 8/8 and 16/3 bursts, the
original 26 checks and any failed run. Do not transfer the earlier
instrumented timing result to these ordinary builds.
