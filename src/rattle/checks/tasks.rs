//! Just enough of an executor to run many futures on a few threads.
use std::collections::VecDeque;
use std::future::Future;
use std::pin::Pin;
use std::sync::{Arc, Condvar, Mutex};
use std::task::{Context, Wake, Waker};

type Job = Pin<Box<dyn Future<Output = ()> + Send>>;

#[derive(Default)]
struct Queue { ready: Mutex<(VecDeque<Arc<Task>>, usize, bool)>, changed: Condvar }

struct Task { job: Mutex<Option<Job>>, queue: Arc<Queue> }

impl Wake for Task {
    fn wake(self: Arc<Self>) {
        let queue = self.queue.clone();
        queue.ready.lock().unwrap().0.push_back(self);
        queue.changed.notify_one();
    }
}

#[derive(Clone, Default)]
pub struct Tasks(Arc<Queue>);

impl Tasks {
    pub fn spawn(&self, job: impl Future<Output = ()> + Send + 'static) {
        self.0.ready.lock().unwrap().1 += 1;
        Arc::new(Task { job: Mutex::new(Some(Box::pin(job))), queue: self.0.clone() }).wake();
    }

    /// No more tasks will come. `run` may end.
    pub fn finish(&self) {
        self.0.ready.lock().unwrap().2 = true;
        self.0.changed.notify_all();
    }

    /// Poll tasks until every one has ended.
    pub fn run(&self) {
        loop {
            let task = {
                let ready = self.0.ready.lock().unwrap();
                let mut ready = self.0.changed.wait_while(ready, |it| it.0.is_empty() && !(it.2 && it.1 == 0)).unwrap();
                let Some(task) = ready.0.pop_front() else { return; };
                task
            };
            let waker = Waker::from(task.clone());
            let mut slot = task.job.lock().unwrap();
            let Some(mut job) = slot.take() else { continue; };
            if job.as_mut().poll(&mut Context::from_waker(&waker)).is_pending() { *slot = Some(job); continue; }
            drop(slot);
            let last = { let mut ready = self.0.ready.lock().unwrap(); ready.1 -= 1; ready.1 == 0 && ready.2 };
            if last { self.0.changed.notify_all(); }
        }
    }
}
