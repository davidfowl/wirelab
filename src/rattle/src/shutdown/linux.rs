//! Linux x86-64 rustc compatibility bindings. Native Rattle uses std::os::linux.
unsafe extern "C" {
    fn fcntl(fd: i32, op: i32, ...) -> i32;
    fn poll(fds: *mut u8, count: usize, timeout: i32) -> i32;
}
pub fn fcntl_getfl(fd: u32, op: u32) -> isize {
    // SAFETY: F_GETFL takes only these two integers.
    unsafe { fcntl(fd as i32, op as i32) as isize }
}
pub fn wait(entries: &mut [u8], millis: u32) -> isize {
    assert!(entries.len() % 8 == 0);
    // SAFETY: initialized Linux pollfds, live for the call.
    unsafe { poll(entries.as_mut_ptr(), entries.len() / 8, millis as i32) as isize }
}
unsafe extern "C" {
    #[link_name = "listen"] fn c_listen(fd: i32, queue: i32) -> i32;
    #[link_name = "epoll_create1"] fn c_create(flags: i32) -> i32;
    #[link_name = "eventfd"] fn c_eventfd(value: u32, flags: i32) -> i32;
    #[link_name = "epoll_ctl"] fn c_ctl(set: i32, op: i32, fd: i32, entry: *const u8) -> i32;
    #[link_name = "epoll_wait"] fn c_wait(set: i32, entry: *mut u8, count: i32, timeout: i32) -> i32;
}
pub fn epoll_create1(flags: u32) -> isize {
    // SAFETY: takes and returns only integers.
    unsafe { c_create(flags as i32) as isize }
}
pub fn eventfd2(value: u32, flags: u32) -> isize {
    // SAFETY: takes and returns only integers.
    unsafe { c_eventfd(value, flags as i32) as isize }
}
fn control(set: u32, op: u32, fd: u32, entry: Option<&[u8]>) -> isize {
    let Some(entry) = entry else { return -1; };
    assert!(entry.len() == 12);
    // SAFETY: one initialized x86-64 epoll_event, live for the call.
    unsafe { c_ctl(set as i32, op as i32, fd as i32, entry.as_ptr()) as isize }
}
pub fn epoll_ctl_add(set: u32, op: u32, fd: u32, entry: Option<&[u8]>) -> isize { control(set, op, fd, entry) }
pub fn epoll_ctl_mod(set: u32, op: u32, fd: u32, entry: Option<&[u8]>) -> isize { control(set, op, fd, entry) }
pub fn epoll_wait(set: u32, entry: &mut [u8], count: u32, millis: u32) -> isize {
    assert!(entry.len() == count as usize * 12);
    // SAFETY: room for `count` x86-64 epoll_events, live for the call.
    unsafe { c_wait(set as i32, entry.as_mut_ptr(), count as i32, millis as i32) as isize }
}
pub fn listen(fd: u32, queue: u32) -> isize {
    // SAFETY: takes and returns only integers.
    unsafe { c_listen(fd as i32, queue as i32) as isize }
}
unsafe extern "C" {
    #[link_name = "socket"] fn c_socket(family: i32, kind: i32, protocol: i32) -> i32;
    #[link_name = "connect"] fn c_connect(fd: i32, name: *const u8, size: u32) -> i32;
}
pub fn socket(family: u32, kind: u32, protocol: u32) -> isize {
    // SAFETY: takes and returns only integers.
    unsafe { c_socket(family as i32, kind as i32, protocol as i32) as isize }
}
pub fn connect(fd: u32, name: Option<&[u8]>, size: u32) -> isize {
    let Some(name) = name else { return -1; };
    assert!(name.len() == size as usize);
    // SAFETY: `size` initialized bytes, live for the call.
    unsafe { c_connect(fd as i32, name.as_ptr(), size) as isize }
}
unsafe extern "C" {
    #[link_name = "sendfile"] fn c_sendfile(to: i32, from: i32, at: *mut u8, count: usize) -> isize;
}
pub fn sendfile(to: u32, from: u32, at: Option<&mut [u8]>, count: usize) -> isize {
    let Some(at) = at else { return -1; };
    assert!(at.len() == 8);
    // SAFETY: one initialized 64-bit offset, live for the call.
    unsafe { c_sendfile(to as i32, from as i32, at.as_mut_ptr(), count) }
}
unsafe extern "C" {
    #[link_name = "send"] fn c_send(to: i32, bytes: *const u8, count: usize, flags: i32) -> isize;
}
/// Only for a connected socket, so without an address.
pub fn sendto(to: u32, bytes: &[u8], flags: u32, address: Option<&[u8]>, size: u32) -> isize {
    assert!(address.is_none() && size == 0);
    // SAFETY: initialized bytes, live for the call.
    unsafe { c_send(to as i32, bytes.as_ptr(), bytes.len(), flags as i32) }
}
